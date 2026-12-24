"""packaging/linux/install.sh install and --uninstall behavior."""

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "packaging", "linux", "install.sh")


@unittest.skipUnless(shutil.which("sh") and sys.platform != "win32", "needs a POSIX sh")
class TestInstall(unittest.TestCase):
    def setUp(self):
        self.temp_directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_directory, True)
        self.home = os.path.join(self.temp_directory, "home")
        os.makedirs(self.home)

    def _write_file(self, path: str, content: str) -> str:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return path

    def _run_install(self, script_path: str = SCRIPT, home: str = None, extra_env: dict = None):
        environment = {
            "HOME": home or self.home,
            "PATH": os.environ.get("PATH", ""),
        }
        if extra_env:
            environment.update(extra_env)
        return subprocess.run(
            ["sh", script_path],
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_fiedle400_bin_installs_cleanly_without_sibling_binary(self):
        override_binary = self._write_file(os.path.join(self.temp_directory, "custom-fiedle400"), "override-binary")
        result = self._run_install(extra_env={"FIEDLE400_BIN": override_binary})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")

        installed_binary = os.path.join(self.home, ".local", "bin", "fiedle400")
        with open(installed_binary, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "override-binary")
        self.assertTrue(os.stat(installed_binary).st_mode & stat.S_IXUSR)

        desktop_file = os.path.join(self.home, ".local", "share", "applications", "fiedle400.desktop")
        with open(desktop_file, "r", encoding="utf-8") as handle:
            desktop_content = handle.read()
        self.assertIn(f'Exec="{installed_binary}"', desktop_content)
        self.assertIn("Terminal=false", desktop_content)
        self.assertTrue(os.path.isdir(os.path.join(self.home, "Documents", "fiedle400")))

    def test_fiedle400_bin_overrides_sibling_binary(self):
        bundle_directory = os.path.join(self.temp_directory, "bundle")
        os.makedirs(bundle_directory)
        copied_script = os.path.join(bundle_directory, "install.sh")
        shutil.copy2(SCRIPT, copied_script)
        self._write_file(os.path.join(bundle_directory, "fiedle400"), "sibling-binary")
        override_binary = self._write_file(os.path.join(self.temp_directory, "override-fiedle400"), "override-binary")

        result = self._run_install(script_path=copied_script, extra_env={"FIEDLE400_BIN": override_binary})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")

        installed_binary = os.path.join(self.home, ".local", "bin", "fiedle400")
        with open(installed_binary, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "override-binary")

    def test_desktop_exec_quoted_when_home_contains_spaces(self):
        spaced_home = os.path.join(self.temp_directory, "user home")
        os.makedirs(spaced_home)
        override_binary = self._write_file(os.path.join(self.temp_directory, "fiedle400-bin"), "binary")

        result = self._run_install(home=spaced_home, extra_env={"FIEDLE400_BIN": override_binary})
        self.assertEqual(result.returncode, 0, result.stderr)
        desktop_file = os.path.join(spaced_home, ".local", "share", "applications", "fiedle400.desktop")
        with open(desktop_file, "r", encoding="utf-8") as handle:
            desktop_content = handle.read()
        expected_binary = os.path.join(spaced_home, ".local", "bin", "fiedle400")
        self.assertIn(f'Exec="{expected_binary}"', desktop_content)

    def test_missing_fiedle400_bin_fails_with_error(self):
        missing_binary = os.path.join(self.temp_directory, "does-not-exist")
        result = self._run_install(extra_env={"FIEDLE400_BIN": missing_binary})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FIEDLE400_BIN", result.stderr)

    def test_default_install_copies_sibling_binary_and_creates_desktop_entry(self):
        bundle_directory = os.path.join(self.temp_directory, "release-bundle")
        os.makedirs(bundle_directory)
        copied_script = os.path.join(bundle_directory, "install.sh")
        shutil.copy2(SCRIPT, copied_script)
        self._write_file(os.path.join(bundle_directory, "fiedle400"), "release-binary")
        udev_script = self._write_file(os.path.join(bundle_directory, "fiedle400_setup-udev.sh"), "#!/bin/sh\n")

        result = self._run_install(script_path=copied_script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")

        installed_binary = os.path.join(self.home, ".local", "bin", "fiedle400")
        with open(installed_binary, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "release-binary")
        self.assertTrue(os.stat(installed_binary).st_mode & stat.S_IXUSR)

        work_directory = os.path.join(self.home, "Documents", "fiedle400")
        self.assertTrue(os.path.isdir(work_directory))

        desktop_file = os.path.join(self.home, ".local", "share", "applications", "fiedle400.desktop")
        self.assertTrue(os.stat(desktop_file).st_mode & stat.S_IXUSR)
        with open(desktop_file, "r", encoding="utf-8") as handle:
            desktop_content = handle.read()
        self.assertIn(f'Exec="{installed_binary}"', desktop_content)
        self.assertIn(f"Path={work_directory}", desktop_content)
        self.assertIn("Terminal=false", desktop_content)

        self.assertIn("not on your PATH yet", result.stdout)
        self.assertIn(f"sudo {udev_script}", result.stdout)
        self.assertIn("fiedle400 selftest", result.stdout)

    def test_default_install_fails_without_sibling_or_override(self):
        empty_directory = os.path.join(self.temp_directory, "empty-bundle")
        os.makedirs(empty_directory)
        copied_script = os.path.join(empty_directory, "install.sh")
        shutil.copy2(SCRIPT, copied_script)

        result = self._run_install(script_path=copied_script)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Cannot find a 'fiedle400' binary", result.stderr)
        self.assertIn("FIEDLE400_BIN", result.stderr)


@unittest.skipUnless(shutil.which("sh") and sys.platform != "win32", "needs a POSIX sh")
class TestUninstall(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        self.bin = os.path.join(self.home, ".local", "bin", "fiedle400")
        self.desktop = os.path.join(self.home, ".local", "share", "applications", "fiedle400.desktop")
        self.settings = os.path.join(self.home, ".config", "fiedle400")
        self.legacy = os.path.join(self.home, ".config", "po400")
        self.recordings = os.path.join(self.home, "Documents", "fiedle400")
        for path in (self.bin, self.desktop, os.path.join(self.settings, "config.json"),
                     os.path.join(self.legacy, "config.json"), os.path.join(self.recordings, "a.spo2")):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w").close()

    def run_uninstall(self, answers):
        environment = {"HOME": self.home, "PATH": os.environ.get("PATH", "")}
        return subprocess.run(["sh", SCRIPT, "--uninstall"], input=answers, env=environment,
                              capture_output=True, text=True, timeout=30)

    def test_yes_removes_install_and_both_settings_but_never_recordings(self):
        result = self.run_uninstall("y\ny\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        for path in (self.bin, self.desktop, self.settings, self.legacy):
            self.assertFalse(os.path.exists(path), path)
        self.assertTrue(os.path.exists(os.path.join(self.recordings, "a.spo2")))
        self.assertIn("not touched", result.stdout)
        self.assertIn("sudo rm -f /etc/udev/rules.d/99-pulsox*.rules", result.stdout)

    def test_default_answer_keeps_settings(self):
        result = self.run_uninstall("\n\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.exists(self.bin))
        self.assertTrue(os.path.exists(self.settings))
        self.assertTrue(os.path.exists(self.legacy))

    def test_no_input_at_all_keeps_settings(self):
        result = self.run_uninstall("")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.path.exists(self.settings))


if __name__ == "__main__":
    unittest.main()
