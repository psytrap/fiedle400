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


if __name__ == "__main__":
    unittest.main()
