"""T-117: long-recording downloads through the simulated hardware, as pre-flight checks.

psytrap, 2026-11-05: two consecutive 12 h Auto recordings plus 20 small ones (22 in all) and
one 12 h Manual recording on a simulated PO-400, through the real HID code paths, with the
reports framed the way the PO-400's HID side can frame them: 0xFF fill out of step with the
packets, a random offset to the first packet, packets running on into the next report, two
packets in one report (`hwsim.HidFramer`). The same 22 recordings on a simulated PO-250 over
USB serial, a byte stream with random read sizes and no 64-byte reports
(`hwsim.SyntheticPo250Port`). Every second is compared with what the device holds.

Each long run goes through PREFLIGHT_SEEDS different framings (or read sizes). They are opt-in,
like the live tests (psytrap: "only as pre-flight checks, not by default"):

    FIEDLE400_PREFLIGHT=1 python3 -m unittest tests.test_preflight_long -v

They are part of release gate G11 (docs/RELEASE_PLAN.md). The short `FramerSmoke` and
`Po250Smoke` cases run in the default suite, so the simulators themselves stay tested.
"""

import contextlib
import csv
import io
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwsim  # noqa: E402

from fiedle400 import cli, config, serial_engine, serial_port  # noqa: E402
from fiedle400.engine import SerialDeviceEngine  # noqa: E402
from fiedle400.engine import device as device_module  # noqa: E402
from fiedle400.hid_driver import PulsoxHidDevice  # noqa: E402

PREFLIGHT = config.getenv("FIEDLE400_PREFLIGHT") == "1"
LINUX = sys.platform.startswith("linux")
OPT_IN = "Long pre-flight run: set FIEDLE400_PREFLIGHT=1 (release gate G11)."
PREFLIGHT_SEEDS = range(5)
SMALL_SESSIONS = hwsim.LONG_SESSIONS[2:8]   # 1..28 samples: frame edges, quick
AUTO_TOTAL = sum(session[3] for session in hwsim.LONG_SESSIONS)


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


class Checks:
    """Every-second comparisons shared by the cases below (a mixin for TestCase)."""

    def assert_auto_records(self, records, sessions, value=None, numbered=False):
        """`value(recording, second)` -> (spo2, pulse) the device holds (default: the PO-400's
        long_spo2/long_pulse). `numbered`: recordings are numbered 1, 2, ... (the PO-250) instead
        of by their entry number."""
        value = value or (lambda recording, second: (hwsim.long_spo2(recording, second),
                                                     hwsim.long_pulse(recording, second)))
        self.assertEqual(len(records), sum(session[3] for session in sessions))
        by_entry = {}
        for record in records:
            by_entry.setdefault(record["session_id"], []).append(record)
        for index, (_, entry, start, samples) in enumerate(sessions):
            got = by_entry.get(index + 1 if numbered else entry, [])
            self.assertEqual(len(got), samples, f"recording {entry}")
            wrong = next((second for second, record in enumerate(got)
                          if (record["spo2"], record["heart_rate"]) != value(index, second)), None)
            self.assertIsNone(wrong, f"recording {entry}: first wrong second")
            first = datetime(2000 + start[0], *start[1:])
            self.assertEqual(got[0]["timestamp"], first.isoformat())
            self.assertEqual(got[-1]["timestamp"], (first + timedelta(seconds=samples - 1)).isoformat())

    def assert_manual_records(self, records):
        expected = hwsim.manual_records()
        self.assertEqual(len(records), len(expected))
        got = [(record["spo2"], record["heart_rate"]) for record in records]
        wrong = next((second for second in range(len(expected)) if got[second] != expected[second]), None)
        self.assertIsNone(wrong, "first wrong second")
        self.assertEqual(sum(1 for spo2, _ in got if spo2 is None), 3600)

    def assert_framing_was_rough(self, framer):
        """The framer really did what the test is about, not a lucky aligned run."""
        self.assertGreater(len(set(framer.lead_offsets)), 1)
        self.assertGreater(max(framer.lead_offsets), 32)
        self.assertGreater(framer.shared_reports, 0)


# --------------------------------------------------------------------------
# PO-400 through the Linux hidraw backend
# --------------------------------------------------------------------------
@unittest.skipUnless(LINUX, "LinuxHidrawBackend is Linux-only")
class HidrawCase(Checks, unittest.TestCase):
    def connect(self, device):
        simulator = hwsim.HidrawSim(device)
        simulator.__enter__()
        self.addCleanup(simulator.__exit__, None, None, None)
        clock = hwsim.VirtualClock().patch()
        clock.start()
        self.addCleanup(clock.stop)
        hid = PulsoxHidDevice(backend="hidraw")
        hid.connect()
        self.addCleanup(hid.close)
        return SerialDeviceEngine(hid)


@unittest.skipUnless(PREFLIGHT, OPT_IN)
class Po400HidrawLongAuto(HidrawCase):
    def test_22_recordings_arrive_every_second(self):
        for seed in PREFLIGHT_SEEDS:
            with self.subTest(seed=seed):
                device = hwsim.SyntheticOximeter(framer=hwsim.HidFramer(seed=1170 + seed))
                engine = self.connect(device)
                with quiet():
                    sessions = engine.list_sessions()
                    records = engine.download_all_sessions()
                self.assertEqual([(session.session_id, session.record_count) for session in sessions],
                                 [(entry, samples) for _, entry, _, samples in hwsim.LONG_SESSIONS])
                self.assert_auto_records(records, hwsim.LONG_SESSIONS)
                self.assert_framing_was_rough(device.framer)
                self.assertEqual(engine.download_warnings, [])


@unittest.skipUnless(PREFLIGHT, OPT_IN)
class Po400HidrawLongManual(HidrawCase):
    def test_the_12_hour_manual_recording_arrives_every_second(self):
        for seed in PREFLIGHT_SEEDS:
            with self.subTest(seed=seed):
                device = hwsim.SyntheticManualOximeter(framer=hwsim.HidFramer(seed=1180 + seed))
                engine = self.connect(device)
                with quiet():
                    sessions = engine.list_sessions()
                    records = engine.download_all_sessions()
                self.assertEqual(len(sessions), 1)
                self.assertTrue(sessions[0].manual)
                self.assert_manual_records(records)
                self.assert_framing_was_rough(device.framer)


@unittest.skipUnless(PREFLIGHT, OPT_IN)
@unittest.skipUnless(LINUX, "LinuxHidrawBackend is Linux-only")
class Po400CliLongAuto(unittest.TestCase):
    """The user's path: `fiedle400 download -f csv` writes all 22 recordings."""

    def test_download_writes_every_record(self):
        device = hwsim.SyntheticOximeter(framer=hwsim.HidFramer(seed=1172))
        with tempfile.TemporaryDirectory() as directory, hwsim.HidrawSim(device), hwsim.VirtualClock().patch(), \
                mock.patch.dict(os.environ), mock.patch("builtins.input", return_value="n"), \
                quiet(), contextlib.redirect_stderr(io.StringIO()):
            hwsim.scrub_environment()
            path = os.path.join(directory, "long.csv")
            try:
                exit_code = cli.main(["download", "--backend", "hidraw", "-f", "csv", "-o", path])
            except SystemExit as event:
                exit_code = event.code
            with open(path, newline="") as file:
                rows = list(csv.DictReader(file))
        self.assertIn(exit_code, (0, None))
        self.assertEqual(len(rows), AUTO_TOTAL)
        self.assertEqual(device.destructive, [])


# --------------------------------------------------------------------------
# PO-400 through HidBackend (the `hid` module: Windows, macOS, the shipped binary)
# --------------------------------------------------------------------------
class HidBackendCase(Checks, unittest.TestCase):
    def connect(self, device):
        for patcher in (mock.patch.dict(sys.modules, {"hid": hwsim.make_fake_hid_module(device)}),
                        mock.patch.object(device_module, "SIMULATED_DEVICE_ACTIVE", True),
                        hwsim.VirtualClock().patch()):
            patcher.start()
            self.addCleanup(patcher.stop)
        hid = PulsoxHidDevice(backend="hid")
        hid.connect()
        self.addCleanup(hid.close)
        return SerialDeviceEngine(hid)


@unittest.skipUnless(PREFLIGHT, OPT_IN)
class Po400HidBackendLong(HidBackendCase):
    def test_22_recordings_arrive_every_second(self):
        for seed in PREFLIGHT_SEEDS:
            with self.subTest(seed=seed):
                device = hwsim.SyntheticOximeter(framer=hwsim.HidFramer(seed=1190 + seed))
                engine = self.connect(device)
                with quiet():
                    records = engine.download_all_sessions()
                self.assert_auto_records(records, hwsim.LONG_SESSIONS)
                self.assert_framing_was_rough(device.framer)

    def test_the_12_hour_manual_recording_arrives_every_second(self):
        for seed in PREFLIGHT_SEEDS:
            with self.subTest(seed=seed):
                device = hwsim.SyntheticManualOximeter(framer=hwsim.HidFramer(seed=1200 + seed))
                engine = self.connect(device)
                with quiet():
                    records = engine.download_all_sessions()
                self.assert_manual_records(records)
                self.assert_framing_was_rough(device.framer)


class FramerSmoke(HidBackendCase):
    """Default suite: the framer and a short download through it (seconds, not minutes)."""

    def test_reports_are_64_bytes_with_0xff_fill_and_offset_packets(self):
        from fiedle400.protocol import ResponseHeader
        from fiedle400.protocol.decompression import (
            ED_STORED_SUBTYPE,
            ED_SUBFRAME_LENGTH,
            EOF_TERMINATOR_BYTE,
        )
        framer = hwsim.HidFramer(seed=3)
        ed_prefix = bytes([ResponseHeader.STORED_DATA, ED_STORED_SUBTYPE])
        fill_byte = bytes([EOF_TERMINATOR_BYTE])
        packets = [ed_prefix + bytes(ED_SUBFRAME_LENGTH - 2) for _ in range(6)]
        reports = framer.reports(packets)
        self.assertTrue(all(len(report) == hwsim.REPORT_LENGTH for report in reports))
        stream = b"".join(reports)
        lead = framer.lead_offsets[0]
        self.assertEqual(stream[:lead], fill_byte * lead)
        self.assertEqual(stream[lead:lead + 2], ed_prefix)
        self.assertEqual(stream.replace(fill_byte, b""), b"".join(packets).replace(fill_byte, b""))
        self.assertTrue(stream.endswith(fill_byte))

    def test_two_packets_can_share_a_report(self):
        from fiedle400.protocol import ResponseHeader
        framer = hwsim.HidFramer(seed=5, gap_chance=0)
        framer.reports([hwsim.COMMAND_ACK_FRAME, bytes([ResponseHeader.SESSION_INDEX]) + bytes(20)])
        self.assertEqual(framer.shared_reports, 1)

    def test_small_recordings_download_through_rough_framing(self):
        for seed in range(8):
            with self.subTest(seed=seed):
                device = hwsim.SyntheticOximeter(sessions=SMALL_SESSIONS, framer=hwsim.HidFramer(seed=seed))
                engine = self.connect(device)
                with quiet():
                    records = engine.download_all_sessions()
                self.assert_auto_records(records, SMALL_SESSIONS)
                self.assertEqual(len(engine.download_warnings), 0)


# --------------------------------------------------------------------------
# PO-250: protocol B over USB serial, no 64-byte reports
# --------------------------------------------------------------------------
class Po250Case(Checks, unittest.TestCase):
    def connect(self, port):
        clock = hwsim.VirtualClock()
        for patcher in (mock.patch.object(serial_port, "open_port", lambda path: port),
                        mock.patch.object(serial_port, "find_serial_candidates",
                                          lambda: [("/dev/ttyUSB0", "10C4", "EA60")]),
                        mock.patch.object(serial_port, "time", clock),
                        mock.patch("fiedle400.engine.cms50f37.time", clock)):
            patcher.start()
            self.addCleanup(patcher.stop)
        device = PulsoxHidDevice(device_path="/dev/ttyUSB0")
        with quiet():
            device.connect()
        self.addCleanup(device.close)
        engine = serial_engine.make_engine(device)
        self.assertEqual(engine.protocol, "cms50f37")
        return engine

    def download(self, port):
        engine = self.connect(port)
        with quiet():
            sessions = engine.list_sessions()
            records = engine.download_all_sessions()
        self.assertEqual(port.destructive, [])
        return engine, sessions, records


@unittest.skipUnless(PREFLIGHT, OPT_IN)
class Po250SerialLong(Po250Case):
    def test_22_recordings_arrive_every_second(self):
        for seed in PREFLIGHT_SEEDS:
            with self.subTest(seed=seed):
                port = hwsim.SyntheticPo250Port(seed=2500 + seed)
                engine, sessions, records = self.download(port)
                self.assertEqual([(session.session_id, session.record_count) for session in sessions],
                                 [(index + 1, samples) for index, (_, _, _, samples) in enumerate(hwsim.LONG_SESSIONS)])
                self.assert_auto_records(records, hwsim.LONG_SESSIONS, hwsim.po250_sample, numbered=True)
                self.assertEqual(sum(1 for record in records if record["spo2"] is None), 600)
                self.assertEqual(engine.download_warnings, [])
                self.assertGreater(len(port.read_sizes), 100)  # reads of many different sizes


class Po250Smoke(Po250Case):
    """Default suite: the PO-250 port with the small recordings."""

    def test_small_recordings_arrive_through_random_reads(self):
        for seed in range(4):
            with self.subTest(seed=seed):
                port = hwsim.SyntheticPo250Port(sessions=SMALL_SESSIONS, seed=seed)
                engine, sessions, records = self.download(port)
                self.assertEqual([session.record_count for session in sessions],
                                 [session[3] for session in SMALL_SESSIONS])
                self.assert_auto_records(records, SMALL_SESSIONS, numbered=True)
                self.assertEqual(engine.download_warnings, [])


if __name__ == "__main__":
    unittest.main()
