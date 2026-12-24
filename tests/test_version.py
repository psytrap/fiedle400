"""Release gate G3: version is in sync across manifests, and the bump script works."""

import importlib.util
import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import fiedle400
from fiedle400 import cli

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

_spec = importlib.util.spec_from_file_location("bump_version", os.path.join(ROOT, "scripts", "bump_version.py"))
bump_version = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bump_version)


class TestVersionSync(unittest.TestCase):
    def test_manifests_agree(self):
        versions = bump_version.read_versions(ROOT)
        self.assertEqual(len(set(versions.values())), 1, versions)
        self.assertEqual(versions["fiedle400/__init__.py"], fiedle400.__version__)

    def test_cli_version_flag(self):
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as caught:
            cli.main(["--version"])
        self.assertEqual(caught.exception.code, 0)
        self.assertEqual(output.getvalue().strip(), f"fiedle400 {fiedle400.__version__}")


class TestVersionInOutput(unittest.TestCase):
    """The tool version appears in the report headers, so pasted output identifies the build."""

    def test_tool_version_line(self):
        line = cli.tool_version_line()
        self.assertTrue(line.startswith(fiedle400.__version__ + " ("), line)

    def test_sessions_header_shows_version(self):
        output = io.StringIO()
        fake_engine = mock.MagicMock()
        fake_engine.list_sessions.return_value = []
        with mock.patch.object(cli, "_connect", return_value=(mock.MagicMock(), "/dev/hidraw_test")), \
                mock.patch.object(cli.serial_engine, "make_engine", return_value=fake_engine), \
                redirect_stdout(output):
            exit_code = cli.command_sessions(mock.Mock(device=None, backend=None, verbose=0))
        self.assertEqual(exit_code, 0)
        self.assertIn(f"fiedle400 v{fiedle400.__version__}", output.getvalue())

    def test_no_stale_hardcoded_version_in_cli(self):
        with open(os.path.join(ROOT, "fiedle400", "cli.py"), encoding="utf-8") as file:
            self.assertNotIn("v2.0.0", file.read())


class TestBumpVersion(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        os.makedirs(os.path.join(self.temporary_directory.name, "fiedle400"))
        shutil.copy(os.path.join(ROOT, "pyproject.toml"), self.temporary_directory.name)
        shutil.copy(os.path.join(ROOT, "fiedle400", "__init__.py"), os.path.join(self.temporary_directory.name, "fiedle400"))
        self.root = self.temporary_directory.name

    def tearDown(self):
        self.temporary_directory.cleanup()

    def _run(self, *argv):
        with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            return bump_version.main(list(argv), root=self.root)

    def test_next_version(self):
        self.assertEqual(bump_version.next_version("0.1.0", "patch"), "0.1.1")
        self.assertEqual(bump_version.next_version("0.1.1", "minor"), "0.2.0")
        self.assertEqual(bump_version.next_version("0.2.1", "major"), "1.0.0")

    def test_two_phase_cycle_updates_all_manifests(self):
        self.assertEqual(self._run("set", "0.1.0"), 0)
        self.assertEqual(self._run("patch"), 0)  # Phase 1: release candidate
        self.assertEqual(set(bump_version.read_versions(self.root).values()), {"0.1.1"})
        self.assertEqual(self._run("minor"), 0)  # Phase 2: post-shipment
        self.assertEqual(set(bump_version.read_versions(self.root).values()), {"0.2.0"})

    def test_refuses_bump_when_manifests_disagree(self):
        init = os.path.join(self.root, "fiedle400", "__init__.py")
        with open(init, encoding="utf-8") as file:
            text = file.read()
        with open(init, "w", encoding="utf-8") as file:
            file.write(text.replace(f'"{fiedle400.__version__}"', '"9.9.9"'))
        self.assertEqual(self._run("patch"), 1)
        self.assertEqual(bump_version.read_versions(self.root)["fiedle400/__init__.py"], "9.9.9")

    def test_set_rejects_non_semver(self):
        self.assertEqual(self._run("set", "v1.0"), 2)


if __name__ == "__main__":
    unittest.main()
