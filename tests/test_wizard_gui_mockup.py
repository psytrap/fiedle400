"""scripts/wizard_gui_mockup.py (P127): every screen and dialog matches docs/WIZARD_UI.md.

Needs tkinter and a display; skipped otherwise.
"""

import gc
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

try:
    import tkinter as tk
    from tkinter import ttk
except ImportError:
    tk = None


def _make_root():
    if tk is None:
        raise unittest.SkipTest("tkinter is not installed")
    try:
        root = tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display for tkinter: {error}") from error
    root.withdraw()
    return root


def _widgets(widget, widget_class):
    for child in widget.winfo_children():
        if isinstance(child, widget_class):
            yield child
        yield from _widgets(child, widget_class)


def _buttons(widget):
    return list(_widgets(widget, ttk.Button))


def _button(widget, label):
    return next(button for button in _buttons(widget) if button.cget("text") == label)


class TestWizardGuiMockup(unittest.TestCase):
    def setUp(self):
        self.root = _make_root()
        import wizard_gui_mockup
        self.module = wizard_gui_mockup
        self.module.styles(self.root, None)

    def tearDown(self):
        if self.root is not None:
            try:
                self.root.update_idletasks()
            except tk.TclError:
                pass
            try:
                self.root.destroy()
            except tk.TclError:
                pass
        self.root = None
        gc.collect()

    def test_every_screen_builds(self):
        for screen in self.module.SCREENS:
            with self.subTest(screen=screen):
                mockup = self.module.Mockup(self.root, start=screen)
                self.root.update_idletasks()
                self.assertTrue(_buttons(mockup.body), screen)

    def test_device_screen_layout_and_default_selection(self):
        mockup = self.module.Mockup(self.root, start="device")
        tree = next(_widgets(mockup.body, ttk.Treeview))
        self.assertEqual(tuple(tree.cget("columns")), ("sel", "id", "start", "duration"))
        self.assertEqual(tree.heading("sel", "text"), "")
        self.assertEqual(len(tree.get_children()), len(self.module.SAMPLE_SESSIONS))
        for item_id in tree.get_children():
            self.assertEqual(tree.item(item_id, "values")[0], self.module.CHECKED)

        labels = [button.cget("text") for button in _buttons(mockup.body)]
        self.assertEqual(
            labels,
            [
                "Download selected",
                "Delete recordings",
                "Set device time",
                "Set ID",
                "Convert SpO2 file to HTML",
                "Quit",
                "About",
            ],
        )
        self.assertNotIn("Scan", labels)

    def test_checkbox_toggling_disables_download_when_none_selected(self):
        mockup = self.module.Mockup(self.root, start="device")
        self.assertEqual(str(mockup.download_button.cget("state")), "normal")
        mockup.toggle_session(1)
        self.assertEqual(str(mockup.download_button.cget("state")), "normal")
        mockup.toggle_session(2)
        self.assertEqual(str(mockup.download_button.cget("state")), "disabled")
        mockup.toggle_session(1)
        self.assertEqual(str(mockup.download_button.cget("state")), "normal")

    def test_po250_disables_delete_set_time_and_set_id(self):
        mockup = self.module.Mockup(self.root, start="device", model="po250")
        self.assertEqual(str(mockup.delete_button.cget("state")), "disabled")
        self.assertEqual(str(mockup.set_time_button.cget("state")), "disabled")
        self.assertEqual(str(mockup.set_id_button.cget("state")), "disabled")
        self.assertEqual(str(mockup.download_button.cget("state")), "normal")

    def test_disconnected_state_and_scan_button(self):
        mockup = self.module.Mockup(self.root, start="disconnected")
        self.assertEqual(str(mockup.download_button.cget("state")), "disabled")
        self.assertEqual(str(mockup.delete_button.cget("state")), "disabled")
        self.assertEqual(str(mockup.set_time_button.cget("state")), "disabled")
        self.assertEqual(str(mockup.set_id_button.cget("state")), "disabled")
        self.assertEqual(str(mockup.convert_button.cget("state")), "normal")
        scan_button = _button(mockup.body, "Scan")
        self.assertEqual(str(scan_button.cget("state")), "normal")
        scan_button.invoke()
        self.assertEqual(mockup.current_screen, "device")
        self.assertEqual(str(mockup.download_button.cget("state")), "normal")

    def test_downloading_has_single_progress_bar(self):
        mockup = self.module.Mockup(self.root, start="downloading")
        bars = list(_widgets(mockup.body, ttk.Progressbar))
        self.assertEqual(len(bars), 1)
        self.assertTrue(_button(mockup.body, "Cancel"))

    def test_download_completed_dialog_checkbox_behavior(self):
        mockup = self.module.Mockup(self.root, start="device")
        mockup.finish_download("/tmp/fiedle400_test.html")
        dialog = mockup.completed_dialog
        self.assertIsNotNone(dialog)
        checks = list(_widgets(dialog, ttk.Checkbutton))
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0].cget("text"), "Open HTML in browser")
        self.assertFalse(mockup.open_browser_var.get())
        _button(dialog, "OK").invoke()
        self.assertIsNone(mockup.completed_dialog)

        mockup.finish_download("/tmp/fiedle400_test.spo2")
        dialog = mockup.completed_dialog
        self.assertIsNotNone(dialog)
        self.assertEqual(list(_widgets(dialog, ttk.Checkbutton)), [])
        dialog.destroy()

    def test_delete_dialog_defaults_to_no_and_clears_on_confirm(self):
        captured = {}

        def fake_yes_no(title, message, **kwargs):
            captured["title"] = title
            captured["message"] = message
            captured.update(kwargs)
            return True

        mockup = self.module.Mockup(self.root, start="device", ask_yes_no=fake_yes_no)
        mockup.delete_button.invoke()
        self.assertEqual(captured["default"], "no")
        self.assertEqual(captured["icon"], "warning")
        self.assertIn("cannot delete individual recordings", captured["detail"])
        self.assertEqual(mockup.sessions, [])
        self.assertEqual(str(mockup.download_button.cget("state")), "disabled")

    def test_set_time_dialog_omits_timestamp_detail(self):
        captured = {}

        def fake_ok_cancel(title, message, **kwargs):
            captured["title"] = title
            captured["message"] = message
            captured.update(kwargs)
            return True

        mockup = self.module.Mockup(self.root, start="device", ask_ok_cancel=fake_ok_cancel)
        mockup.set_time_button.invoke()
        self.assertEqual(captured["message"], "Sync device clock to system time?")
        self.assertNotIn("detail", captured)
        self.assertNotEqual(mockup.clock_text, self.module.NOT_REPORTED)

    def test_set_id_dialog_updates_and_resets_empty(self):
        prompts = []
        answers = iter(["Alice", "   "])

        def fake_ask_string(title, prompt, **kwargs):
            prompts.append((title, prompt))
            return next(answers)

        mockup = self.module.Mockup(self.root, start="device", ask_string=fake_ask_string)
        mockup.set_id_button.invoke()
        self.assertEqual(mockup.device_id, "Alice")
        mockup.set_id_button.invoke()
        self.assertEqual(mockup.device_id, "user")
        self.assertEqual(
            prompts[0],
            ("Set ID", "ID (1–7 chars: A–Z, a–z, 0–9, space, _, -, +):"),
        )

    def test_convert_flow_works_when_disconnected(self):
        mockup = self.module.Mockup(
            self.root,
            start="disconnected",
            ask_open_spo2=lambda **_kwargs: "/tmp/sample.spo2",
            ask_save_html=lambda **_kwargs: "/tmp/sample.html",
        )
        mockup.convert_button.invoke()
        dialog = mockup.completed_dialog
        self.assertIsNotNone(dialog)
        self.assertEqual(dialog.title(), "Convert SpO2 file to HTML")
        checks = list(_widgets(dialog, ttk.Checkbutton))
        self.assertEqual(len(checks), 1)
        self.assertFalse(mockup.open_browser_var.get())
        _button(dialog, "OK").invoke()
        self.assertEqual(mockup.current_screen, "disconnected")


if __name__ == "__main__":
    unittest.main()
