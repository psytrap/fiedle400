"""Real tkinter GUI tests for fiedle400/wizard_gui.py (P040).

Needs tkinter and a display (XWayland locally, xvfb-run -a on Ubuntu CI); skips cleanly otherwise.
"""

import gc
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hwsim import scrub_environment  # noqa: E402
from test_wizard import FakeDevice, FakeEngine, _make_sessions  # noqa: E402

from fiedle400 import config, export, wizard, wizard_gui  # noqa: E402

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


def _button(widget, label):
    return next(button for button in _widgets(widget, ttk.Button) if button.cget("text") == label)


class TestWizardGui(unittest.TestCase):
    def setUp(self):
        self.root = _make_root()
        self._app = None
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        environment = {
            "APPDATA": self.temp_dir.name,
            "XDG_CONFIG_HOME": self.temp_dir.name,
        }
        patcher = mock.patch.dict(os.environ, environment)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in [name for name in os.environ if name.startswith(("FIEDLE400_", "PO400_"))]:
            del os.environ[key]
        scrub_environment()

    def tearDown(self):
        if self._app is not None:
            self._app._destroyed = True
            self._app._cancel_after(self._app._poll_timer_id)
            self._app._cancel_after(self._app._scan_poll_id)
            self._app._cancel_after(self._app._download_poll_id)
            self._app._poll_timer_id = None
            self._app._scan_poll_id = None
            self._app._download_poll_id = None
            if self._app._cancel_event is not None:
                self._app._cancel_event.set()
            for thread in (self._app._scan_thread, self._app._download_thread):
                if thread is not None and thread.is_alive():
                    thread.join(timeout=2.0)
            self._app.open_browser_var = None
            self._app.event_defaults_vars = {}
        if self.root is not None:
            try:
                self.root.update_idletasks()
            except tk.TclError:
                pass
            try:
                self.root.destroy()
            except tk.TclError:
                pass
        self._app = None
        self.root = None
        gc.collect()

    def _wait_until(self, predicate, timeout_seconds=3.0):
        deadline = time.time() + timeout_seconds
        while time.time() < deadline:
            self.root.update()
            if predicate():
                return True
            time.sleep(0.02)
        return predicate()

    def test_connected_window_and_checkbox_toggle(self):
        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=lambda device, background_reader=True: FakeEngine(device),
            snapshot_function=lambda _backend: (),
        )
        app = wizard_gui.WizardApp(self.root, controller, enable_polling=False)
        self._app = app
        self.assertTrue(app.state.connected)
        self.assertIsNone(app.scan_button)
        self.assertEqual(str(app.download_button.cget("state")), "normal")
        app.toggle_session(1)
        app.toggle_session(2)
        self.assertEqual(str(app.download_button.cget("state")), "disabled")

    def test_disconnected_window_and_scan_reconnect(self):
        attempts = {"count": 0}

        def device_factory(**_kwargs):
            attempts["count"] += 1
            if attempts["count"] == 1:
                return FakeDevice(connect_error=RuntimeError("no device"))
            return FakeDevice()

        controller = wizard.WizardController(
            device_factory=device_factory,
            engine_factory=lambda device, background_reader=True: FakeEngine(device),
            snapshot_function=lambda _backend: (),
        )
        app = wizard_gui.WizardApp(self.root, controller, enable_polling=False)
        self._app = app
        self.assertFalse(app.state.connected)
        self.assertIsNotNone(app.scan_button)
        self.assertEqual(str(app.download_button.cget("state")), "disabled")
        self.assertEqual(str(app.convert_button.cget("state")), "normal")
        self.assertEqual(str(app.event_defaults_button.cget("state")), "normal")
        app.scan_button.invoke()
        self.assertTrue(self._wait_until(lambda: app.state.connected))

    def test_download_worker_thread_and_browser_checkbox(self):
        opened_paths = []
        save_path = os.path.join(self.temp_dir.name, "downloaded.html")
        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=lambda device, background_reader=True: FakeEngine(device),
            snapshot_function=lambda _backend: (),
            browser_opener=lambda path: opened_paths.append(path) or True,
        )
        app = wizard_gui.WizardApp(
            self.root,
            controller,
            enable_polling=False,
            ask_save_as=lambda **_kwargs: save_path,
        )
        self._app = app
        app.download_button.invoke()
        self.assertTrue(self._wait_until(lambda: app.completed_dialog is not None))
        self.assertTrue(os.path.exists(save_path))
        self.assertFalse(app.open_browser_var.get())
        app.open_browser_var.set(True)
        _button(app.completed_dialog, "OK").invoke()
        self.assertEqual(opened_paths, [os.path.abspath(save_path)])

    def test_set_id_and_delete_recordings(self):
        sessions = _make_sessions()
        captured_delete = {}
        hardware_id = {"value": "user"}
        prompts = []

        def fake_yes_no(title, message, **kwargs):
            captured_delete.update(kwargs)
            return True

        def fake_ask_string(title, prompt, **kwargs):
            prompts.append((title, prompt))
            return "Alice"

        class MutableIdEngine(FakeEngine):
            def read_device_info(self, debug=0):
                self.device_id = hardware_id["value"]
                return super().read_device_info(debug=debug)

            def set_device_id(self, device_id, debug=0):
                confirmed = super().set_device_id(device_id, debug=debug)
                hardware_id["value"] = confirmed
                return confirmed

        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=lambda device, background_reader=True: MutableIdEngine(device, sessions=sessions),
            snapshot_function=lambda _backend: (),
        )
        app = wizard_gui.WizardApp(
            self.root,
            controller,
            enable_polling=False,
            ask_string=fake_ask_string,
            ask_yes_no=fake_yes_no,
        )
        self._app = app
        app.set_id_button.invoke()
        self.assertEqual(prompts[0][0], "Set ID")
        self.assertIn("1–7 chars", prompts[0][1])
        self.assertEqual(config.get_device_id(), "Alice")
        self.assertEqual(app.state.device_id, "Alice")

        app.delete_button.invoke()
        self.assertEqual(captured_delete["default"], "no")
        self.assertEqual(captured_delete["icon"], "warning")
        self.assertEqual(app.state.sessions, [])
        self.assertEqual(str(app.download_button.cget("state")), "disabled")

    def test_set_id_invalid_shows_error_and_po250_disables_button(self):
        shown_errors = []
        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=lambda device, background_reader=True: FakeEngine(device),
            snapshot_function=lambda _backend: (),
        )
        app = wizard_gui.WizardApp(
            self.root,
            controller,
            enable_polling=False,
            ask_string=lambda *_args, **_kwargs: "INVALID!",
            show_error=lambda title, message, **_kwargs: shown_errors.append((title, message)),
        )
        self._app = app
        self.assertEqual(str(app.set_id_button.cget("state")), "normal")
        app.set_id_button.invoke()
        self.assertEqual(len(shown_errors), 1)
        self.assertEqual(shown_errors[0][0], "Set ID")
        self.assertIn("1–7 ASCII characters", shown_errors[0][1])

        po250_controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(
                backend_name="serial",
                descriptor={"vid_hex": "10C4", "pid_hex": "EA60"},
                protocol_name="cms50f37",
            ),
            engine_factory=lambda device, background_reader=True: FakeEngine(
                device, protocol_name="cms50f37", model="50D(A)+"
            ),
            snapshot_function=lambda _backend: (),
        )
        app.apply_device_state(po250_controller.scan())
        self.assertEqual(str(app.set_id_button.cget("state")), "disabled")

    def test_convert_spo2_creates_html_when_disconnected(self):
        spo2_path = os.path.join(self.temp_dir.name, "input.spo2")
        html_path = os.path.join(self.temp_dir.name, "output.html")
        export.export_records(
            [{"timestamp": datetime(2026, 10, 18, 22, 0, 0).isoformat(), "spo2": 98, "heart_rate": 64, "flags": "ok"}],
            output_filename=spo2_path,
            format="spo2",
        )
        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(connect_error=RuntimeError("offline")),
            snapshot_function=lambda _backend: (),
        )
        app = wizard_gui.WizardApp(
            self.root,
            controller,
            enable_polling=False,
            ask_open_spo2=lambda **_kwargs: spo2_path,
            ask_save_html=lambda **_kwargs: html_path,
        )
        self._app = app
        app.convert_button.invoke()
        self.assertTrue(os.path.exists(html_path))
        self.assertIsNotNone(app.completed_dialog)
        self.assertFalse(app.open_browser_var.get())
        _button(app.completed_dialog, "OK").invoke()

    def test_set_time_refreshes_displayed_clock(self):
        clock_state = {"text": "not reported by the device"}

        class ClockEngine(FakeEngine):
            def read_device_info(self, debug=0):
                result = super().read_device_info(debug=debug)
                result["rtc_time_text"] = clock_state["text"]
                return result

            def set_rtc_time(self, target_date_time, debug=0):
                clock_state["text"] = "2026-12-24 14:30:00"
                return super().set_rtc_time(target_date_time, debug=debug)

        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=lambda device, background_reader=True: ClockEngine(device),
            snapshot_function=lambda _backend: (),
        )
        app = wizard_gui.WizardApp(
            self.root,
            controller,
            enable_polling=False,
            ask_ok_cancel=lambda *_args, **_kwargs: True,
        )
        self._app = app
        app.toggle_session(2)
        app.set_time_button.invoke()
        self.assertEqual(app.state.clock_text, "2026-12-24 14:30:00")
        self.assertEqual(app.checked_sessions, {1})
        label_texts = [label.cget("text") for label in _widgets(app.body, ttk.Label)]
        self.assertIn("2026-12-24 14:30:00", label_texts)

    def test_set_time_error_shows_dialog_and_leaves_clock_unchanged(self):
        shown_errors = []
        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=lambda device, background_reader=True: FakeEngine(device, set_time_ok=False),
            snapshot_function=lambda _backend: (),
        )
        app = wizard_gui.WizardApp(
            self.root,
            controller,
            enable_polling=False,
            ask_ok_cancel=lambda *_args, **_kwargs: True,
            show_error=lambda title, message, **_kwargs: shown_errors.append((title, message)),
        )
        self._app = app
        app.set_time_button.invoke()
        self.assertEqual(len(shown_errors), 1)
        self.assertEqual(shown_errors[0][0], "Set device time")
        self.assertIn("0xF3", shown_errors[0][1])

    def test_async_scan_result_arriving_during_modal_applies_on_close(self):
        attempts = {"count": 0}

        def device_factory(**_kwargs):
            attempts["count"] += 1
            if attempts["count"] == 1:
                return FakeDevice(connect_error=RuntimeError("offline"))
            return FakeDevice()

        controller = wizard.WizardController(
            device_factory=device_factory,
            engine_factory=lambda device, background_reader=True: FakeEngine(device),
            snapshot_function=lambda _backend: (),
        )
        opened_urls = []
        app = wizard_gui.WizardApp(
            self.root,
            controller,
            enable_polling=False,
            open_url=opened_urls.append,
        )
        self._app = app
        self.assertFalse(app.state.connected)
        app.open_about_dialog()
        self.assertIsNotNone(app.about_dialog)
        self.assertIsNotNone(app.about_link_button)

        app.refresh_device(blocking=False)
        self.assertTrue(self._wait_until(lambda: not app._scanning))
        self.assertFalse(app.state.connected)

        app.about_link_button.invoke()
        self.assertEqual(opened_urls, [wizard_gui.PROJECT_WEB_URL])

        app._close_about_dialog()
        self.assertIsNone(app.about_dialog)
        self.assertTrue(app.state.connected)

    def test_event_defaults_dialog_validates_resets_saves_and_defers_hotplug_scan(self):
        attempts = {"count": 0}

        def device_factory(**_kwargs):
            attempts["count"] += 1
            if attempts["count"] == 1:
                return FakeDevice(connect_error=RuntimeError("offline"))
            return FakeDevice()

        shown_errors = []
        controller = wizard.WizardController(
            device_factory=device_factory,
            engine_factory=lambda device, background_reader=True: FakeEngine(device),
            snapshot_function=lambda _backend: (),
        )
        app = wizard_gui.WizardApp(
            self.root,
            controller,
            enable_polling=False,
            show_error=lambda title, message, **_kwargs: shown_errors.append((title, message)),
        )
        self._app = app
        self.assertFalse(app.state.connected)
        self.assertEqual(str(app.event_defaults_button.cget("state")), "normal")

        app.event_defaults_button.invoke()
        self.assertIsNotNone(app.event_defaults_dialog)
        self.assertEqual(app.event_defaults_vars["desat_drop"].get(), "4")
        self.assertEqual(app.event_defaults_vars["pulse_min_time"].get(), "8")

        # Non-integer and out-of-range inputs are rejected without closing the modal.
        app.event_defaults_vars["desat_drop"].set("abc")
        app._save_event_defaults()
        self.assertIsNotNone(app.event_defaults_dialog)
        self.assertEqual(len(shown_errors), 1)

        app.event_defaults_vars["desat_drop"].set("25")
        app._save_event_defaults()
        self.assertIsNotNone(app.event_defaults_dialog)
        self.assertEqual(len(shown_errors), 2)

        # Hotplug scan completing while modal is open is deferred until close.
        app.refresh_device(blocking=False)
        self.assertTrue(self._wait_until(lambda: not app._scanning))
        self.assertFalse(app.state.connected)

        # Saving valid values persists them, closes the modal, and applies the pending scan.
        app.event_defaults_vars["desat_drop"].set("3")
        app.event_defaults_vars["desat_min_time"].set("12")
        app.event_defaults_vars["desat_criteria"].set("90")
        app.event_defaults_vars["pulse_drop"].set("8")
        app.event_defaults_vars["pulse_min_time"].set("15")
        app._save_event_defaults()
        self.assertIsNone(app.event_defaults_dialog)
        self.assertTrue(app.state.connected)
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

        # Re-opening shows saved values; Reset defaults restores factory values in the fields.
        app.open_event_defaults_dialog()
        self.assertEqual(app.event_defaults_vars["desat_drop"].get(), "3")
        app._reset_event_defaults_fields()
        self.assertEqual(app.event_defaults_vars["desat_drop"].get(), "4")
        self.assertEqual(app.event_defaults_vars["desat_min_time"].get(), "10")
        self.assertEqual(app.event_defaults_vars["desat_criteria"].get(), "88")
        self.assertEqual(app.event_defaults_vars["pulse_drop"].get(), "6")
        self.assertEqual(app.event_defaults_vars["pulse_min_time"].get(), "8")
        app._save_event_defaults()
        self.assertEqual(config.get_event_parameters(), config.DEFAULT_EVENT_PARAMETERS)


class TestLinuxFileDialogConfig(unittest.TestCase):
    def test_configure_linux_file_dialog_registers_bindings_on_linux(self):
        callbacks = {}
        calls = []

        class FakeTk:
            def call(self, *args):
                calls.append(args)
                if args[:2] == ("winfo", "toplevel"):
                    return args[2]
                if args[:2] == ("winfo", "screenwidth"):
                    return "1920"
                if args[:2] == ("winfo", "screenheight"):
                    return "1080"
                if args[:2] == ("winfo", "reqwidth"):
                    return "400"
                if args[:2] == ("winfo", "reqheight"):
                    return "300"
                return ""

        class FakeRoot:
            def __init__(self):
                self.tk = FakeTk()

            def register(self, func):
                name = f"cb_{len(callbacks)}"
                callbacks[name] = func
                return name

        class FakeTkinter:
            class TclError(Exception):
                pass

        root = FakeRoot()
        with mock.patch.object(wizard_gui.sys, "platform", "linux"):
            wizard_gui._configure_linux_file_dialog(root, FakeTkinter)

        self.assertEqual(
            calls,
            [
                ("bind", "TkFDialog", "<Map>", "+cb_0 %W"),
                ("bind", "TkFDialog", "<Destroy>", "+cb_1 %W"),
            ],
        )

        callbacks["cb_0"](".__tk_filedialog")
        self.assertIn(("wm", "geometry", ".__tk_filedialog", "860x560"), calls)

        geom_count = sum(1 for c in calls if c[:2] == ("wm", "geometry"))
        callbacks["cb_0"](".__tk_filedialog")
        self.assertEqual(sum(1 for c in calls if c[:2] == ("wm", "geometry")), geom_count)

        callbacks["cb_1"](".__tk_filedialog")
        callbacks["cb_0"](".__tk_filedialog")
        self.assertEqual(sum(1 for c in calls if c[:2] == ("wm", "geometry")), geom_count + 1)

    def test_configure_linux_file_dialog_noop_on_non_linux(self):
        root = mock.Mock()

        class FakeTkinter:
            class TclError(Exception):
                pass

        for platform in ("win32", "darwin"):
            with mock.patch.object(wizard_gui.sys, "platform", platform):
                wizard_gui._configure_linux_file_dialog(root, FakeTkinter)

        root.register.assert_not_called()
        root.tk.call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
