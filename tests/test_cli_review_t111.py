"""T-111: the CLI code-review findings, one test class per finding (numbers as in the ticket)."""

import io
import os
import sys
import tempfile
import types
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

from fiedle400 import browser, cli, device_helpers, protocol
from fiedle400.serial_engine import SerialDeviceEngine

PO400_DESCRIPTOR = {"vid_hex": "28E9", "pid_hex": "028A"}


def _sessions(count=2):
    return [protocol.SessionInfo(session_id=number, user_id=1, record_count=60, stored_duration_seconds=60,
                                 timestamp=datetime(2026, 9, 6, 10 + number, 0, 0))
            for number in range(1, count + 1)]


def _mock_device(descriptor=PO400_DESCRIPTOR):
    device = MagicMock()
    device.connect.return_value = "/dev/hidraw_test"
    device.get_descriptor_info.return_value = descriptor
    device.backend_name = "hidraw"
    device.protocol = "po400"
    return device


def _run_main(argv):
    """Runs cli.main(argv) with the handler replaced; returns the parsed args."""
    seen = {}

    def capture(handler, args):
        seen["handler"], seen["args"] = handler, args
        return 0

    with patch.object(cli, "run_guarded", side_effect=capture), patch("sys.stdout", new_callable=io.StringIO):
        with SwallowSystemExit():
            cli.main(argv)
    return seen["handler"], seen["args"]


class SwallowSystemExit:
    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        return kind is SystemExit


class Finding01DeviceBeforeSubcommand(unittest.TestCase):
    def test_device_before_the_subcommand_reaches_clear(self):
        handler, args = _run_main(["-d", "/dev/hidraw3", "clear", "-y"])
        self.assertIs(handler, cli.command_clear)
        self.assertEqual(args.device, "/dev/hidraw3")

    def test_options_before_the_subcommand_reach_every_device_command(self):
        for command in ("info", "sessions", "download", "clear", "set-time", "selftest"):
            _, args = _run_main(["-d", "/dev/hidraw3", "-v", "-b", "hid", command])
            self.assertEqual((args.device, args.verbose, args.backend), ("/dev/hidraw3", 1, "hid"), command)

    def test_options_after_the_subcommand_still_work(self):
        _, args = _run_main(["info", "-d", "/dev/hidraw4", "-vv", "-b", "serial"])
        self.assertEqual((args.device, args.verbose, args.backend), ("/dev/hidraw4", 2, "serial"))

    def test_removed_download_aliases_are_rejected(self):
        for flag in ("--debug", "-a", "--all"):
            with patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit) as caught:
                cli.main(["download", flag])
            self.assertEqual(caught.exception.code, 2, flag)

    def test_defaults_without_options(self):
        _, args = _run_main(["clear"])
        self.assertEqual((args.device, args.verbose, args.backend), (None, 0, None))


class Finding03EraseGuardFailsClosed(unittest.TestCase):
    def test_po400_usb_id_may_erase(self):
        self.assertTrue(device_helpers.erase_supported(_mock_device()))

    def test_unreadable_descriptor_may_not_erase(self):
        device = _mock_device()
        device.get_descriptor_info.side_effect = OSError("gone")
        self.assertFalse(device_helpers.erase_supported(device))

    def test_missing_usb_id_may_not_erase(self):
        self.assertFalse(device_helpers.erase_supported(_mock_device(descriptor={})))

    def test_other_usb_id_may_not_erase(self):
        self.assertFalse(device_helpers.erase_supported(_mock_device(descriptor={"vid_hex": "0483", "pid_hex": "5751"})))


class _ScriptedDevice:
    """A test double that answers reads from a list (SerialDeviceEngine treats `responses` as a mock)."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.written = []

    def write_report(self, data):
        self.written.append(bytes(data))

    def read_report(self, size=64):
        return self.responses.pop(0) if self.responses else None

    def close(self):
        pass


def _report(*head):
    return bytes(head) + bytes(64 - len(head))


class Finding05SetTimeReportsTheTruth(unittest.TestCase):
    def _set_time(self, engine):
        with patch("fiedle400.cli.PulsoxHidDevice", return_value=_mock_device()), \
                patch("fiedle400.cli.serial_engine.make_engine", return_value=engine), \
                patch("sys.stdout", new_callable=io.StringIO) as output:
            code = cli.command_set_time(MagicMock(timestamp="2026-11-05 07:00:00", device=None, backend=None, verbose=0))
        return code, output.getvalue()

    def test_unconfirmed_clock_set_fails(self):
        engine = MagicMock(protocol="po400")
        engine.set_rtc_time.return_value = False
        code, output = self._set_time(engine)
        self.assertEqual(code, 1)
        self.assertNotIn("Successfully", output)

    def test_ctrl_c_is_not_reported_as_success(self):
        engine = MagicMock(protocol="po400")
        engine.set_rtc_time.side_effect = KeyboardInterrupt
        code, output = self._set_time(engine)
        self.assertEqual(code, 130)
        self.assertNotIn("Successfully", output)

    def test_confirmed_clock_set_succeeds(self):
        engine = MagicMock(protocol="po400")
        engine.set_rtc_time.return_value = True
        code, output = self._set_time(engine)
        self.assertEqual(code, 0)
        self.assertIn("Successfully", output)

    def test_engine_needs_the_f3_reply(self):
        # The A7 handshake reply is flushed, then the F3 reply to 0x83 confirms.
        engine = SerialDeviceEngine(_ScriptedDevice([_report(0xF0, 0x70), None, _report(0xF3, 0x00, 0x73)]))
        self.assertTrue(engine.set_rtc_time(datetime(2026, 11, 5, 7, 0, 0)))

    def test_engine_does_not_take_another_report_as_confirmation(self):
        stream = _report(0xEB, 0x00, 0x05, 0x62, 0x48)  # a live-stream report, not a clock-set reply
        engine = SerialDeviceEngine(_ScriptedDevice([None, stream, _report(0xF0, 0x70)]))
        self.assertFalse(engine.set_rtc_time(datetime(2026, 11, 5, 7, 0, 0)))


class Finding06CtrlCDoesNotSavePartialFile(unittest.TestCase):
    def test_download_interrupted_by_ctrl_c_saves_nothing_and_exits_130(self):
        engine = MagicMock(protocol="po400")

        def interrupted(records_out=None, **_):
            records_out.append({"timestamp": "2026-09-06T11:00:00", "spo2": 97, "heart_rate": 60, "flags": "ok"})
            raise KeyboardInterrupt

        engine.download_all_sessions.side_effect = interrupted
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "night.csv")
            with patch("fiedle400.cli.PulsoxHidDevice", return_value=_mock_device()), \
                    patch("fiedle400.cli.serial_engine.make_engine", return_value=engine), \
                    patch("sys.stdout", new_callable=io.StringIO) as output, \
                    self.assertRaises(SystemExit) as caught:
                cli.main(["download", "-o", target])
            self.assertEqual(caught.exception.code, 130)
            self.assertFalse(os.path.exists(target))
        self.assertIn("Nothing saved", output.getvalue())

    def test_download_with_nothing_finished_saves_nothing(self):
        engine = MagicMock(protocol="po400")
        engine.download_all_sessions.side_effect = KeyboardInterrupt
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "night.csv")
            with patch("fiedle400.cli.PulsoxHidDevice", return_value=_mock_device()), \
                    patch("fiedle400.cli.serial_engine.make_engine", return_value=engine), \
                    patch("sys.stdout", new_callable=io.StringIO) as output:
                code = cli.command_download(MagicMock(session=0, output=target, format="csv", timeout=0,
                                                      dump=None, verbose=0, device=None, backend=None))
            self.assertFalse(os.path.exists(target))
        self.assertEqual(code, 130)
        self.assertIn("Nothing saved", output.getvalue())

    def test_engine_fills_records_out_session_by_session(self):
        engine = SerialDeviceEngine(_ScriptedDevice([]))
        collected = []
        with patch.object(engine, "list_sessions", return_value=_sessions(2)), \
                patch.object(engine, "download_session", side_effect=[[{"spo2": 1}], KeyboardInterrupt]), \
                patch("sys.stdout", new_callable=io.StringIO):
            with self.assertRaises(KeyboardInterrupt):
                engine.download_all_sessions(records_out=collected)
        self.assertEqual(collected, [{"spo2": 1}])


class _FakeKey:
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _fake_winreg(command):
    module = types.ModuleType("winreg")
    module.HKEY_CURRENT_USER, module.HKEY_CLASSES_ROOT = "HKCU", "HKCR"
    module.OpenKey = lambda root, path: _FakeKey("FirefoxURL" if root == "HKCU" else command)
    module.QueryValueEx = lambda key, name: (key.value, 1)
    return module


class Finding09WindowsBrowserPlaceholders(unittest.TestCase):
    def _argv(self, command):
        with patch.dict(sys.modules, {"winreg": _fake_winreg(command)}):
            return browser._resolve_windows_browser_argv(r"C:\Data\night.html")

    def test_percent_one(self):
        self.assertEqual(self._argv(r'"C:\Program Files\Firefox\firefox.exe" -osint -url "%1"'),
                         [r"C:\Program Files\Firefox\firefox.exe", "-osint", "-url", r"C:\Data\night.html"])

    def test_percent_l(self):
        self.assertEqual(self._argv(r'"C:\B\browser.exe" %L'), [r"C:\B\browser.exe", r"C:\Data\night.html"])

    def test_placeholder_inside_a_token(self):
        self.assertEqual(self._argv(r'"C:\B\browser.exe" -url=%1'), [r"C:\B\browser.exe", r"-url=C:\Data\night.html"])

    def test_no_placeholder_appends_the_file(self):
        self.assertEqual(self._argv(r'"C:\B\browser.exe"'), [r"C:\B\browser.exe", r"C:\Data\night.html"])


class Finding10LinuxExecQuoting(unittest.TestCase):
    def test_quoted_program_path_with_spaces(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "browser.desktop"), "w", encoding="utf-8") as entry:
                entry.write('[Desktop Entry]\nExec="/opt/My Browser/browser" --new-window %u\n')
            result = MagicMock(returncode=0, stdout="browser.desktop\n")
            with patch("fiedle400.browser.subprocess.run", return_value=result), \
                    patch("fiedle400.browser._LINUX_DESKTOP_DIRECTORIES", (folder,)):
                argv = browser._resolve_linux_browser_argv("/data/night.html")
        self.assertEqual(argv, ["/opt/My Browser/browser", "--new-window", "/data/night.html"])

    def test_unbalanced_quotes_fall_back(self):
        self.assertIsNone(browser._desktop_exec_argv('"/opt/browser %u', "/x.html"))


class Finding13SharedConnectHelper(unittest.TestCase):
    def test_commands_share_one_connect_helper(self):
        with patch("fiedle400.cli.PulsoxHidDevice", side_effect=OSError("no device")), \
                patch("sys.stdout", new_callable=io.StringIO) as output:
            for handler in (cli.command_info, cli.command_sessions, cli.command_set_time):
                self.assertEqual(handler(MagicMock(device=None, backend=None, verbose=0, timestamp=None)), 1)
        self.assertEqual(output.getvalue().count("Error connecting: no device"), 3)


if __name__ == "__main__":
    unittest.main()
