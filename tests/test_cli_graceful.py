"""The CLI exits with a short message instead of a traceback when something goes wrong."""

import io
import ntpath
import os
import posixpath
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hwsim import scrub_environment  # noqa: E402

from fiedle400 import browser, cli, config, device_helpers  # noqa: E402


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
        output = io.StringIO()
        with mock.patch.dict(os.environ), mock.patch("fiedle400.cli.PulsoxHidDevice"), \
                mock.patch("fiedle400.cli.serial_engine.SerialDeviceEngine", return_value=engine), \
                mock.patch("fiedle400.browser.open_in_viewer") as opener, \
                mock.patch.object(config, "get_username", return_value="Alice"), \
                redirect_stdout(output), self.assertRaises(SystemExit) as caught:
            scrub_environment()
            cli.main(["download", "--workdir", temporary_directory.name, *extra])
        self.assertEqual(caught.exception.code, 0)
        opener.assert_not_called()  # a non-interactive download never opens a browser
        return temporary_directory.name, sorted(os.listdir(temporary_directory.name))

    def test_default_is_one_html_file_with_the_records_and_no_spo2(self):
        folder, files = self._download([])
        self.assertEqual(files, ["fiedle400_2026-10-01T220000_2026-10-01T220001.html"])
        with open(os.path.join(folder, files[0]), encoding="utf-8") as file:
            html = file.read()
        self.assertIn("2026-10-01T22:00:01", html)
        self.assertIn('"username": "Alice"', html)

    def test_format_flag_still_writes_spo2(self):
        _, files = self._download(["-f", "spo2"])
        self.assertEqual(files, ["fiedle400_2026-10-01T220000_2026-10-01T220001.spo2"])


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


if __name__ == "__main__":
    unittest.main()
