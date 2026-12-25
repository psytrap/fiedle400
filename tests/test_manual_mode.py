"""Manual-mode recordings (T-042, PROTOCOL.md 3.14), against SpO2 Assistant's own download.

``tests/fixtures/manual-download.trace.json`` holds the manual-mode exchanges of
``bum400_20261015_194301.pcap`` (local archive; psytrap, 2026-10-15): one recording,
2026-10-15 19:34:16, 59 samples, read with A0 / A3 / A7 / A2. The device in that capture was
never asked 0x9C, so in these flows the CLI's session queries go unanswered, as an empty
Auto list would.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_hwsim_linux as base  # noqa: E402
from hwsim import (  # noqa: E402
    MANUAL_SYNC_OPCODE,
    SESSION_INDEX_NEXT_SUBCOMMAND,
    SESSION_INDEX_RESET_SUBCOMMAND,
    FakeOximeter,
    Trace,
    command_key,
    manual_data_subframe,
)

from fiedle400.protocol import (  # noqa: E402
    Framing,
    Opcode,
    calculate_checksum_7bit,
    manual,
)

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "manual-download.trace.json")


def trace() -> Trace:
    return Trace.from_json(FIXTURE)


def reply(key):
    (group,) = trace().responses(key)
    return manual.frames(group)


def sent_by_vendor(opcode):
    return [offset for offset, _, _ in trace().groups if offset[0] == opcode]


class TestFrames(unittest.TestCase):
    def test_header_is_the_recording_of_2026_10_15_with_59_samples(self):
        (frame,) = reply((manual.HEADER_QUERY, 0))
        header = manual.parse_header(frame)
        self.assertEqual(header.start.isoformat(), "2026-10-15T19:34:16")
        self.assertEqual((header.samples, header.kind), (59, 0))

    def test_header_with_a_wrong_checksum_is_ignored(self):
        (frame,) = reply((manual.HEADER_QUERY, 0))
        checksum_index = manual.HEADER_LENGTH - 1
        bad_checksum = (frame[checksum_index] + 1) & Framing.SEVEN_BIT_MASK
        self.assertIsNone(manual.parse_header(frame[:checksum_index] + bytes([bad_checksum])))

    def test_one_report_holds_three_subframes_numbered_0_to_2(self):
        for key, opcode in (
            ((manual.SPO2_REQUEST, 0, 0, 0), manual.SPO2_DATA),
            ((manual.PULSE_REQUEST, 0, 0, 0), manual.PULSE_DATA),
        ):
            frames = reply(key)
            self.assertEqual([(frame[0], manual.subframe_sequence(frame)) for frame in frames], [(opcode, 0), (opcode, 1), (opcode, 2)])

    def test_spo2_decodes_like_spo2_exe_27_values_per_subframe(self):
        spo2_values = [manual.decode_subframe(frame) for frame in reply((manual.SPO2_REQUEST, 0, 0, 0))]
        self.assertEqual(spo2_values[0], [manual.NO_SPO2] * manual.SAMPLES_PER_SUBFRAME)  # no finger (all 0xFF after MSB)
        self.assertEqual(spo2_values[1], [96] * 5 + [95] * 9 + [manual.NO_SPO2] * 13)    # b3=0x08 -> b8=0x90 (-1); ends on 0xF
        self.assertEqual(spo2_values[2], [manual.NO_SPO2] * manual.SAMPLES_PER_SUBFRAME)

    def test_pulse_decodes_like_spo2_exe(self):
        pulse_values = [manual.decode_subframe(frame) for frame in reply((manual.PULSE_REQUEST, 0, 0, 0))]
        self.assertEqual(pulse_values[0], [manual.NO_PULSE] * manual.SAMPLES_PER_SUBFRAME)  # no finger (all 0xFF after MSB)
        self.assertEqual(pulse_values[1], [57, 63, 69] + [67] * 11 + [manual.NO_PULSE] * 13)  # b3=0x04 -> b7=0xA0 (-2)
        self.assertEqual(pulse_values[2], [manual.NO_PULSE] * manual.SAMPLES_PER_SUBFRAME)
        self.assertEqual(manual.records(*[sum(values, []) for values in (
            [manual.decode_subframe(frame) for frame in reply((manual.SPO2_REQUEST, 0, 0, 0))], pulse_values)], 59)[:2], [(None, None)] * 2)

    def test_negative_high_nibble_deltas_restore_bit7_from_bytes_3_and_4(self):
        # Negative deltas in high nibbles across both byte 3 (bytes 6..11) and byte 4 (bytes 12..18).
        spo2_expected = [98, 97, 97, 95, 95, 92, 92, 90, 90, 88, 88, 86, 86, 84, 84] + [None] * 12
        frame = manual_data_subframe(manual.SPO2_DATA, 0, spo2_expected)
        self.assertTrue(all(b < Framing.MSB_BIT for b in frame[1:]))  # 7-bit-safe wire bytes
        self.assertNotEqual(frame[3], 0)
        self.assertNotEqual(frame[4], 0)
        decoded = manual.decode_subframe(frame)
        self.assertEqual(decoded, [v if v is not None else manual.NO_SPO2 for v in spo2_expected])

    def test_pulse_base_at_or_above_128_bpm_does_not_wrap(self):
        # Base pulse >= 128 bpm sets bit 0 of byte 3 (restoring bit 7 of byte 5).
        pulse_expected = [128, 130, 129, 135, 134] + [134] * 22
        frame = manual_data_subframe(manual.PULSE_DATA, 0, pulse_expected)
        self.assertEqual(frame[3] & 0x01, 0x01)
        self.assertEqual(frame[5], 0x00)
        self.assertEqual(manual.decode_subframe(frame), pulse_expected)

        high_pulse = [200] * manual.SAMPLES_PER_SUBFRAME
        high_frame = manual_data_subframe(manual.PULSE_DATA, 1, high_pulse)
        self.assertEqual(high_frame[3] & 0x01, 0x01)
        self.assertEqual(manual.decode_subframe(high_frame), high_pulse)

    def test_all_ff_pulse_subframe_decodes_to_probe_out(self):
        frame = manual_data_subframe(manual.PULSE_DATA, 0, [None] * manual.SAMPLES_PER_SUBFRAME)
        self.assertEqual(frame[3:5], bytes([Framing.SEVEN_BIT_MASK, Framing.SEVEN_BIT_MASK]))
        self.assertEqual(frame[5:19], bytes([Framing.SEVEN_BIT_MASK] * manual.SUBFRAME_PAYLOAD_LENGTH))
        self.assertEqual(manual.decode_subframe(frame), [manual.NO_PULSE] * manual.SAMPLES_PER_SUBFRAME)

    def test_d0_header_preserves_kind_0_1_and_4(self):
        (template,) = reply((manual.HEADER_QUERY, 0))
        checksum_index = manual.HEADER_LENGTH - 1
        for kind in (0x00, 0x01, 0x04):
            body = bytearray(template[:checksum_index])
            body[1] = kind
            frame = bytes(body) + bytes([calculate_checksum_7bit(body)])
            header = manual.parse_header(frame)
            self.assertIsNotNone(header)
            assert header is not None
            self.assertEqual(header.kind, kind)
            self.assertEqual(header.samples, 59)

    def test_the_commands_are_byte_for_byte_what_spo2_assistant_sends(self):
        self.assertEqual(manual.header_query(), sent_by_vendor(manual.HEADER_QUERY)[0])
        self.assertEqual(manual.series_request(manual.SPO2_REQUEST), sent_by_vendor(manual.SPO2_REQUEST)[0])
        self.assertEqual(manual.series_end(manual.SPO2_REQUEST), sent_by_vendor(manual.SPO2_REQUEST)[1])
        self.assertEqual(manual.series_request(manual.PULSE_REQUEST), sent_by_vendor(manual.PULSE_REQUEST)[0])
        self.assertEqual(manual.series_end(manual.PULSE_REQUEST), sent_by_vendor(manual.PULSE_REQUEST)[1])
        self.assertEqual([manual.block_ack(True), manual.block_ack(False)], sent_by_vendor(manual.BLOCK_ACK_REQUEST))

    def test_a_resume_request_carries_the_subframe_number_in_7_bit_halves(self):
        expected_body = [manual.SPO2_REQUEST, 0, 2, 1]
        self.assertEqual(
            manual.series_request(manual.SPO2_REQUEST, 130)[:5],
            bytes(expected_body + [calculate_checksum_7bit(expected_body)]),
        )


class ManualFlow(base.FlowCase):
    def make_fake(self):
        return FakeOximeter(trace(), strict=True)

    def keys_sent(self):
        return [command_key(report) for report in self.fake.sent]


class TestManualSessions(ManualFlow):
    def test_lists_the_manual_recording_when_the_auto_list_is_empty(self):
        (session,) = self.engine.list_sessions()
        self.assertTrue(session.manual)
        self.assertEqual((session.session_id, session.record_count, session.duration_text), (1, 59, "59s"))
        self.assertEqual(session.timestamp.isoformat(), "2026-10-15T19:34:16")
        self.assertEqual(self.keys_sent(), [
            ("unlock",),
            (Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_RESET_SUBCOMMAND),
            (Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_NEXT_SUBCOMMAND),
            (manual.HEADER_QUERY, 0),
        ])


class TestManualDownload(ManualFlow):
    def test_sends_spo2_assistants_sequence_and_nothing_destructive(self):
        self.download()
        self.assertEqual(self.keys_sent()[4:], [
            (MANUAL_SYNC_OPCODE,),
            (manual.SPO2_REQUEST, 0, 0, 0),
            (manual.BLOCK_ACK_REQUEST, 1),
            (manual.PULSE_REQUEST, 0, 0, 0),
            (manual.BLOCK_ACK_REQUEST, 0),
            (manual.SPO2_REQUEST, manual.SERIES_STOP_FLAG, 0, 0),
            (manual.PULSE_REQUEST, manual.SERIES_STOP_FLAG, 0, 0),
        ])
        self.assertEqual(self.fake.destructive, [])

    def test_59_one_second_records_with_the_finger_in_from_second_27_to_40(self):
        records = self.download()
        self.assertEqual(len(records), 59)
        self.assertEqual(records[0]["timestamp"], "2026-10-15T19:34:16")
        self.assertEqual(records[-1]["timestamp"], "2026-10-15T19:35:14")
        valid = [i for i, record in enumerate(records) if record["spo2"] is not None]
        self.assertEqual(valid, list(range(27, 41)))
        self.assertEqual([records[i]["spo2"] for i in valid], [96] * 5 + [95] * 9)
        self.assertEqual([records[i]["heart_rate"] for i in valid], [57, 63, 69] + [67] * 11)
        self.assertTrue(all(record["flags"] == "probe-out" and record["heart_rate"] is None
                            for i, record in enumerate(records) if i not in valid))


class TestManualDownloadResumes(ManualFlow):
    def make_fake(self):
        dropped = []

        def lose_first_spo2_reply(key, i, report):
            if key == (manual.SPO2_REQUEST, 0, 0, 0) and not dropped:
                dropped.append(report)
                return None
            return report
        return FakeOximeter(trace(), fault=lose_first_spo2_reply)

    def test_a_lost_reply_is_asked_for_again_from_the_missing_subframe(self):
        records = self.download()
        keys = self.keys_sent()
        self.assertEqual(keys[5:8], [
            (manual.SPO2_REQUEST, 0, 0, 0),
            (manual.SPO2_REQUEST, manual.SERIES_STOP_FLAG, 0, 0),
            (manual.SPO2_REQUEST, 0, 0, 0),
        ])
        self.assertEqual(sum(record["spo2"] is not None for record in records), 14)


class TestAutoDevicesAreNotAskedForManualHeaders(base.FlowCase):
    def test_a_device_with_auto_sessions_gets_no_a0(self):
        self.engine.list_sessions()
        self.assertNotIn(manual.HEADER_QUERY, self.fake.opcodes_sent())


if __name__ == "__main__":
    unittest.main()
