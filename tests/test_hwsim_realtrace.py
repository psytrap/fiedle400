"""Mock-hardware tests driven by a recording of the CLI's own traffic with a real PO-400.

``tests/fixtures/cli-exchange.trace.json`` was made with
``tests/capture_tools/record_exchange.py`` on the Windows 8.1 laptop (hid backend,
read-only): 18 command exchanges and one stored session of 214 raw samples. Unlike the vendor-tool
capture used by ``test_hwsim_linux.py``, every command the CLI sends has a recorded answer,
so these flows run with ``FakeOximeter(strict=True)``: a request that was never recorded is
unanswered instead of being served from another request's data.

The defects this recording showed (RELEASE_PLAN.md section 3d, T1, T3, T4, T6, T7) were first pinned here as
expected failures; they are fixed and these tests now assert the correct behaviour.
"""

import contextlib
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_hwsim_linux as base  # noqa: E402  (module import only: its test classes are not collected here)
from hwsim import (  # noqa: E402
    COMMAND_ACK_FRAME,
    ED_PAYLOAD_BYTES,
    MANUAL_SYNC_OPCODE,
    SESSION_INDEX_NEXT_SUBCOMMAND,
    SESSION_INDEX_RESET_SUBCOMMAND,
    FakeOximeter,
    HidrawSim,
    Trace,
    VirtualClock,
    command_key,
)

from fiedle400.engine import (  # noqa: E402
    SerialByteStreamBuffer,
    SerialDeviceEngine,
    SerialPacketDetector,
)
from fiedle400.hid_driver import PulsoxHidDevice  # noqa: E402
from fiedle400.protocol import (  # noqa: E402
    Decompression,
    Framing,
    Opcode,
    ResponseHeader,
    Series,
    StorageSubcommand,
    calculate_checksum_7bit,
    decode_ed_subframes,
    unmask_subframe_msb,
)
from fiedle400.protocol.parsers import PROFILE_INFO_DEVICE_ID_SUBINDEX  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "cli-exchange.trace.json")
PROBE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "probe.trace.json")
SPO2, PULSE = Series.SPO2, Series.PULSE

_TRACE = None


def real_trace() -> Trace:
    global _TRACE
    if _TRACE is None:
        _TRACE = Trace.from_json(FIXTURE)
    return _TRACE


def probe_trace() -> Trace:
    """The same device, with SpO2 reads at offsets 0, 1, 2, 50, 107, 150, 213, 214, 215, 300 and the 80 00 query."""
    return Trace.from_json(PROBE)


def window(series: int, offset: int):
    """The samples of one stored-data reply (one per second), decoded independently of the engine."""
    stream = b"".join(real_trace().responses((Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK, series, 1, 1, offset, 0))[0])
    frames = [
        stream[i:i + Decompression.ED_SUBFRAME_LENGTH]
        for i in range(0, len(stream) - Decompression.ED_SUBFRAME_PAYLOAD_END, Decompression.ED_SUBFRAME_LENGTH)
    ]
    return decode_ed_subframes(frames, is_spo2=(series == SPO2))


# --------------------------------------------------------------------------
# The recording itself (platform neutral)
# --------------------------------------------------------------------------
class TestRecordedSession(unittest.TestCase):
    def test_covers_everything_the_cli_asks_for(self):
        keys = set(real_trace().keys())
        for needed in [
            ("unlock",),
            (Opcode.READ_RTC,),
            (Opcode.HARDWARE_INFO,),
            (Opcode.MODEL_QUERY,),
            (Opcode.DEVICE_INFO, PROFILE_INFO_DEVICE_ID_SUBINDEX),
            (Opcode.GEOMETRY_QUERY, 0x40, 0x04),
            (Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_RESET_SUBCOMMAND),
            (Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_NEXT_SUBCOMMAND),
            (Opcode.STORAGE_READ, StorageSubcommand.INIT),
            (Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK, SPO2, 1, 1, 0, 0),
            (Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK, PULSE, 1, 1, 2, 0),
        ]:
            self.assertIn(needed, keys)
        self.assertEqual(len(real_trace().groups), 18)

    def test_bare_acks_are_all_the_device_says_to_the_firmware_serial_and_geometry_queries(self):
        """T4/T7: 0xAD and 0x9E are answered with `f0 70` and nothing else."""
        for key in ((Opcode.HARDWARE_INFO,), (Opcode.GEOMETRY_QUERY, 0x40, 0x04)):
            (group,) = real_trace().responses(key)
            self.assertEqual(len(group), 1)
            self.assertEqual(group[0][:2], COMMAND_ACK_FRAME)
            self.assertEqual(group[0][2:], bytes(Framing.REPORT_LENGTH - 2), key)

    def test_the_0x81_query_is_answered_with_the_model_descriptor_in_an_0xf1_report(self):
        (group,) = real_trace().responses((Opcode.MODEL_QUERY,))
        self.assertEqual(group[0][0], ResponseHeader.MODEL_DESCRIPTOR)
        self.assertEqual(group[0][1:4], b"50F")

    def test_header_reports_214_raw_samples_for_session_1_started_2026_09_30(self):
        (group,) = real_trace().responses((Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_NEXT_SUBCOMMAND))
        header = group[0]
        self.assertEqual(header[0], ResponseHeader.SESSION_INDEX)
        self.assertEqual(tuple(header[4:10]), (26, 9, 30, 19, 54, 53))

    def test_every_stored_frame_has_a_valid_checksum(self):
        checked = 0
        for series in (SPO2, PULSE):
            for offset in (0, 1, 2):
                stream = b"".join(real_trace().responses((Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK, series, 1, 1, offset, 0))[0])
                self.assertEqual(len(stream), Framing.REPORT_LENGTH * 3)
                for i in range(0, Decompression.ED_SUBFRAME_LENGTH * 6, Decompression.ED_SUBFRAME_LENGTH):   # six frames, then padding to three 64-byte reports
                    frame = stream[i:i + Decompression.ED_SUBFRAME_LENGTH]
                    self.assertEqual(
                        calculate_checksum_7bit(frame[:Decompression.ED_SUBFRAME_PAYLOAD_END]),
                        frame[Decompression.ED_SUBFRAME_PAYLOAD_END],
                        (series, offset, i),
                    )
                    checked += 1
        self.assertEqual(checked, 36)

    def test_the_page_number_is_a_sample_offset_each_reply_is_the_session_shifted_by_that_many_samples(self):
        """T6: page k returns the same session starting k raw samples in (214, 213, 212 values)."""
        for series in (SPO2, PULSE):
            first_window, second_window, third_window = (window(series, k) for k in (0, 1, 2))
            self.assertEqual((len(first_window), len(second_window), len(third_window)), (214, 213, 212))
            self.assertEqual(second_window, first_window[1:])
            self.assertEqual(third_window, first_window[2:])

    def test_the_probe_recording_confirms_offsets_in_raw_samples_up_to_the_end_of_the_data(self):
        """Each reply is the session from that raw sample to the end (both for 50, 107, 150 and 213)."""
        full = window(SPO2, 0)
        for offset, count in ((1, 213), (50, 164), (107, 107), (150, 64), (213, 1)):
            stream = b"".join(probe_trace().responses((
                Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK, SPO2, 1, 1,
                offset & Framing.SEVEN_BIT_MASK, offset >> Framing.SEVEN_BIT_SHIFT,
            ))[0])
            frames = [
        stream[i:i + Decompression.ED_SUBFRAME_LENGTH]
        for i in range(0, len(stream) - Decompression.ED_SUBFRAME_PAYLOAD_END, Decompression.ED_SUBFRAME_LENGTH)
    ]
            got = decode_ed_subframes(frames, is_spo2=True)
            self.assertEqual((len(got), got == full[offset:]), (count, True), offset)

    def test_the_last_frame_of_a_reply_is_a_short_filler_frame_whose_mask_bytes_are_0x7f(self):
        stream = b"".join(real_trace().responses((Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK, SPO2, 1, 1, 0, 0))[0])
        last = stream[Decompression.ED_SUBFRAME_LENGTH * 5:Decompression.ED_SUBFRAME_LENGTH * 6]
        self.assertEqual((last[3], last[7]), (5, Framing.SEVEN_BIT_MASK))
        self.assertEqual(len(decode_ed_subframes([last], is_spo2=True)), 8)


# --------------------------------------------------------------------------
# Whole flows on the Linux hidraw path with the recording
# --------------------------------------------------------------------------
class RealFlow(base.FlowCase):
    def make_fake(self):
        return FakeOximeter(real_trace(), strict=True)

    def assert_fully_answered(self):
        self.assertEqual([report.hex()[:24] for report in self.fake.unmatched], [])
        self.assertEqual(self.fake.destructive, [])


class TestSessions(RealFlow):
    def test_lists_the_recorded_session(self):
        (session,) = self.engine.list_sessions()
        self.assertEqual((session.session_id, session.user_id, session.record_count, session.raw_samples), (1, 1, 214, 214))
        self.assertEqual(session.timestamp.isoformat(), "2026-09-30T19:54:53")
        self.assert_fully_answered()

    def test_sends_unlock_reset_then_query(self):
        self.engine.list_sessions()
        self.assertEqual(
            [command_key(report) for report in self.fake.sent],
            [
                ("unlock",),
                (Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_RESET_SUBCOMMAND),
                (Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_NEXT_SUBCOMMAND),
            ],
        )

    def test_header_count_is_seconds_so_duration_is_214_seconds(self):
        """T-075 (reverses T3) on real data: the header counts one sample per second, and the
        independent decode of the first reply agrees (214 values)."""
        (session,) = self.engine.list_sessions()
        self.assertEqual(session.duration_seconds, 214)
        self.assertEqual(session.duration_text, "3m 34s")
        self.assertEqual(len(window(SPO2, 0)), 214)


class TestDownload(RealFlow):
    def keys_sent(self):
        output = []
        for report in self.fake.sent:
            k = command_key(report)
            if not output or output[-1] != k:
                output.append(k)
        return output

    def test_command_sequence_reads_the_session_in_one_window(self):
        self.download()
        page = lambda sample, k: (Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK, sample, 1, 1, k, 0)  # noqa: E731
        self.assertEqual(self.keys_sent(), [
            ("unlock",),
            (Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_RESET_SUBCOMMAND),
            (Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_NEXT_SUBCOMMAND),
            ("unlock",),
            (Opcode.STORAGE_READ, StorageSubcommand.INIT),
            page(SPO2, 0), page(PULSE, 0),
            (Opcode.STORAGE_READ, StorageSubcommand.INIT),
        ])
        self.assert_fully_answered()

    def test_ends_with_the_non_destructive_segment_ack(self):
        self.download()
        self.assertEqual(command_key(self.fake.sent[-1]), (Opcode.STORAGE_READ, StorageSubcommand.INIT))

    def test_no_retries_when_every_request_is_answered(self):
        self.download()
        self.assertEqual(len(self.fake.sent), 8)

    def test_each_sample_of_the_session_is_exported_once(self):
        """T6/T1 (fixed), T-075: a 214-sample session is 214 one-second records, the samples of the
        first reply. The engine used to ask for windows 1 and 2 as well (T6), and until 0.4.41
        averaged pairs of samples into 107 records (T3, wrong)."""
        records = self.download()
        self.assertEqual([record["spo2"] for record in records], window(SPO2, 0))
        self.assertEqual([record["heart_rate"] for record in records], window(PULSE, 0))
        self.assertEqual([record["flags"] for record in records], ["ok"] * 214)
        self.assertEqual(records[-1]["timestamp"], "2026-09-30T19:58:26")

    def test_no_samples_are_lost_at_the_end_of_a_window(self):
        """T1 (fixed): the short filler frame at the end of a reply (mask bytes 0x7f) holds the last 8
        samples. Its byte 7 is the third MSB mask, not a status field."""
        stream = b"".join(real_trace().responses((Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK, SPO2, 1, 1, 0, 0))[0])
        SerialPacketDetector.reset_decoder_state()
        buffer = SerialByteStreamBuffer()
        buffer.write(stream)
        events = [event for event in SerialPacketDetector.detect_and_decode_stream(buffer) if event.packet_type == "STORED_BLOCK"]
        self.assertEqual(sum(event.spo2 is not None for event in events), 214)
        self.assertEqual({event.status_text for event in events}, {"ok"})


class TestDownloadPastTheEnd(RealFlow):
    """The probe recording also holds the reply at offset 214, the first offset past the data."""

    def make_fake(self):
        return FakeOximeter(probe_trace().with_header_samples(400), strict=True)

    def test_the_header_may_claim_more_than_the_device_holds_the_end_marker_stops_the_download(self):
        """Offset == stored samples is answered with an end marker (one frame of 0xFF filler), not with
        silence. A header announcing 400 samples must not make the engine loop or invent records."""
        records = self.download()
        self.assertEqual(len(records), 214)
        spo2_prefix = (Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK, SPO2)
        keys = [command_key(report) for report in self.fake.sent if command_key(report)[:3] == spo2_prefix]
        offsets = [k[5] | (k[6] << Framing.SEVEN_BIT_SHIFT) for k in keys]
        self.assertEqual(sorted(set(offsets)), [0, 214])
        self.assertEqual(offsets.count(214), 3, "an answer without samples reads as silence: one request plus two retries")
        self.assertEqual(self.fake.destructive, [])

    def test_the_end_marker_is_a_frame_of_0xff_filler_and_offsets_beyond_it_are_not_answered(self):
        end_marker = probe_trace().responses((
            Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK, SPO2, 1, 1,
            214 & Framing.SEVEN_BIT_MASK, 214 >> Framing.SEVEN_BIT_SHIFT,
        ))[0]
        self.assertEqual(end_marker[0][:8].hex(), "ed0401000" + "07b7f7f"[0:7])
        self.assertEqual(
            unmask_subframe_msb(end_marker[0][:Decompression.ED_SUBFRAME_LENGTH])[:2],
            bytearray([Decompression.EOF_TERMINATOR_BYTE, Decompression.EOF_TERMINATOR_BYTE]),
        )   # decodes to the terminator
        for offset in (215, 300):
            self.assertEqual(
                probe_trace().responses((
                    Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK, SPO2, 1, 1,
                    offset & Framing.SEVEN_BIT_MASK, offset >> Framing.SEVEN_BIT_SHIFT,
                )),
                [[]],
                offset,
            )


class TestInfo(RealFlow):
    def test_clock_and_user_come_from_recorded_replies(self):
        result = self.engine.read_device_info()
        self.assertEqual(result["rtc_time_text"], "not reported by the device")
        self.assertEqual(result["device_info"].user_profile, "user")
        self.assert_fully_answered()

    def run_info(self):
        fake = FakeOximeter(real_trace(), strict=True)
        with HidrawSim(fake), VirtualClock().patch():
            return base.run_cli(["info", "--backend", "hidraw"])

    def info_lines(self):
        exit_code, output, error_output = self.run_info()
        self.assertEqual(exit_code, 0)
        return dict((k.strip(), value.strip()) for k, _, value in (line.partition(":") for line in output.splitlines()) if value)

    def test_firmware_serial_and_geometry_are_not_made_up(self):
        """T4/T7 (fixed): the device answers 0xAD and 0x9E with a bare ACK (and 0x80 too, see the probe
        recording), so there is nothing to print. `info` used to show 'v2.0 (CMS-60D/PO-400 v2)' and
        '112 Bytes Sub-chunk Payload', which is the ACK status byte 0x70."""
        lines = self.info_lines()
        for label in ("Firmware Version", "Serial Number", "Storage Memory Geometry"):
            self.assertEqual(lines[label], "not reported by the device", label)

    def test_the_model_descriptor_is_shown_as_such_and_the_user_comes_from_the_device(self):
        """The 0xF1 reply to 0x81 is the hardware model descriptor ('50F', PROTOCOL.md)."""
        lines = self.info_lines()
        self.assertEqual(lines["Device Model Descriptor"], "50F")
        self.assertEqual(lines["Device ID"], "user")
        self.assertEqual(lines["Device Clock"], "not reported by the device")

    def test_the_probe_recording_shows_80_00_is_also_only_acknowledged(self):
        (group,) = probe_trace().responses((MANUAL_SYNC_OPCODE,))
        self.assertEqual(group[0][:2], COMMAND_ACK_FRAME)
        self.assertEqual(group[0][2:], bytes(Framing.REPORT_LENGTH - 2))


# --------------------------------------------------------------------------
# Finger out: the stream marks it with out-of-range values, not with a flag byte (T1)
# --------------------------------------------------------------------------
def stored_frame(series: int, sequence: int, data: bytes) -> bytes:
    """A 30-byte 0xED frame: header, three MSB masks, 21 data bytes (0xFF padded), 7-bit checksum."""
    data = bytes(data) + bytes([Decompression.EOF_TERMINATOR_BYTE]) * (ED_PAYLOAD_BYTES - len(data))
    masks = [0, 0, 0]
    low = bytearray()
    for i, value in enumerate(data):
        if value & Framing.MSB_BIT:
            masks[i // Decompression.ED_SUBFRAME_MASK_BITS] |= 1 << (i % Decompression.ED_SUBFRAME_MASK_BITS)
        low.append(value & Framing.SEVEN_BIT_MASK)
    body = bytes([
        ResponseHeader.STORED_DATA,
        Decompression.ED_STORED_SUBTYPE,
        series,
        sequence & Framing.SEVEN_BIT_MASK,
        sequence >> Framing.SEVEN_BIT_SHIFT,
        *masks,
    ]) + bytes(low)
    return body + bytes([calculate_checksum_7bit(body)])


def reply_reports(frame: bytes):
    report_len = Framing.REPORT_LENGTH
    raw = frame + bytes(-len(frame) % report_len)
    return [raw[i:i + report_len] for i in range(0, len(raw), report_len)]


class TestFingerOut(unittest.TestCase):
    def detect(self, series, data):
        SerialPacketDetector.reset_decoder_state()
        buffer = SerialByteStreamBuffer()
        buffer.write(stored_frame(series, 0, data))
        return [event for event in SerialPacketDetector.detect_and_decode_stream(buffer) if event.packet_type == "STORED_BLOCK"]

    def test_out_of_range_spo2_is_an_invalid_sample_not_a_status_flag(self):
        # base 127 (0xF7 0xFF), two 127s; base 98 (0xF6 0xF2), two 98s
        events = self.detect(SPO2, bytes([0xF7, 0xFF, 0x00, 0xF6, 0xF2, 0x00]))
        self.assertEqual([(event.spo2, event.invalid_sample, event.status_text) for event in events],
                         [(None, True, "probe-out")] * 2 + [(98, False, "ok")] * 2)

    def test_status_byte_values_in_the_mask_position_do_not_change_the_result(self):
        frame = bytearray(stored_frame(SPO2, 0, bytes([0xF6, 0xF2, 0x00, 0x11])))
        frame[7] |= 0x70            # m2 with bits for data bytes that are 0xFF padding anyway
        frame[Decompression.ED_SUBFRAME_PAYLOAD_END] = calculate_checksum_7bit(
            frame[:Decompression.ED_SUBFRAME_PAYLOAD_END]
        )
        SerialPacketDetector.reset_decoder_state()
        buffer = SerialByteStreamBuffer()
        buffer.write(bytes(frame))
        events = [event for event in SerialPacketDetector.detect_and_decode_stream(buffer) if event.packet_type == "STORED_BLOCK"]
        self.assertEqual({event.status_text for event in events}, {"ok"})

    @unittest.skipUnless(base.LINUX, "LinuxHidrawBackend is Linux-only")
    def test_download_gives_empty_records_for_the_finger_out_seconds(self):
        trace = Trace()
        read_prefix = (Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK)
        for output, key, replies in real_trace().with_header_samples(4).groups:
            if key[:2] != read_prefix:
                trace.add(output, replies)
        from fiedle400.protocol import Commands
        trace.add(Commands.session_page(1, 1, 0, 1), reply_reports(stored_frame(SPO2, 0, bytes([0xF7, 0xFF, 0x00, 0xF6, 0xF2, 0x00]))))
        trace.add(Commands.session_page(2, 1, 0, 1), reply_reports(stored_frame(PULSE, 0, bytes([0xF4, 0xF6, 0x00, 0x00]))))
        fake = FakeOximeter(trace, strict=True)
        with HidrawSim(fake), VirtualClock().patch(), contextlib.redirect_stdout(io.StringIO()):
            device = PulsoxHidDevice(backend="hidraw")
            device.connect()
            engine = SerialDeviceEngine(device)
            records = engine.download_session(engine.list_sessions()[0])
            device.close()
        self.assertEqual(fake.unmatched, [])
        self.assertEqual([(record["spo2"], record["heart_rate"], record["flags"]) for record in records],
                         [(None, None, "probe-out")] * 2 + [(98, 70, "ok")] * 2)
        self.assertEqual([record["timestamp"][-8:] for record in records], ["19:54:53", "19:54:54", "19:54:55", "19:54:56"])


# --------------------------------------------------------------------------
# The recorder, replayed against the recording
# --------------------------------------------------------------------------
class TestRecorderRoundTrip(unittest.TestCase):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "capture_tools"))

    @unittest.skipUnless(base.LINUX, "LinuxHidrawBackend is Linux-only")
    def test_recording_the_cli_against_the_recording_reproduces_it(self):
        import record_exchange
        fake = FakeOximeter(real_trace(), strict=True)
        with HidrawSim(fake), VirtualClock().patch(), contextlib.redirect_stdout(io.StringIO()):
            device = PulsoxHidDevice(backend="hidraw")
            device.connect()
            again = record_exchange.record(device, download=True)
            device.close()
        self.assertEqual(fake.unmatched, [])
        # The fixture predates the offset fix and holds windows 1 and 2, which the CLI no longer asks for;
        # everything it does ask for is recorded back byte for byte.
        original = {(k, tuple(recorded_replies)) for _, k, recorded_replies in real_trace().groups}
        for _, k, replies in again.groups:
            self.assertIn((k, tuple(replies)), original, k)
        read_prefix = (Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK)
        self.assertEqual([k for _, k, _ in again.groups],
                         [k for _, k, _ in real_trace().groups if not (k[:2] == read_prefix and k[5] in (1, 2))])

if __name__ == "__main__":
    unittest.main()
