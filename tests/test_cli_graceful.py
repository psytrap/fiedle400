"""The CLI exits with a short message instead of a traceback when something goes wrong."""

import io
import ntpath
import os
import posixpath
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from types import SimpleNamespace
from unittest import mock
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hwsim import scrub_environment  # noqa: E402

from fiedle400 import browser, cli, config, device_helpers, protocol  # noqa: E402
from fiedle400.serial_engine import SerialDeviceEngine  # noqa: E402


class TestRunGuarded(unittest.TestCase):
    def test_unexpected_error_returns_1_with_message(self):
        def boom(args):
            raise OSError("device unplugged")

        error_output = io.StringIO()
        with redirect_stderr(error_output), mock.patch.dict(os.environ):
            scrub_environment()
            exit_code = cli.run_guarded(boom, SimpleNamespace())
        self.assertEqual(exit_code, 1)
        self.assertIn("OSError: device unplugged", error_output.getvalue())
        self.assertIn("FIEDLE400_DEBUG=1", error_output.getvalue())
        self.assertNotIn("Traceback", error_output.getvalue())

    def test_debug_env_reraises(self):
        def boom(args):
            raise ValueError("bad frame")

        with mock.patch.dict(os.environ, {"FIEDLE400_DEBUG": "1"}), self.assertRaises(ValueError):
            cli.run_guarded(boom, SimpleNamespace())

    def test_keyboard_interrupt_returns_130(self):
        def interrupted(args):
            raise KeyboardInterrupt

        with redirect_stderr(io.StringIO()):
            self.assertEqual(cli.run_guarded(interrupted, SimpleNamespace()), 130)

    def test_handler_return_code_passes_through(self):
        self.assertEqual(cli.run_guarded(lambda args: 0, SimpleNamespace()), 0)
        self.assertEqual(cli.run_guarded(lambda args: 3, SimpleNamespace()), 3)

    def test_main_routes_subcommand_through_guard(self):
        with mock.patch.object(cli, "command_sessions", side_effect=RuntimeError("no ack")), \
                redirect_stderr(io.StringIO()) as error_output, mock.patch.dict(os.environ), \
                self.assertRaises(SystemExit) as caught:
            scrub_environment()
            cli.main(["sessions"])
        self.assertEqual(caught.exception.code, 1)
        self.assertIn("RuntimeError: no ack", error_output.getvalue())


class TestWithoutMatplotlib(unittest.TestCase):
    """matplotlib is not a dependency any more (T-006): nothing may import it."""

    def test_package_import_and_view_help_work_without_matplotlib(self):
        import subprocess
        code = (
            "import sys; sys.modules['matplotlib'] = None\n"  # any import of it raises ImportError
            "import fiedle400\n"
            "from fiedle400 import cli\n"
            "try:\n"
            "    cli.main(['view', '--help'])\n"
            "except SystemExit as error:\n"
            "    sys.exit(error.code)\n"
        )
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        environment = dict(os.environ, PYTHONPATH=root)
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=environment, cwd=root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("recording", proc.stdout.lower())

    def test_plot_session_is_gone(self):
        import fiedle400
        self.assertFalse(hasattr(fiedle400, "plot_session"))
        self.assertNotIn("plot_session", fiedle400.__all__)


class TestDownloadDefaultFormat(unittest.TestCase):
    """T-012: `download` writes the HTML viewer page by default, never a .spo2 unless asked."""

    RECORDS = [
        {"timestamp": "2026-10-01T22:00:00", "spo2": 97, "heart_rate": 60, "flags": None},
        {"timestamp": "2026-10-01T22:00:01", "spo2": 96, "heart_rate": 61, "flags": None},
    ]

    def _download(self, extra):
        import tempfile
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        engine = mock.MagicMock()
        engine.download_all_sessions.return_value = list(self.RECORDS)
        engine.read_device_id.return_value = None
        output = io.StringIO()
        with mock.patch.dict(os.environ), mock.patch("fiedle400.cli.PulsoxHidDevice"), \
                mock.patch("fiedle400.engine.SerialDeviceEngine", return_value=engine), \
                mock.patch("fiedle400.browser.open_in_viewer") as opener, \
                mock.patch.object(config, "get_device_id", return_value="Alice"), \
                redirect_stdout(output), self.assertRaises(SystemExit) as caught:
            scrub_environment()
            cli.main(["download", "--workdir", temporary_directory.name, *extra])
        self.assertEqual(caught.exception.code, 0)
        opener.assert_not_called()  # a non-interactive download never opens a browser
        return temporary_directory.name, sorted(os.listdir(temporary_directory.name))

    def test_default_is_one_html_file_with_the_records_and_no_spo2(self):
        folder, files = self._download([])
        self.assertEqual(files, ["Alice_2026-10-01T220000_2026-10-01T220001.html"])
        with open(os.path.join(folder, files[0]), encoding="utf-8") as file:
            html = file.read()
        self.assertIn("2026-10-01T22:00:01", html)
        self.assertIn('"device_id": "Alice"', html)

    def test_format_flag_still_writes_spo2(self):
        _, files = self._download(["-f", "spo2"])
        self.assertEqual(files, ["Alice_2026-10-01T220000_2026-10-01T220001.spo2"])


class TestProbeOutAlert(unittest.TestCase):
    """RELEASE_PLAN.md T1's sentinel path has never been confirmed on real
    hardware; this alert exists so a real occurrence is impossible to miss."""

    def test_no_alert_when_no_probe_out_records(self):
        records = [{"flags": "ok", "spo2": 98, "heart_rate": 72}]
        self.assertIsNone(device_helpers.probe_out_alert(records))

    def test_alert_fires_on_sentinel_probe_out(self):
        records = [
            {"flags": "ok", "spo2": 98, "heart_rate": 72},
            {"flags": "probe-out", "spo2": None, "heart_rate": None},
        ]
        alert = device_helpers.probe_out_alert(records)
        self.assertIsNotNone(alert)
        self.assertIn("FINGER-OUT", alert)
        self.assertIn("T1", alert)
        self.assertIn("1 of 2", alert)

    def test_legacy_combined_flag_does_not_fire_the_alert(self):
        # The legacy flag-byte path ("probe-out,searching,low-perfusion") is a
        # different, already-verified code path (T1's table entry) -- this
        # alert is specifically about the sentinel-only "probe-out" string.
        records = [{"flags": "probe-out,searching,low-perfusion", "spo2": None, "heart_rate": None}]
        self.assertIsNone(device_helpers.probe_out_alert(records))


class TestViewerTmpDir(unittest.TestCase):
    """viewer_temporary_directory reuses the folder the .spo2 file was saved into,
    sidestepping a sandboxed browser's isolated /tmp and the hidden
    dot-directories a snap's home interface excludes -- both confirmed
    live against a real snap Firefox install to actually deny access."""

    def test_resolves_to_the_saved_files_own_directory(self):
        rel = os.path.join("home", "testuser", "Documents", "fiedle400")
        saved = os.path.join(rel, "rec.spo2")
        result = browser.viewer_temporary_directory(saved)
        self.assertEqual(result, os.path.abspath(rel))

    def test_bare_filename_resolves_to_the_current_directory_not_empty(self):
        result = browser.viewer_temporary_directory("rec.spo2")
        self.assertEqual(result, os.getcwd())

    def test_same_logic_on_posix_and_windows_path_styles(self):
        for path_module in (posixpath, ntpath):
            fake_os = SimpleNamespace(path=path_module, getcwd=os.getcwd)
            with mock.patch.object(browser, "os", fake_os):
                saved = path_module.join("x", "y", "rec.spo2")
                expected = path_module.abspath(path_module.join("x", "y"))
                self.assertEqual(browser.viewer_temporary_directory(saved), expected)


class TestOpenInViewer(unittest.TestCase):
    """open_in_viewer uses the OS's own opener and never raises."""

    def _no_browser_resolved(self):
        return mock.patch("fiedle400.browser.subprocess.run", side_effect=OSError("not found"))

    def test_linux_falls_back_to_xdg_open_when_browser_cannot_be_resolved(self):
        with mock.patch.object(sys, "platform", "linux"), \
                self._no_browser_resolved(), \
                mock.patch("fiedle400.browser.shutil.which", return_value="/usr/bin/xdg-open"), \
                mock.patch("fiedle400.browser.subprocess.Popen") as popen:
            self.assertTrue(browser.open_in_viewer("/tmp/a.png"))
        self.assertEqual(popen.call_args[0][0], ["xdg-open", "/tmp/a.png"])

    def test_linux_resolves_the_real_default_browser_not_xdg_open(self):
        run_result = mock.Mock(returncode=0, stdout="firefox_firefox.desktop\n")
        desktop_entry = "[Desktop Entry]\nExec=firefox %u\n"
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch("fiedle400.browser.subprocess.run", return_value=run_result), \
                mock.patch("os.path.isfile", side_effect=lambda path: path.endswith("firefox_firefox.desktop")), \
                mock.patch("builtins.open", mock.mock_open(read_data=desktop_entry)), \
                mock.patch("fiedle400.browser.subprocess.Popen") as popen:
            self.assertTrue(browser.open_in_viewer("/tmp/viewer.html"))
        self.assertEqual(popen.call_args[0][0], ["firefox", "/tmp/viewer.html"])

    def test_linux_browser_resolution_strips_desktop_field_codes(self):
        run_result = mock.Mock(returncode=0, stdout="example_example.desktop\n")
        desktop_entry = "[Desktop Entry]\nExec=env SOMEVAR=1 example-browser --new-window %U\n"
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch("fiedle400.browser.subprocess.run", return_value=run_result), \
                mock.patch("os.path.isfile", return_value=True), \
                mock.patch("builtins.open", mock.mock_open(read_data=desktop_entry)), \
                mock.patch("fiedle400.browser.subprocess.Popen") as popen:
            self.assertTrue(browser.open_in_viewer("/tmp/viewer.html"))
        self.assertEqual(
            popen.call_args[0][0],
            ["env", "SOMEVAR=1", "example-browser", "--new-window", "/tmp/viewer.html"],
        )

    def test_macos_runs_open(self):
        with mock.patch.object(sys, "platform", "darwin"), \
                mock.patch("fiedle400.browser.shutil.which", return_value="/usr/bin/open"), \
                mock.patch("fiedle400.browser.subprocess.Popen") as popen:
            self.assertTrue(browser.open_in_viewer("/tmp/a.png"))
        self.assertEqual(popen.call_args[0][0], ["open", "/tmp/a.png"])

    def _fake_winreg(self, keys):
        class _Key:
            def __init__(self, values):
                self.values = values

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class _Winreg:
            HKEY_CURRENT_USER = "HKCU"
            HKEY_CLASSES_ROOT = "HKCR"

            def OpenKey(self, root, subkey):
                found = keys.get((root, subkey))
                if found is None:
                    raise OSError("not found")
                return _Key(found)

            def QueryValueEx(self, key, name):
                if name not in key.values:
                    raise OSError("value not found")
                return key.values[name], 1

        return _Winreg()

    def test_windows_uses_startfile_when_browser_cannot_be_resolved(self):
        fake = self._fake_winreg({})
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.dict(sys.modules, {"winreg": fake}), \
                mock.patch.object(os, "startfile", create=True) as startfile:
            self.assertTrue(browser.open_in_viewer("C:/a.png"))
        startfile.assert_called_once_with("C:/a.png")

    def test_windows_resolves_the_real_default_browser_not_file_association(self):
        fake = self._fake_winreg({
            ("HKCU", r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice"):
                {"ProgId": "ChromeHTML"},
            ("HKCR", "ChromeHTML\\shell\\open\\command"):
                {"": r'"C:\Program Files\Google\Chrome\Application\chrome.exe" -- "%1"'},
        })
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.dict(sys.modules, {"winreg": fake}), \
                mock.patch("fiedle400.browser.subprocess.Popen") as popen:
            self.assertTrue(browser.open_in_viewer("C:/viewer.html"))
        self.assertEqual(
            popen.call_args[0][0],
            [r"C:\Program Files\Google\Chrome\Application\chrome.exe", "--", "C:/viewer.html"],
        )

    def test_windows_falls_back_to_startfile_when_resolved_browser_fails_to_launch(self):
        fake = self._fake_winreg({
            ("HKCU", r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice"):
                {"ProgId": "ChromeHTML"},
            ("HKCR", "ChromeHTML\\shell\\open\\command"):
                {"": r'"C:\Chrome\chrome.exe" "%1"'},
        })
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.dict(sys.modules, {"winreg": fake}), \
                mock.patch("fiedle400.browser.subprocess.Popen", side_effect=OSError("denied")), \
                mock.patch.object(os, "startfile", create=True) as startfile:
            self.assertTrue(browser.open_in_viewer("C:/a.png"))
        startfile.assert_called_once_with("C:/a.png")

    def test_missing_opener_returns_false(self):
        with mock.patch.object(sys, "platform", "linux"), \
                self._no_browser_resolved(), \
                mock.patch("fiedle400.browser.shutil.which", return_value=None), \
                mock.patch("fiedle400.browser.subprocess.Popen") as popen:
            self.assertFalse(browser.open_in_viewer("/tmp/a.png"))
        popen.assert_not_called()

    def test_os_error_returns_false(self):
        with mock.patch.object(sys, "platform", "linux"), \
                self._no_browser_resolved(), \
                mock.patch("fiedle400.browser.shutil.which", return_value="/usr/bin/xdg-open"), \
                mock.patch("fiedle400.browser.subprocess.Popen", side_effect=OSError("denied")):
            self.assertFalse(browser.open_in_viewer("/tmp/a.png"))


class TestHelpShowsProjectPage(unittest.TestCase):
    def test_help_ends_with_the_project_url(self):
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as caught:
            cli.main(["--help"])
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("https://github.com/psytrap/fiedle400", output.getvalue())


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
        from fiedle400.protocol import ResponseHeader, calculate_checksum_7bit
        ack = _report(ResponseHeader.COMMAND_ACK, 0x70)
        rtc_ack = _report(ResponseHeader.SET_RTC_ACK, 0x00, calculate_checksum_7bit([ResponseHeader.SET_RTC_ACK, 0x00]))
        engine = SerialDeviceEngine(_ScriptedDevice([ack, None, rtc_ack]))
        self.assertTrue(engine.set_rtc_time(datetime(2026, 11, 5, 7, 0, 0)))

    def test_engine_does_not_take_another_report_as_confirmation(self):
        from fiedle400.protocol import ResponseHeader
        stream = _report(ResponseHeader.LIVE_STREAM, 0x00, 0x05, 0x62, 0x48)  # a live-stream report, not a clock-set reply
        engine = SerialDeviceEngine(_ScriptedDevice([None, stream, _report(ResponseHeader.COMMAND_ACK, 0x70)]))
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


class TestCliSetIdAndDownloadDeviceId(unittest.TestCase):
    def test_set_id_rejects_invalid_id_before_connecting(self):
        with patch("fiedle400.cli.PulsoxHidDevice") as device_cls, \
                patch("sys.stdout", new_callable=io.StringIO) as output, \
                self.assertRaises(SystemExit) as caught:
            cli.main(["set-id", "TOO_LONG_ID"])
        self.assertEqual(caught.exception.code, 1)
        device_cls.assert_not_called()
        self.assertIn("1–7 ASCII characters", output.getvalue())

    def test_set_id_writes_to_po400_and_updates_config(self):
        engine = MagicMock()
        engine.protocol = "po400"
        engine.set_device_id.return_value = "A+B-1"
        with tempfile.TemporaryDirectory() as temporary_directory, \
                mock.patch.dict(os.environ, {"APPDATA": temporary_directory, "XDG_CONFIG_HOME": temporary_directory}):
            with patch("fiedle400.cli.PulsoxHidDevice"), \
                    patch("fiedle400.serial_engine.make_engine", return_value=engine), \
                    patch("sys.stdout", new_callable=io.StringIO) as output, \
                    self.assertRaises(SystemExit) as caught:
                cli.main(["set-id", "A+B-1"])
            self.assertEqual(config.get_device_id(), "A+B-1")
        self.assertEqual(caught.exception.code, 0)
        engine.set_device_id.assert_called_once_with("A+B-1", debug=0)
        self.assertIn("A+B-1", output.getvalue())

    def test_set_id_rejects_protocol_b(self):
        engine = MagicMock()
        engine.protocol = "cms50f37"
        with patch("fiedle400.cli.PulsoxHidDevice"), \
                patch("fiedle400.serial_engine.make_engine", return_value=engine), \
                patch("sys.stdout", new_callable=io.StringIO) as output, \
                self.assertRaises(SystemExit) as caught:
            cli.main(["set-id", "Alice"])
        self.assertEqual(caught.exception.code, 1)
        engine.set_device_id.assert_not_called()
        self.assertIn("protocol B", output.getvalue())

    def test_download_prefers_hardware_device_id_over_config(self):
        engine = MagicMock()
        engine.protocol = "po400"
        engine.download_all_sessions.return_value = [
            {"timestamp": "2026-10-01T22:00:00", "spo2": 98, "heart_rate": 65, "flags": "ok"},
        ]
        engine.read_device_id.return_value = "HW_ID"
        with tempfile.TemporaryDirectory() as temporary_directory:
            with mock.patch.dict(os.environ), \
                    patch("fiedle400.cli.PulsoxHidDevice"), \
                    patch("fiedle400.engine.SerialDeviceEngine", return_value=engine), \
                    patch.object(config, "get_device_id", return_value="ConfigFallback"), \
                    redirect_stdout(io.StringIO()), \
                    self.assertRaises(SystemExit) as caught:
                scrub_environment()
                cli.main(["download", "--workdir", temporary_directory])
            files = sorted(os.listdir(temporary_directory))
            with open(os.path.join(temporary_directory, files[0]), encoding="utf-8") as handle:
                html_text = handle.read()
        self.assertEqual(caught.exception.code, 0)
        self.assertEqual(files, ["HW_ID_2026-10-01T220000_2026-10-01T220000.html"])
        self.assertIn('"device_id": "HW_ID"', html_text)


class TestCliConfigEventDefaults(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        patcher = mock.patch.dict(
            os.environ,
            {"APPDATA": self.temp_dir.name, "XDG_CONFIG_HOME": self.temp_dir.name},
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_config_sets_displays_and_resets_event_defaults(self):
        output_set = io.StringIO()
        with redirect_stdout(output_set), self.assertRaises(SystemExit) as caught_set:
            cli.main([
                "config",
                "--desat-drop", "3",
                "--desat-min-time", "12",
                "--desat-criteria", "90",
                "--pulse-drop", "8",
                "--pulse-min-time", "15",
            ])
        self.assertEqual(caught_set.exception.code, 0)
        self.assertEqual(
            config.get_event_parameters(),
            {
                "desat_drop": 3,
                "desat_min_time": 12,
                "desat_criteria": 90,
                "pulse_drop": 8,
                "pulse_min_time": 15,
            },
        )

        output_show = io.StringIO()
        with redirect_stdout(output_show), self.assertRaises(SystemExit) as caught_show:
            cli.main(["config"])
        self.assertEqual(caught_show.exception.code, 0)
        shown = output_show.getvalue()
        self.assertIn("Desaturation  : drop >= 3%, min 12-180 s, severe < 90%", shown)
        self.assertIn("Pulse-rate    : drop >= 8 bpm, min 15-180 s", shown)

        output_reset = io.StringIO()
        with redirect_stdout(output_reset), self.assertRaises(SystemExit) as caught_reset:
            cli.main(["config", "--reset-event-defaults"])
        self.assertEqual(caught_reset.exception.code, 0)
        self.assertEqual(config.get_event_parameters(), config.DEFAULT_EVENT_PARAMETERS)

    def test_config_rejects_out_of_range_event_default_with_exit_1(self):
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as caught:
            cli.main(["config", "--pulse-drop", "1"])
        self.assertEqual(caught.exception.code, 1)
        self.assertIn("between 2 and 20", output.getvalue())
        self.assertEqual(config.get_event_parameters(), config.DEFAULT_EVENT_PARAMETERS)

    def test_convert_and_view_use_configured_event_defaults(self):
        from fiedle400 import export

        config.set_event_parameters(desat_drop=3, desat_min_time=12, desat_criteria=90, pulse_drop=8, pulse_min_time=14)
        spo2_path = os.path.join(self.temp_dir.name, "sample.spo2")
        html_path = os.path.join(self.temp_dir.name, "sample.html")
        export.export_records(
            [
                {"timestamp": "2026-10-01T22:00:00", "spo2": 97, "heart_rate": 65, "flags": "ok"},
                {"timestamp": "2026-10-01T22:00:01", "spo2": 96, "heart_rate": 64, "flags": "ok"},
            ],
            output_filename=spo2_path,
            format="spo2",
        )

        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as caught_convert:
            cli.main(["convert", spo2_path, "-o", html_path])
        self.assertEqual(caught_convert.exception.code, 0)
        with open(html_path, encoding="utf-8") as handle:
            html_text = handle.read()
        self.assertIn('"drop": 3, "min_time": 12, "max_time": 180, "criteria": 90', html_text)
        self.assertIn('"drop": 8, "min_time": 14, "max_time": 180', html_text)

        with patch("fiedle400.browser.open_spo2_viewer") as open_viewer, \
                redirect_stdout(io.StringIO()), \
                self.assertRaises(SystemExit) as caught_view:
            cli.main(["view", spo2_path])
        self.assertEqual(caught_view.exception.code, 0)
        self.assertEqual(
            open_viewer.call_args.kwargs["event_parameters"],
            {
                "desat_drop": 3,
                "desat_min_time": 12,
                "desat_criteria": 90,
                "pulse_drop": 8,
                "pulse_min_time": 14,
            },
        )


if __name__ == "__main__":
    unittest.main()
