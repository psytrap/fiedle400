"""T-112: the PO-400 download-engine review findings (numbers as in the ticket), and the
long-recording downloads (two consecutive 12 h Auto recordings plus 20 small ones; one 12 h Manual
recording with the finger out for an hour) that psytrap asked
for on 2026-11-05."""

import contextlib
import io
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwsim  # noqa: E402

from fiedle400 import cli  # noqa: E402
from fiedle400.engine import device as engine_device  # noqa: E402
from fiedle400.engine.buffer import SerialByteStreamBuffer  # noqa: E402
from fiedle400.protocol import SessionInfo, manual  # noqa: E402
from fiedle400.protocol.commands import build_session_page_command  # noqa: E402
from fiedle400.serial_engine import SerialDeviceEngine  # noqa: E402


class ScriptedDevice:
    """Answers reads from a list (`responses` marks it as a test double for the engine). Each
    read advances `clock` by `step` seconds when a VirtualClock is given."""

    def __init__(self, responses, clock=None, step=0.0):
        self.responses = list(responses)
        self.log = []  # ("write", bytes) / ("read", bytes or None)
        self.clock, self.step = clock, step

    def write_report(self, data):
        self.log.append(("write", bytes(data)))

    def read_report(self, size=64):
        if self.clock is not None:
            self.clock.now += self.step
        report = self.responses.pop(0) if self.responses else None
        self.log.append(("read", report))
        return report

    def close(self):
        pass


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


def header_frame(sequence=0):
    # A single-sample stored frame as the older tests build it: SpO2 97, pulse 65.
    return bytes([0xED, 0x04, 0x01, sequence, 0, 0x73, 0, 0x00, 0, 0x79] + [0] * 20)


def manual_subframe(opcode, sequence, base=97):
    body = [opcode, sequence & 0x7F, sequence >> 7, 0, 0, base] + [0] * 13
    return bytes(body + [sum(body) & 0x7F])


class LongRecordingDownload(unittest.TestCase):
    """psytrap, 2026-11-05: two consecutive 12 h Auto recordings plus 20 small Auto sessions, all
    downloaded in one go, every second compared with what the device holds."""

    def test_every_second_of_every_recording_arrives(self):
        device = hwsim.SyntheticOximeter()
        with hwsim.VirtualClock().patch(), quiet():
            engine = SerialDeviceEngine(device)
            sessions = engine.list_sessions()
            records = engine.download_all_sessions()
        self.assertEqual([(session.session_id, session.record_count) for session in sessions],
                         [(entry, samples) for _, entry, _, samples in hwsim.LONG_SESSIONS])
        self.assertEqual(len(records), sum(session[3] for session in hwsim.LONG_SESSIONS))
        for index, (_, entry, start, samples) in enumerate(hwsim.LONG_SESSIONS):
            spo2, pulse = hwsim.long_recording_values(index)
            got = [record for record in records if record["session_id"] == entry]
            self.assertEqual(len(got), samples, f"recording {entry}")
            wrong = next((second for second, record in enumerate(got)
                          if (record["spo2"], record["heart_rate"]) != (spo2[second], pulse[second])), None)
            self.assertIsNone(wrong, f"recording {entry}: first wrong second")  # no 43,200-item list diff
            first = datetime(2000 + start[0], *start[1:])
            self.assertEqual(got[0]["timestamp"], first.isoformat())
            self.assertEqual(got[-1]["timestamp"], (first + timedelta(seconds=samples - 1)).isoformat())

    def test_the_device_holds_two_12_hour_and_20_small_recordings(self):
        lengths = [session[3] for session in hwsim.LONG_SESSIONS]
        self.assertEqual(lengths[:2], [12 * 3600, 12 * 3600])
        self.assertEqual(len(lengths[2:]), 20)
        self.assertTrue(all(length <= 2 * 3600 for length in lengths[2:]))

    def test_the_two_12_hour_recordings_are_back_to_back(self):
        first, second = hwsim.LONG_SESSIONS[0], hwsim.LONG_SESSIONS[1]
        first_start = datetime(2000 + first[2][0], *first[2][1:])
        second_start = datetime(2000 + second[2][0], *second[2][1:])
        self.assertEqual(first[3], 12 * 3600)
        self.assertEqual(second[3], 12 * 3600)
        self.assertEqual(first_start + timedelta(seconds=first[3]), second_start)

    def test_offsets_past_16383_use_the_third_byte(self):
        device = hwsim.SyntheticOximeter()
        with hwsim.VirtualClock().patch(), quiet():
            SerialDeviceEngine(device).download_all_sessions()
        offsets = [offset for entry, series, offset in device.offsets_read if entry == 1 and series == 1]
        self.assertEqual(offsets, list(range(0, 43200, hwsim.LONG_REPLY_SAMPLES)))
        self.assertIn(16800, offsets)  # past 16383: needs the third offset byte

    def test_long_recordings_complete_without_untested_offset_warning(self):
        with hwsim.VirtualClock().patch(), quiet():
            engine = SerialDeviceEngine(hwsim.SyntheticOximeter())
            engine.download_all_sessions()
        self.assertEqual(engine.download_warnings, [])

    def test_single_reply_long_recording_matches_real_po400_framing(self):
        device = hwsim.SyntheticOximeter(
            sessions=((1, 2, (26, 12, 24, 4, 14, 13), 20175),),
            reply_samples=20175,
            framer=None,
        )
        with hwsim.VirtualClock().patch(), quiet():
            engine = SerialDeviceEngine(device)
            records = engine.download_all_sessions()
        self.assertEqual(len(records), 20175)
        self.assertEqual(device.offsets_read, [(2, 1, 0), (2, 2, 0)])
        self.assertEqual(engine.download_warnings, [])


class LongManualRecordingDownload(unittest.TestCase):
    """psytrap, 2026-11-05: one 12 h Manual-mode recording with the finger out for an hour
    towards the end; every second compared with what the device holds."""

    def download(self):
        device = hwsim.SyntheticManualOximeter()
        with hwsim.VirtualClock().patch(), quiet():
            engine = SerialDeviceEngine(device)
            sessions = engine.list_sessions()
            records = engine.download_all_sessions()
        return device, engine, sessions, records

    def test_the_recording_is_listed_as_one_12_hour_manual_session(self):
        _, _, sessions, _ = self.download()
        self.assertEqual(len(sessions), 1)
        self.assertTrue(sessions[0].manual)
        self.assertEqual(sessions[0].record_count, 12 * 3600)
        self.assertEqual(sessions[0].timestamp, datetime(2026, 11, 8, 21, 0, 0))

    def test_every_second_arrives(self):
        _, engine, _, records = self.download()
        expected = hwsim.manual_records()
        self.assertEqual(len(records), len(expected))
        got = [(record["spo2"], record["heart_rate"]) for record in records]
        wrong = next((second for second in range(len(expected)) if got[second] != expected[second]), None)
        self.assertIsNone(wrong, "first wrong second")
        self.assertEqual(records[0]["timestamp"], "2026-11-08T21:00:00")
        self.assertEqual(records[-1]["timestamp"], "2026-11-09T08:59:59")
        self.assertEqual(engine.download_warnings, [])

    def test_the_finger_is_out_for_one_hour_towards_the_end(self):
        _, _, _, records = self.download()
        missing = [second for second, record in enumerate(records) if record["spo2"] is None]
        self.assertEqual(missing, list(range(hwsim.MANUAL_FINGER_OUT, hwsim.MANUAL_FINGER_BACK)))
        self.assertEqual(len(missing), 3600)
        self.assertGreater(hwsim.MANUAL_FINGER_OUT, 10 * 3600)
        self.assertIsNotNone(records[-1]["spo2"])  # the finger is back for the last 26 minutes

    def test_both_series_are_read_in_one_request_each(self):
        device, _, _, _ = self.download()
        self.assertEqual(device.requests, [(0xA3, 0), (0xA2, 0)])  # 1600 subframes, no resume


class Finding01OffsetPast14Bits(unittest.TestCase):
    def test_third_offset_byte(self):
        command = build_session_page_command(1, 1, 16384 + 5, 1)
        self.assertEqual(list(command[5:8]), [5, 0, 1])
        self.assertEqual(command[8], sum(command[:8]) & 0x7F)

    def test_short_offsets_send_the_same_bytes_as_before(self):
        command = build_session_page_command(2, 3, 300, 1)
        self.assertEqual(list(command[:9]), [0x9D, 0x04, 0x02, 0x01, 0x03, 300 & 0x7F, 300 >> 7, 0x00,
                                             (0x9D + 0x04 + 0x02 + 0x01 + 0x03 + 44 + 2) & 0x7F])


class Finding02ManualFrameAcrossReads(unittest.TestCase):
    def test_subframe_split_over_two_reads_is_kept(self):
        frame = manual_subframe(manual.SPO2_DATA, 0)
        engine = SerialDeviceEngine(ScriptedDevice([frame[:9], frame[9:]]))
        got = engine._manual_frames(lambda frames: bool(frames), timeout=0.5)
        self.assertEqual(got, [frame])

    def test_split_frames_returns_the_cut_tail(self):
        frame = manual_subframe(manual.PULSE_DATA, 3)
        frames, rest = manual.split_frames(frame + frame[:5])
        self.assertEqual((frames, rest), ([frame], frame[:5]))


class Finding03LongPageReply(unittest.TestCase):
    def test_a_reply_longer_than_2_s_is_read_in_its_own_loop(self):
        clock = hwsim.VirtualClock()
        frames = [header_frame() for _ in range(40)]
        device = ScriptedDevice([None] * 4 + frames, clock=clock, step=0.1)  # 4 s of reply
        with clock.patch(), quiet():
            engine = SerialDeviceEngine(device)
            records = engine.download_session(SessionInfo(session_id=1, user_id=1, record_count=40,
                                                          stored_duration_seconds=40))
        self.assertEqual(len(records), 40)
        pulse_requests = [index for index, (kind, data) in enumerate(device.log)
                          if kind == "write" and data[:3] == bytes([0x9D, 0x04, 0x02])]
        last_frame_read = max(index for index, (kind, data) in enumerate(device.log) if kind == "read" and data)
        self.assertTrue(not pulse_requests or pulse_requests[0] > last_frame_read)


EB = bytes([0xEB, 0x00, 0x04, 64, 0x00, 96] + [0] * 58)


class Finding04And05StreamDrain(unittest.TestCase):
    def test_non_stream_reply_after_the_stream_is_kept(self):
        reply = bytes([0xF0, 0x70]) + bytes(62)
        engine = SerialDeviceEngine(ScriptedDevice([EB] * 10 + [EB, reply]))
        engine.wait_for_eb_stream(target_count=10, max_timeout=2.0)
        self.assertEqual(engine.buffer.peek(2), bytes([0xF0, 0x70]))

    def test_drain_waits_200_ms_for_late_stream_reports(self):
        device = ScriptedDevice([EB] * 10 + [None, None, None, EB])
        engine = SerialDeviceEngine(device)
        engine.wait_for_eb_stream(target_count=10, max_timeout=2.0)
        self.assertEqual(device.responses, [])  # the late report was drained, not left for later


class Finding06FlushClearsTheBuffer(unittest.TestCase):
    def test_partial_frame_is_dropped(self):
        engine = SerialDeviceEngine(ScriptedDevice([]))
        engine.buffer.write(bytes([0xED, 0x04, 0x01]))
        engine._manual_carry = b"\xd3\x00"
        engine._flush_before_command()
        self.assertEqual((len(engine.buffer), engine._manual_carry), (0, b""))


class FailingDevice:
    def read_report(self, size=64):
        raise OSError(19, "No such device")

    def write_report(self, data):
        pass

    def close(self):
        pass


class Finding07UnplugIsAnError(unittest.TestCase):
    def test_reader_failure_is_raised(self):
        engine = SerialDeviceEngine(FailingDevice(), background_reader=True)
        engine._reader_thread.join(timeout=2)
        with self.assertRaises(engine_device.DeviceDisconnectedError):
            engine._dequeue_report()
        engine.close()

    def test_cli_reports_it_without_a_traceback_hint(self):
        def handler(args):
            raise engine_device.DeviceDisconnectedError("The device stopped answering (unplugged?): x")

        with patch("sys.stderr", new_callable=io.StringIO) as error_output:
            self.assertEqual(cli.run_guarded(handler, None), 1)
        self.assertIn("stopped answering", error_output.getvalue())
        self.assertNotIn("unexpected error", error_output.getvalue())


def recording(entry, timestamp, count):
    return SessionInfo(session_id=entry, user_id=1, record_count=count, stored_duration_seconds=count,
                       timestamp=timestamp)


class Finding08SingleEraseVerification(unittest.TestCase):
    def _clear(self, before, after, session_id=1):
        engine = SerialDeviceEngine(ScriptedDevice([]))
        with patch.object(engine, "list_sessions", return_value=after), \
                patch.object(engine, "_clear_auto_entry"), quiet():
            return engine._clear_auto(session_id, before)

    def test_missing_start_times(self):
        before = [recording(1, None, 60), recording(2, None, 120)]
        self.assertTrue(self._clear(before, [recording(1, None, 120)]))

    def test_twin_with_the_same_start(self):
        start = datetime(2026, 11, 1, 22, 0, 0)
        before = [recording(1, start, 60), recording(2, start, 60)]
        self.assertTrue(self._clear(before, [recording(1, start, 60)]))

    def test_nothing_erased_is_a_failure(self):
        start = datetime(2026, 11, 1, 22, 0, 0)
        before = [recording(1, start, 60), recording(2, start, 60)]
        self.assertFalse(self._clear(before, list(before)))

    def test_erase_all_needs_an_empty_list(self):
        before = [recording(1, None, 60)]
        self.assertTrue(self._clear(before, [], session_id=0))
        self.assertFalse(self._clear(before, [recording(1, datetime(2026, 1, 1), 5)], session_id=0))


class Finding10LateReplyKeepsTheSerial(unittest.TestCase):
    def test_first_serial_reply_wins(self):
        def text_report(opcode, text):
            body = bytes([opcode]) + text.encode().ljust(15, b"\x00")
            return body + bytes(64 - len(body))

        responses = [None, None, None, None,  # handshake, clock, AD, 81
                     None,                    # nothing stale before 8E: the flush ends here
                     text_report(0xF1, "SN123456"), text_report(0xF1, "LATE9999"), None]
        engine = SerialDeviceEngine(ScriptedDevice(responses))
        with patch("fiedle400.engine.device.time.sleep"):
            info = engine.read_device_info()["device_info"]
        self.assertEqual(info.serial_number, "SN123456")

    def test_stale_reply_before_the_query_is_flushed(self):
        stale = bytes([0xF1]) + b"STALE000".ljust(15, b"\x00") + bytes(48)
        real = bytes([0xF1]) + b"SN123456".ljust(15, b"\x00") + bytes(48)
        engine = SerialDeviceEngine(ScriptedDevice([None, None, None, None, stale, None, real]))
        with patch("fiedle400.engine.device.time.sleep"):
            info = engine.read_device_info()["device_info"]
        self.assertEqual(info.serial_number, "SN123456")


class Finding11StaleRepeatsDoNotEndARound(unittest.TestCase):
    def test_stale_repeat_does_not_force_a_resume(self):
        clock = hwsim.VirtualClock()
        first, second = manual_subframe(manual.SPO2_DATA, 0), manual_subframe(manual.SPO2_DATA, 1)
        # Subframe 0, a pause that ends the round, then a stale repeat of 0 before subframe 1.
        device = ScriptedDevice([first, None, None, None, None, first, second], clock=clock, step=0.1)
        with clock.patch():
            engine = SerialDeviceEngine(device)
            values = engine._manual_series(manual.SPO2_REQUEST, manual.SPO2_DATA, 2 * manual.SAMPLES_PER_SUBFRAME)
        self.assertEqual(len(values), 54)
        resumes = [data for kind, data in device.log if kind == "write" and data[:2] == bytes([0xA3, 0x7F])]
        self.assertEqual(resumes, [])


class Finding12BufferCapacity(unittest.TestCase):
    def test_oversized_write_is_capped_and_counted(self):
        buffer = SerialByteStreamBuffer(max_capacity=8)
        buffer.write(bytes(range(20)))
        self.assertEqual((len(buffer), buffer.dropped_bytes, buffer.peek(1)), (8, 12, bytes([12])))

    def test_overflow_during_a_download_is_a_warning(self):
        engine = SerialDeviceEngine(ScriptedDevice([None, None, header_frame()]))
        engine.buffer = SerialByteStreamBuffer(max_capacity=16)
        with quiet():
            engine.download_session(SessionInfo(session_id=1, user_id=1, record_count=1, stored_duration_seconds=1))
        self.assertTrue(any("overflowed" in warning for warning in engine.download_warnings))


class Finding13EveryCommandIsInTheDump(unittest.TestCase):
    def test_device_info_and_index_commands_are_traced(self):
        engine = SerialDeviceEngine(ScriptedDevice([]))
        engine.dump_file = io.StringIO()
        with patch("fiedle400.engine.device.time.sleep"):
            engine.read_device_info()
            engine._list_sessions_once()
            engine.read_rtc_time()
            engine.unlock_handshake()
        out_lines = [line for line in engine.dump_file.getvalue().splitlines() if "[OUT]" in line]
        self.assertGreaterEqual(len(out_lines), 11)


if __name__ == "__main__":
    unittest.main()
