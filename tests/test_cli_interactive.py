"""Tests for default no-subcommand GUI dispatch and headless CLI fallback (P128)."""

import contextlib
import io
import unittest
from unittest import mock

from fiedle400 import cli, wizard_gui


class TestDefaultUiDispatch(unittest.TestCase):
    def test_no_subcommand_launches_gui(self):
        with mock.patch.object(wizard_gui, "run_wizard_gui", return_value=0) as mock_gui:
            with self.assertRaises(SystemExit) as caught:
                cli.main([])
        self.assertEqual(caught.exception.code, 0)
        mock_gui.assert_called_once()

    def test_gui_unavailable_prints_help_hint_and_exits_1(self):
        output = io.StringIO()
        with mock.patch.object(
            wizard_gui, "run_wizard_gui", side_effect=wizard_gui.GuiUnavailableError("no display")
        ), contextlib.redirect_stdout(output):
            exit_code = cli.run_default_ui(mock.MagicMock())
        self.assertEqual(exit_code, 1)
        rendered = output.getvalue()
        self.assertIn("GUI unavailable", rendered)
        self.assertIn("fiedle400 --help", rendered)
        self.assertNotIn("Traceback", rendered)

    def test_tui_and_gui_flags_are_removed(self):
        for flag in ("--tui", "--gui"):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                cli.main([flag])
            self.assertEqual(caught.exception.code, 2, flag)
        self.assertFalse(hasattr(cli, "run_interactive_wizard"))


if __name__ == "__main__":
    unittest.main()
