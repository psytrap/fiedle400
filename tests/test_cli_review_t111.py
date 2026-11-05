"""T-111: the CLI code-review findings, one test class per finding (numbers as in the ticket)."""

import io
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from unittest.mock import MagicMock, patch

from fiedle400 import cli, protocol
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


def _mock_engine(sessions):
    engine = MagicMock()
    engine.protocol = "po400"
    engine.unlock_handshake.return_value = 1
    engine.read_device_info.return_value = {"device_info": protocol.DeviceInfo(), "rtc_time_text": "x"}
    engine.list_sessions.return_value = sessions
    engine.download_session.return_value = [{"spo2": 98, "heart_rate": 65}]
    engine.download_warnings = []
    engine.clear_memory.return_value = True
    return engine


def _run_wizard(answers, engine, device=None, folder=""):
    """Runs the wizard with scripted answers; returns (exit code, output + prompts, export mock, device)."""
    device = device or _mock_device()
    answers = iter(answers)
    prompts = []

    def fake_input(prompt=""):
        prompts.append(prompt)
        return next(answers)

    buffer = io.StringIO()
    with patch("fiedle400.cli.PulsoxHidDevice", return_value=device), \
            patch("fiedle400.cli.serial_engine.make_engine", return_value=engine), \
            patch("fiedle400.cli._wizard_output_directory", return_value=folder, create=True), \
            patch("fiedle400.cli._export_records_to_file", side_effect=lambda records, name, fmt: os.path.abspath(name)) as export, \
            patch("fiedle400.cli._open_in_viewer", return_value=True), \
            patch("os.path.exists", return_value=False), \
            patch("builtins.input", side_effect=fake_input), redirect_stdout(buffer):
        code = cli.run_interactive_wizard(MagicMock(device=None, backend=None, verbose=0))
    return code, buffer.getvalue() + "\n".join(prompts), export, device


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
        for command in ("info", "sessions", "download", "clear", "read-time", "set-time", "detect", "selftest"):
            _, args = _run_main(["-d", "/dev/hidraw3", "-v", "-b", "hid", command])
            self.assertEqual((args.device, args.verbose, args.backend), ("/dev/hidraw3", 1, "hid"), command)

    def test_options_after_the_subcommand_still_work(self):
        _, args = _run_main(["info", "-d", "/dev/hidraw4", "-vv", "-b", "serial"])
        self.assertEqual((args.device, args.verbose, args.backend), ("/dev/hidraw4", 2, "serial"))
        _, args = _run_main(["download", "--debug"])
        self.assertEqual(args.verbose, 1)

    def test_defaults_without_options(self):
        _, args = _run_main(["clear"])
        self.assertEqual((args.device, args.verbose, args.backend), (None, 0, None))


class Finding02WizardEraseAfterPartialDownload(unittest.TestCase):
    def test_full_clean_download_keeps_the_yes_default(self):
        engine = _mock_engine(_sessions(2))
        code, output, _, _ = _run_wizard(["", "", "", "", "", "", "n"], engine)  # Enter at "Erase? [Y/n]"
        self.assertEqual(code, 0)
        self.assertIn("Erase recordings from device flash? [Y/n]", output)
        engine.clear_memory.assert_called_once_with(0, debug=0)

    def test_partial_download_warns_before_the_yes_default(self):
        # psytrap, 2026-11-05: [Y/n] stays; the prompt first names what would be lost.
        engine = _mock_engine(_sessions(3))
        code, output, _, _ = _run_wizard(["1", "", "", "", "n", "n"], engine)
        self.assertEqual(code, 0)
        self.assertIn("2 of the 3 recordings on the device were not downloaded", output)
        self.assertIn("including those", output)
        self.assertIn("Erase recordings from device flash? [Y/n]", output)
        engine.clear_memory.assert_not_called()

    def test_enter_still_erases_after_a_partial_download(self):
        engine = _mock_engine(_sessions(3))
        _run_wizard(["1", "", "", "", "", "n"], engine)
        engine.clear_memory.assert_called_once_with(0, debug=0)

    def test_download_warnings_are_named_before_the_erase_prompt(self):
        engine = _mock_engine(_sessions(1))

        def download_with_warning(session, debug=0):
            engine.download_warnings.append("missing samples")
            return [{"spo2": 98, "heart_rate": 65}]

        engine.download_session.side_effect = download_with_warning
        _, output, _, _ = _run_wizard(["a", "", "", "", "n", "n"], engine)
        self.assertIn("1 warning(s) were raised", output)
        self.assertIn("including those", output)


class Finding03EraseGuardFailsClosed(unittest.TestCase):
    def test_po400_usb_id_may_erase(self):
        self.assertTrue(cli._erase_supported(_mock_device()))

    def test_unreadable_descriptor_may_not_erase(self):
        device = _mock_device()
        device.get_descriptor_info.side_effect = OSError("gone")
        self.assertFalse(cli._erase_supported(device))

    def test_missing_usb_id_may_not_erase(self):
        self.assertFalse(cli._erase_supported(_mock_device(descriptor={})))

    def test_other_usb_id_may_not_erase(self):
        self.assertFalse(cli._erase_supported(_mock_device(descriptor={"vid_hex": "0483", "pid_hex": "5751"})))


class Finding04WizardUsesTheWorkdir(unittest.TestCase):
    def test_default_name_is_saved_in_the_working_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            _, output, export, _ = _run_wizard(["a", "", "", "n", "n", "n"], _mock_engine(_sessions(1)), folder=folder)
            self.assertEqual(os.path.dirname(export.call_args[0][1]), folder)
            self.assertIn(f"Folder: {folder}", output)

    def test_typed_relative_name_goes_into_the_working_directory_and_absolute_stays(self):
        self.assertEqual(cli._wizard_save_path("night.html", "/data"), os.path.join("/data", "night.html"))
        self.assertEqual(cli._wizard_save_path("/elsewhere/night.html", "/data"), "/elsewhere/night.html")

    def test_folder_follows_the_download_precedence(self):
        with patch("fiedle400.cli.config.resolve_workdir", return_value="/stored") as stored:
            self.assertEqual(cli._wizard_output_directory("/from-env"), "/from-env")
            stored.assert_not_called()
            self.assertEqual(cli._wizard_output_directory(None), "/stored")

    def test_wizard_reads_fiedle400_workdir(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.dict(os.environ, {"FIEDLE400_WORKDIR": folder}), \
                patch("fiedle400.cli.PulsoxHidDevice", return_value=_mock_device()), \
                patch("fiedle400.cli.serial_engine.make_engine", return_value=_mock_engine(_sessions(1))), \
                patch("fiedle400.cli._export_records_to_file", return_value=os.path.join(folder, "x.csv")) as export, \
                patch("builtins.input", side_effect=["a", "3", "", "n", "n"]), redirect_stdout(io.StringIO()):
            cli.run_interactive_wizard(MagicMock(device=None, backend=None, verbose=0))
        self.assertEqual(os.path.realpath(os.path.dirname(export.call_args[0][1])), os.path.realpath(folder))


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
        self.assertEqual(code, 1)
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


class Finding06CtrlCKeepsFinishedSessions(unittest.TestCase):
    def test_download_saves_the_sessions_finished_before_ctrl_c(self):
        engine = MagicMock(protocol="po400")

        def interrupted(records_out=None, **_):
            records_out.append({"timestamp": "2026-09-06T11:00:00", "spo2": 97, "heart_rate": 60, "flags": "ok"})
            raise KeyboardInterrupt

        engine.download_all_sessions.side_effect = interrupted
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "night.csv")
            with patch("fiedle400.cli.PulsoxHidDevice", return_value=_mock_device()), \
                    patch("fiedle400.cli.serial_engine.make_engine", return_value=engine), \
                    patch("sys.stdout", new_callable=io.StringIO) as output, SwallowSystemExit():
                cli.main(["download", "-o", target])
            self.assertTrue(os.path.exists(target))
        self.assertIn("finished before the interruption", output.getvalue())

    def test_download_with_nothing_finished_saves_nothing(self):
        engine = MagicMock(protocol="po400")
        engine.download_all_sessions.side_effect = KeyboardInterrupt
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "night.csv")
            with patch("fiedle400.cli.PulsoxHidDevice", return_value=_mock_device()), \
                    patch("fiedle400.cli.serial_engine.make_engine", return_value=engine), \
                    patch("sys.stdout", new_callable=io.StringIO) as output:
                code = cli.command_download(MagicMock(all=False, session=0, output=target, format="csv", timeout=0,
                                                      dump=None, verbose=0, device=None, backend=None))
            self.assertFalse(os.path.exists(target))
        self.assertEqual(code, 1)
        self.assertIn("no session had finished", output.getvalue())

    def test_engine_fills_records_out_session_by_session(self):
        engine = SerialDeviceEngine(_ScriptedDevice([]))
        collected = []
        with patch.object(engine, "list_sessions", return_value=_sessions(2)), \
                patch.object(engine, "download_session", side_effect=[[{"spo2": 1}], KeyboardInterrupt]), \
                patch("sys.stdout", new_callable=io.StringIO):
            with self.assertRaises(KeyboardInterrupt):
                engine.download_all_sessions(records_out=collected)
        self.assertEqual(collected, [{"spo2": 1}])

    def test_wizard_saves_finished_sessions_and_does_not_offer_erase(self):
        engine = _mock_engine(_sessions(2))
        engine.download_session.side_effect = [[{"spo2": 98, "heart_rate": 65}], KeyboardInterrupt]
        code, output, export, _ = _run_wizard(["a", "", ""], engine)
        self.assertEqual(code, 1)
        self.assertEqual(len(export.call_args[0][0]), 1)
        self.assertIn("finished before the interruption", output)
        self.assertNotIn("Erase", output)
        engine.clear_memory.assert_not_called()


class Finding08WizardFollowsTheSavedFormat(unittest.TestCase):
    def test_html_picked_but_csv_typed_does_not_offer_the_browser(self):
        _, output, _, _ = _run_wizard(["a", "1", "night.csv", "n", "n"], _mock_engine(_sessions(1)))
        self.assertNotIn("Open it in your browser now?", output)
        self.assertNotIn("Open it in the HTML viewer now?", output)

    def test_csv_picked_but_spo2_typed_offers_the_viewer(self):
        _, output, _, _ = _run_wizard(["a", "3", "night.spo2", "n", "n", "n"], _mock_engine(_sessions(1)))
        self.assertIn("Open it in the HTML viewer now?", output)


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
            return cli._resolve_windows_browser_argv(r"C:\Data\night.html")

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
            with patch("fiedle400.cli.subprocess.run", return_value=result), \
                    patch("fiedle400.cli._LINUX_DESKTOP_DIRECTORIES", (folder,)):
                argv = cli._resolve_linux_browser_argv("/data/night.html")
        self.assertEqual(argv, ["/opt/My Browser/browser", "--new-window", "/data/night.html"])

    def test_unbalanced_quotes_fall_back(self):
        self.assertIsNone(cli._desktop_exec_argv('"/opt/browser %u', "/x.html"))


class Finding11ReadTimeCtrlC(unittest.TestCase):
    def test_ctrl_c_exits_1(self):
        engine = MagicMock(protocol="po400")
        engine.read_rtc_time.side_effect = KeyboardInterrupt
        with patch("fiedle400.cli.PulsoxHidDevice", return_value=_mock_device()), \
                patch("fiedle400.cli.serial_engine.make_engine", return_value=engine), \
                patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(cli.command_read_time(MagicMock(device=None, backend=None, verbose=0)), 1)


class Finding12WizardUsesTheEngineHandshake(unittest.TestCase):
    def test_po400_handshake_goes_through_the_engine(self):
        engine = _mock_engine(_sessions(1))
        engine.unlock_handshake.return_value = 2
        _, output, _, device = _run_wizard(["q"], engine)
        engine.unlock_handshake.assert_called_once_with(debug=0)
        device.write_report.assert_not_called()
        self.assertIn("User #2", output)


class Finding13WizardConnectsOnce(unittest.TestCase):
    def test_menu_loop_does_not_reconnect_or_rescan(self):
        engine = _mock_engine(_sessions(2))
        _, _, _, device = _run_wizard(["x", "w", "n", "99", "q"], engine)  # typo, cancel, bad number, quit
        device.connect.assert_called_once()
        engine.unlock_handshake.assert_called_once()
        engine.read_device_info.assert_called_once()
        engine.list_sessions.assert_called_once()

    def test_index_is_read_again_after_an_erase(self):
        engine = _mock_engine(_sessions(2))
        _run_wizard(["c", "y", "y", "q"], engine)
        self.assertEqual(engine.list_sessions.call_count, 2)

    def test_commands_share_one_connect_helper(self):
        with patch("fiedle400.cli.PulsoxHidDevice", side_effect=OSError("no device")), \
                patch("sys.stdout", new_callable=io.StringIO) as output:
            for handler in (cli.command_info, cli.command_sessions, cli.command_read_time, cli.command_set_time,
                            cli.command_detect):
                self.assertEqual(handler(MagicMock(device=None, backend=None, verbose=0, timestamp=None)), 1)
        self.assertEqual(output.getvalue().count("Error connecting: no device"), 5)


if __name__ == "__main__":
    unittest.main()
