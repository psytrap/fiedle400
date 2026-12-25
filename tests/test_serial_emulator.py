"""The Arduino serial emulator (hardware/serial-emulator/) against fiedle400's real serial code.

The emulator's core (emulator.h) is built for the PC (host_sim.cpp) and served on a
pseudo-terminal, so these tests run SerialBackend over real termios, as on a USB-serial port.
They prove the sketch answers like the mock tests' FakeOximeter (protocol C) and like the
2014 protocol-B capture (PO-250, T-105); how a real PO-250/PO-300 answers is still open
(T-102, T-105). Skipped without a C++ compiler or pty.
"""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
EMULATOR_DIRECTORY = os.path.join(ROOT, "hardware", "serial-emulator")
sys.path.insert(0, EMULATOR_DIRECTORY)
import make_trace  # noqa: E402

sys.path.insert(0, HERE)  # hwsim, for the long-recording model's data

from fiedle400 import config, serial_engine  # noqa: E402
from fiedle400.hid_driver import PulsoxHidDevice  # noqa: E402

CXX = shutil.which("g++") or shutil.which("c++")
PREFLIGHT = config.getenv("FIEDLE400_PREFLIGHT") == "1"
OPT_IN = "Long pre-flight run: set FIEDLE400_PREFLIGHT=1 (release gate G11)."


class TestTraceData(unittest.TestCase):
    def test_trace_data_h_matches_the_fixtures(self):
        with open(make_trace.OUT, encoding="utf-8") as file:
            self.assertEqual(file.read(), make_trace.render(),
                             "run python3 hardware/serial-emulator/make_trace.py")


@unittest.skipUnless(CXX and sys.platform != "win32", "needs a C++ compiler and a pseudo-terminal")
class TestHostSim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.binary = os.path.join(cls.tmp, "host_sim")
        subprocess.run([CXX, "-O2", "-o", cls.binary, os.path.join(EMULATOR_DIRECTORY, "host_sim.cpp")], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def connect(self, model="po400", faults="none"):
        link = os.path.join(self.tmp, "ttyACM-emu")
        simulator = subprocess.Popen([self.binary, link, model, faults], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(simulator.stdout.close)
        self.addCleanup(simulator.wait)
        self.addCleanup(simulator.kill)
        simulator.stdout.readline()  # the link exists once this is printed
        device = PulsoxHidDevice(device_path=link)
        with contextlib.redirect_stdout(io.StringIO()):
            device.connect()
        self.addCleanup(device.close)
        return device, serial_engine.make_engine(device)

    def quietly(self, function, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            return function(*args)

    def test_po400_probe_lists_and_downloads_the_214_second_auto_recording(self):
        device, engine = self.connect()
        self.assertEqual(device._backend.model_string, "50F")
        (session,) = self.quietly(engine.list_sessions)
        self.assertEqual((session.manual, session.record_count), (False, 214))
        self.assertEqual(len(self.quietly(engine.download_session, session)), 214)

    def test_po250_speaks_protocol_b_and_downloads_like_the_replay_test(self):
        """The default model (no jumper): matches tests/test_protocol_b.py's capture replay."""
        device, engine = self.connect("po250")
        self.assertEqual((device.protocol, device.model_string), ("cms50f37", "EMU-250"))
        (session,) = self.quietly(engine.list_sessions)
        self.assertEqual((session.record_count, session.timestamp.isoformat()), (20904, "2014-08-03T03:18:48"))
        records = self.quietly(engine.download_session, session)
        self.assertEqual(len(records), 8202)
        self.assertEqual(len(engine.download_warnings), 1)

    def test_po300_speaks_protocol_c(self):
        device, engine = self.connect("po300")
        self.assertEqual((device.protocol, device.model_string), ("po400", "EMU-300"))
        self.assertEqual(len(self.quietly(engine.list_sessions)), 1)

    def test_po300_erase_hides_sessions_until_the_model_is_asked_again(self):
        """psytrap, 2026-11-05: a test quirk (not real PO-300 behavior, never captured) -- an
        unanswered erase (`9D 7F...`) makes the emulator report no sessions until a model-string
        query (`81 01`) is sent, which resets it. Verified against a real Arduino Uno first."""
        from fiedle400.protocol import Framing, Opcode
        from fiedle400.protocol.commands import (
            build_delete_all_command,
            build_hid_command,
        )
        device, engine = self.connect("po300")
        self.assertEqual(len(self.quietly(engine.list_sessions)), 1)
        device._backend.write_report(build_delete_all_command())  # 0x00-padded: write_report is fine
        self.assertEqual(len(self.quietly(engine.list_sessions)), 0)
        device._backend.write_raw(build_hid_command(Opcode.MODEL_QUERY, [0x01]))  # 0x80-padded: write_raw, not
        device._backend.read_report(Framing.REPORT_LENGTH)                        # write_report, or it's truncated
        self.assertEqual(len(self.quietly(engine.list_sessions)), 1)

    def test_po250_erase_hides_sessions_until_the_model_is_asked_again(self):
        """psytrap, 2026-11-05: same quirk as above, protocol B (`AE` erase, `A8` model query)."""
        import hwsim

        from fiedle400.protocol import Framing, cms50f37
        device, engine = self.connect("po250")
        self.assertEqual(len(self.quietly(engine.list_sessions)), 1)
        # write_raw, not write_report: protocol B's 9-byte frames end in 0x80 padding that
        # write_report's unpad_report would strip, same pitfall as the model query above.
        device._backend.write_raw(cms50f37.build_command(hwsim.PROTOCOL_B_ERASE_OPCODE, session=0, user=1))
        self.assertEqual(len(self.quietly(engine.list_sessions)), 0)
        device._backend.write_raw(cms50f37.build_command(cms50f37.MODEL, session=0, user=0))
        device._backend.read_report(Framing.REPORT_LENGTH)
        self.assertEqual(len(self.quietly(engine.list_sessions)), 1)

    def ask_model(self, device):
        """Reads the model string again (`81 01`), as every new fiedle400 command does."""
        from fiedle400.protocol import Framing, Opcode
        from fiedle400.protocol.commands import build_hid_command
        device._backend.write_raw(build_hid_command(Opcode.MODEL_QUERY, [0x01]))
        device._backend.read_report(Framing.REPORT_LENGTH)

    def test_clear_all_succeeds_until_the_model_is_read_again(self):
        """T-116: fiedle400's own erase-all (the engine `clear` runs) succeeds against the
        emulator, its re-list in the same connection sees nothing, and the recording is back
        once the model string is read."""
        device, engine = self.connect("po300")
        engine._sleep = lambda seconds: None
        with mock.patch("fiedle400.engine.device.erase_supported", return_value=True):
            self.assertTrue(self.quietly(engine.clear_memory, 0))
        self.assertEqual(self.quietly(engine.list_sessions), [])
        self.ask_model(device)
        self.assertEqual(len(self.quietly(engine.list_sessions)), 1)

    def test_clear_one_recording_erases_nothing_like_the_real_po400(self):
        """T-116 / T-074: a single erase gets only `F0 70`, as on the real PO-400."""
        device, engine = self.connect("po300")
        engine._sleep = lambda seconds: None
        with mock.patch("fiedle400.engine.device.erase_supported", return_value=True):
            self.assertFalse(self.quietly(engine.clear_memory, 1))
        self.assertTrue(engine.single_erase_unsupported)
        self.assertEqual(len(self.quietly(engine.list_sessions)), 1)

    def test_clear_of_the_manual_recording_succeeds_until_the_model_is_read_again(self):
        """T-116: `A1` (Manual erase) hides the Manual recording; the model string brings it back."""
        device, engine = self.connect("po300longmanual")
        engine._sleep = lambda seconds: None
        with mock.patch("fiedle400.engine.device.erase_supported", return_value=True):
            self.assertTrue(self.quietly(engine.clear_memory, 0))
        self.assertEqual(self.quietly(engine.list_sessions), [])
        self.ask_model(device)
        (session,) = self.quietly(engine.list_sessions)
        self.assertTrue(session.manual)

    @unittest.skipUnless(PREFLIGHT, OPT_IN)
    def test_po300long_serves_two_consecutive_12_hour_recordings_and_20_small_ones(self):
        """psytrap, 2026-11-05: the emulator's long-recording model (`po300long`, sketch
        serial-emulator-po300-long) holds tests/hwsim.py's LONG_SESSIONS; every second of every
        recording must arrive as generated."""
        import hwsim
        device, engine = self.connect("po300long")
        sessions = self.quietly(engine.list_sessions)
        self.assertEqual([(session.session_id, session.record_count) for session in sessions],
                         [(entry, samples) for _, entry, _, samples in hwsim.LONG_SESSIONS])
        records = self.quietly(engine.download_all_sessions)
        for index, (_, entry, _, samples) in enumerate(hwsim.LONG_SESSIONS):
            spo2, pulse = hwsim.long_recording_values(index)
            got = [record for record in records if record["session_id"] == entry]
            self.assertEqual(len(got), samples, f"recording {entry}")
            wrong = next((second for second, record in enumerate(got)
                          if (record["spo2"], record["heart_rate"]) != (spo2[second], pulse[second])), None)
            self.assertIsNone(wrong, f"recording {entry}: first wrong second")

    @unittest.skipUnless(PREFLIGHT, OPT_IN)
    def test_po300longmanual_serves_a_12_hour_manual_recording_with_the_finger_out(self):
        """psytrap, 2026-11-05: model `po300longmanual` (sketch serial-emulator-po300-long-manual)
        holds tests/hwsim.py's 12 h Manual recording, finger out for an hour towards the end."""
        import hwsim
        _, engine = self.connect("po300longmanual")
        (session,) = self.quietly(engine.list_sessions)
        self.assertEqual((session.manual, session.record_count), (True, hwsim.MANUAL_SAMPLES))
        records = self.quietly(engine.download_session, session)
        expected = hwsim.manual_records()
        self.assertEqual(len(records), len(expected))
        got = [(record["spo2"], record["heart_rate"]) for record in records]
        wrong = next((second for second in range(len(expected)) if got[second] != expected[second]), None)
        self.assertIsNone(wrong, "first wrong second")

    def test_a_silent_port_fails_the_probe(self):
        device, _ = self.connect(faults="silent")
        self.assertIsNone(device._backend.model_string)

    def test_a_bad_checksum_fails_the_probe(self):
        device, _ = self.connect(faults="badsum")
        self.assertIsNone(device._backend.model_string)

    def test_a_cms50f_is_refused_by_its_model_string(self):
        """cms50f: the same protocol and data as the PO-250, but the device names itself
        CMS50F, so fiedle400 refuses it (T-105) -- over a real compiled binary and a
        pseudo-terminal, not just the Python-level fakes in test_protocol_b.py."""
        link = os.path.join(self.tmp, "ttyACM-emu")
        simulator = subprocess.Popen([self.binary, link, "cms50f"], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(simulator.stdout.close)
        self.addCleanup(simulator.wait)
        self.addCleanup(simulator.kill)
        simulator.stdout.readline()
        device = PulsoxHidDevice(device_path=link)
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(RuntimeError) as context:
                device.connect()
        self.assertIn("CMS50F", str(context.exception))
        self.assertIn("only for the PO-250", str(context.exception))

if __name__ == "__main__":
    unittest.main()
