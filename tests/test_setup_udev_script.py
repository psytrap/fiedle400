"""packaging/linux/fiedle400_setup-udev.sh writes udev rules and offers [Y/n] dialout setup."""

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "packaging",
    "linux",
    "fiedle400_setup-udev.sh",
)


def _write_executable(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


@unittest.skipUnless(shutil.which("sh") and sys.platform != "win32", "needs a POSIX sh")
class TestSetupUdevScript(unittest.TestCase):
    def setUp(self):
        self.temp_directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_directory, True)
        self.rules_directory = os.path.join(self.temp_directory, "rules.d")
        self.bin_directory = os.path.join(self.temp_directory, "bin")
        os.makedirs(self.rules_directory)
        os.makedirs(self.bin_directory)
        self.group_file = os.path.join(self.temp_directory, "group")
        with open(self.group_file, "w", encoding="utf-8") as handle:
            handle.write("dialout:x:20:\n")
        self.usermod_log = os.path.join(self.temp_directory, "usermod.log")

        _write_executable(
            os.path.join(self.bin_directory, "id"),
            """#!/bin/sh
if [ "${1:-}" = "-u" ]; then
    echo "${FAKE_UID:-0}"
elif [ "${1:-}" = "-nG" ]; then
    echo "${FAKE_GROUPS:-alice}"
else
    exit 1
fi
""",
        )
        _write_executable(
            os.path.join(self.bin_directory, "udevadm"),
            "#!/bin/sh\nexit 0\n",
        )
        _write_executable(
            os.path.join(self.bin_directory, "usermod"),
            f"#!/bin/sh\necho \"$*\" >> \"{self.usermod_log}\"\n",
        )

    def run_script(
        self,
        answers: str,
        fake_uid: str = "0",
        fake_groups: str = "alice",
        sudo_user: str = "alice",
    ):
        environment = {
            "PATH": f"{self.bin_directory}:{os.environ.get('PATH', '')}",
            "FIEDLE400_UDEV_RULES_DIR": self.rules_directory,
            "FIEDLE400_GROUP_FILE": self.group_file,
            "FAKE_UID": fake_uid,
            "FAKE_GROUPS": fake_groups,
            "SUDO_USER": sudo_user,
        }
        return subprocess.run(
            ["sh", SCRIPT],
            input=answers,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def _written_rules(self):
        return sorted(os.listdir(self.rules_directory))

    def _read_rule(self, filename: str) -> str:
        with open(os.path.join(self.rules_directory, filename), "r", encoding="utf-8") as handle:
            return handle.read().strip()

    def _usermod_calls(self):
        if not os.path.exists(self.usermod_log):
            return []
        with open(self.usermod_log, "r", encoding="utf-8") as handle:
            return [line.strip() for line in handle if line.strip()]

    def test_refuses_non_root(self):
        script_result = self.run_script("", fake_uid="1000")
        self.assertNotEqual(script_result.returncode, 0)
        self.assertEqual(self._written_rules(), [])
        self.assertEqual(self._usermod_calls(), [])

    def test_default_enter_writes_rules_and_adds_dialout(self):
        script_result = self.run_script("\n")
        self.assertEqual(script_result.returncode, 0, script_result.stderr)
        self.assertEqual(
            self._written_rules(),
            ["99-pulsox-serial.rules", "99-pulsox-usb.rules", "99-pulsox.rules"],
        )
        self.assertIn("PO-250", script_result.stdout)
        self.assertIn("PO-300", script_result.stdout)
        self.assertIn("PO-400", script_result.stdout)
        self.assertIn("[Y/n]", script_result.stdout)
        self.assertEqual(self._usermod_calls(), ["-aG dialout alice"])

    def test_no_answer_writes_rules_and_skips_usermod(self):
        script_result = self.run_script("n\n")
        self.assertEqual(script_result.returncode, 0, script_result.stderr)
        self.assertEqual(
            self._written_rules(),
            ["99-pulsox-serial.rules", "99-pulsox-usb.rules", "99-pulsox.rules"],
        )
        self.assertEqual(self._usermod_calls(), [])

    def test_already_in_dialout_skips_usermod(self):
        script_result = self.run_script("", fake_groups="alice dialout plugdev")
        self.assertEqual(script_result.returncode, 0, script_result.stderr)
        self.assertIn("Already in 'dialout' group", script_result.stdout)
        self.assertEqual(self._usermod_calls(), [])

    def test_closed_stdin_writes_rules_and_skips_usermod(self):
        script_result = self.run_script("")
        self.assertEqual(script_result.returncode, 0, script_result.stderr)
        self.assertEqual(
            self._written_rules(),
            ["99-pulsox-serial.rules", "99-pulsox-usb.rules", "99-pulsox.rules"],
        )
        self.assertEqual(self._usermod_calls(), [])

    def test_written_rule_contents_include_vid_pid_and_uaccess(self):
        script_result = self.run_script("n\n")
        self.assertEqual(script_result.returncode, 0, script_result.stderr)

        hidraw_rule = self._read_rule("99-pulsox.rules")
        self.assertIn('SUBSYSTEM=="hidraw"', hidraw_rule)
        self.assertIn('ATTRS{idVendor}=="28e9"', hidraw_rule)
        self.assertIn('ATTRS{idProduct}=="028a"', hidraw_rule)
        self.assertIn('TAG+="uaccess"', hidraw_rule)

        usb_rule = self._read_rule("99-pulsox-usb.rules")
        self.assertIn('SUBSYSTEM=="usb"', usb_rule)
        self.assertIn('ATTR{idVendor}=="28e9"', usb_rule)
        self.assertIn('ATTR{idProduct}=="028a"', usb_rule)
        self.assertIn('TAG+="uaccess"', usb_rule)

        serial_rule = self._read_rule("99-pulsox-serial.rules")
        self.assertIn('SUBSYSTEM=="tty"', serial_rule)
        self.assertIn('ATTRS{idVendor}=="28e9"', serial_rule)
        self.assertIn('ATTRS{idProduct}=="028a"', serial_rule)
        self.assertIn('GROUP="dialout"', serial_rule)

    def test_existing_differing_rule_skips_on_default_or_no(self):
        existing_content = 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="28e9", MODE="0600"'
        rule_path = os.path.join(self.rules_directory, "99-pulsox.rules")
        with open(rule_path, "w", encoding="utf-8") as handle:
            handle.write(existing_content + "\n")

        # Empty line declines overwrite ([y/N]), second line declines dialout.
        script_result = self.run_script("\nn\n")
        self.assertEqual(script_result.returncode, 0, script_result.stderr)
        self.assertIn("Existing rule differs", script_result.stdout)
        self.assertIn("Overwrite? [y/N]:", script_result.stdout)
        self.assertIn("Skipped:", script_result.stdout)
        self.assertEqual(self._read_rule("99-pulsox.rules"), existing_content)

    def test_existing_differing_rule_overwrites_on_yes(self):
        existing_content = 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="28e9", MODE="0600"'
        rule_path = os.path.join(self.rules_directory, "99-pulsox.rules")
        with open(rule_path, "w", encoding="utf-8") as handle:
            handle.write(existing_content + "\n")

        # "y" confirms overwrite, "n" declines dialout.
        script_result = self.run_script("y\nn\n")
        self.assertEqual(script_result.returncode, 0, script_result.stderr)
        self.assertIn("Existing rule differs", script_result.stdout)
        self.assertIn('TAG+="uaccess"', self._read_rule("99-pulsox.rules"))
        self.assertIn('ATTRS{idProduct}=="028a"', self._read_rule("99-pulsox.rules"))

    def test_identical_existing_rule_is_idempotent(self):
        first_run = self.run_script("n\n")
        self.assertEqual(first_run.returncode, 0, first_run.stderr)

        second_run = self.run_script("n\n")
        self.assertEqual(second_run.returncode, 0, second_run.stderr)
        self.assertIn("Already up to date:", second_run.stdout)
        self.assertNotIn("Overwrite?", second_run.stdout)


if __name__ == "__main__":
    unittest.main()
