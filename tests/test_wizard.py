"""Headless unit tests for fiedle400/wizard.py and default GUI dispatch (P040, P057, P093, P128)."""

import contextlib
import io
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hwsim import scrub_environment  # noqa: E402

from fiedle400 import cli, config, protocol, wizard  # noqa: E402
from fiedle400.engine.device import DownloadCancelledError  # noqa: E402


def _make_sessions():
    return [
        protocol.SessionInfo(
            session_id=1,
            user_id=1,
            record_count=100,
            stored_duration_seconds=100,
            timestamp=datetime(2026, 10, 18, 22, 41, 7),
        ),
        protocol.SessionInfo(
            session_id=2,
            user_id=1,
            record_count=50,
            stored_duration_seconds=50,
            timestamp=datetime(2026, 10, 18, 23, 5, 40),
        ),
    ]


class FakeDevice:
    def __init__(self, backend_name="hidraw", descriptor=None, protocol_name="po400", connect_error=None):
        self.backend_name = backend_name
        self._descriptor = descriptor or {"vid_hex": "28E9", "pid_hex": "028A"}
        self.protocol = protocol_name
        self._connect_error = connect_error
        self.connected = False
        self.closed = False

    def connect(self):
        if self._connect_error is not None:
            raise self._connect_error
        self.connected = True
        return "/dev/fake_oximeter" if self.backend_name != "serial" else "/dev/fake_ttyUSB0"

    def get_descriptor_info(self):
        return dict(self._descriptor)

    def close(self):
        self.connected = False
        self.closed = True


class FakeEngine:
    def __init__(
        self,
        device,
        sessions=None,
        protocol_name="po400",
        model="50F",
        erase_ok=True,
        set_time_ok=True,
        device_id="user",
        set_device_id_error=None,
    ):
        self.device = device
        self.protocol = protocol_name
        self.sessions = sessions if sessions is not None else _make_sessions()
        self.model = model
        self.erase_ok = erase_ok
        self.set_time_ok = set_time_ok
        self.device_id = device_id
        self.set_device_id_error = set_device_id_error
        self.download_warnings = []
        self.closed = False
        self.clear_calls = []
        self.set_time_calls = []
        self.set_device_id_calls = []
        self.cancel_on_session = None

    def unlock_handshake(self, debug=0):
        return 1

    def read_device_info(self, debug=0):
        info = protocol.DeviceInfo()
        info.hardware_id = self.model
        if self.protocol != "cms50f37":
            info.device_id = self.device_id
            info.user_profile = self.device_id
        return {
            "device_info": info,
            "rtc_time_text": "not reported by the device",
            "active_user_id": 1,
        }

    def list_sessions(self, debug=0):
        return list(self.sessions)

    def download_session(self, session_info, debug=0, on_progress=None, cancel_check=None):
        if cancel_check is not None and cancel_check():
            raise DownloadCancelledError("Download cancelled by user.")
        if self.cancel_on_session == session_info.session_id:
            if on_progress is not None:
                on_progress(10, session_info.record_count)
            raise DownloadCancelledError("Download cancelled by user.")
        if on_progress is not None:
            on_progress(session_info.record_count, session_info.record_count)
        return [
            {
                "session_id": session_info.session_id,
                "user_id": session_info.user_id,
                "block_id": 1,
                "sequence": i,
                "timestamp": ((session_info.timestamp or datetime(2026, 10, 18, 22, 0, 0)) + timedelta(seconds=i)).isoformat(),
                "spo2": 97,
                "heart_rate": 68,
                "flags": "ok",
            }
            for i in range(session_info.record_count)
        ]

    def clear_memory(self, session_id=0, debug=0):
        self.clear_calls.append(session_id)
        if self.erase_ok:
            self.sessions.clear()
        return self.erase_ok

    def set_rtc_time(self, target_date_time, debug=0):
        self.set_time_calls.append(target_date_time)
        return self.set_time_ok

    def set_device_id(self, device_id, debug=0):
        self.set_device_id_calls.append(device_id)
        if self.set_device_id_error is not None:
            raise self.set_device_id_error
        self.device_id = device_id.strip()
        return self.device_id

    def close(self):
        self.closed = True
        self.device.close()


class WizardControllerTestBase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        environment = {
            "APPDATA": self.temp_dir.name,
            "XDG_CONFIG_HOME": self.temp_dir.name,
        }
        scrub_patch = mock.patch.dict(os.environ, environment)
        scrub_patch.start()
        self.addCleanup(scrub_patch.stop)
        for key in [name for name in os.environ if name.startswith(("FIEDLE400_", "PO400_"))]:
            del os.environ[key]
        scrub_environment()


class TestWizardController(WizardControllerTestBase):
    def test_scan_po400_populates_state_and_closes_handle(self):
        created_devices = []
        created_engines = []

        def device_factory(**_kwargs):
            device = FakeDevice()
            created_devices.append(device)
            return device

        def engine_factory(device, background_reader=True):
            engine = FakeEngine(device)
            created_engines.append(engine)
            return engine

        controller = wizard.WizardController(
            device_factory=device_factory,
            engine_factory=engine_factory,
            snapshot_function=lambda _backend: (("hidraw", "/dev/hidraw3", "28E9", True),),
        )
        state = controller.scan()
        self.assertTrue(state.connected)
        self.assertEqual(state.status_text, "Connected")
        self.assertTrue(state.can_erase)
        self.assertTrue(state.can_set_time)
        self.assertTrue(state.can_set_device_id)
        self.assertEqual(state.device_id, "user")
        self.assertEqual(len(state.sessions), 2)
        self.assertTrue(created_engines[0].closed)
        self.assertFalse(created_devices[0].connected)

    def test_scan_po250_disables_erase_and_set_time(self):
        controller = wizard.WizardController(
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
        state = controller.scan()
        self.assertTrue(state.connected)
        self.assertFalse(state.can_erase)
        self.assertFalse(state.can_set_time)
        self.assertFalse(state.can_set_device_id)

    def test_scan_permission_error_names_setup_script_on_linux(self):
        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(connect_error=PermissionError("denied /dev/hidraw3")),
            snapshot_function=lambda _backend: (),
        )
        with mock.patch.object(wizard.sys, "platform", "linux"):
            state = controller.scan()
        self.assertFalse(state.connected)
        self.assertIn("fiedle400_setup-udev.sh", state.status_text)

    def test_scan_missing_device_reports_not_detected(self):
        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(connect_error=RuntimeError("none found")),
            snapshot_function=lambda _backend: (),
        )
        state = controller.scan()
        self.assertFalse(state.connected)
        self.assertEqual(state.status_text, "Not detected — plug in USB and turn device on")

    def test_scan_retries_when_hotplugged_po400_is_still_booting(self):
        sleep_calls: list[float] = []
        created_engines = []

        class BootingEngine(FakeEngine):
            def __init__(self, device):
                super().__init__(device, sessions=_make_sessions(), model="50F", device_id="Alice")
                self.probe_count = 0

            def unlock_handshake(self, debug=0):
                self.probe_count += 1
                return 1

            def read_device_info(self, debug=0):
                info = protocol.DeviceInfo()
                if self.probe_count == 1:
                    return {
                        "device_info": info,
                        "rtc_time_text": "N/A",
                        "active_user_id": 1,
                    }
                info.hardware_id = "50F"
                info.firmware_version = "V3.0"
                info.device_id = "Alice"
                return {
                    "device_info": info,
                    "rtc_time_text": "2026-12-25 00:05:00",
                    "active_user_id": 1,
                }

            def list_sessions(self, debug=0):
                return [] if self.probe_count == 1 else list(self.sessions)

        def engine_factory(device, background_reader=True):
            engine = BootingEngine(device)
            created_engines.append(engine)
            return engine

        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=engine_factory,
            snapshot_function=lambda _backend: (),
            sleep_function=sleep_calls.append,
        )
        state = controller.scan()
        self.assertTrue(state.connected)
        self.assertEqual(state.model, "Pulox PO-400")
        self.assertEqual(state.firmware, "V3.0")
        self.assertEqual(state.clock_text, "2026-12-25 00:05:00")
        self.assertEqual(state.device_id, "Alice")
        self.assertEqual(len(state.sessions), 2)
        self.assertEqual(sleep_calls, [wizard.SCAN_BOOT_RETRY_DELAY_SECONDS])
        self.assertEqual(created_engines[0].probe_count, 2)
        self.assertTrue(created_engines[0].closed)

    def test_scan_does_not_sleep_when_first_probe_reports_model(self):
        sleep_calls: list[float] = []
        probe_calls = {"info": 0}

        class CountingEngine(FakeEngine):
            def read_device_info(self, debug=0):
                probe_calls["info"] += 1
                return super().read_device_info(debug=debug)

        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=lambda device, background_reader=True: CountingEngine(device, model="50F"),
            snapshot_function=lambda _backend: (),
            sleep_function=sleep_calls.append,
        )
        state = controller.scan()
        self.assertTrue(state.connected)
        self.assertEqual(state.model, "Pulox PO-400")
        self.assertEqual(sleep_calls, [])
        self.assertEqual(probe_calls["info"], 1)

    def test_scan_stops_after_boot_retry_limit_when_model_stays_missing(self):
        sleep_calls: list[float] = []
        probe_calls = {"handshake": 0, "info": 0, "sessions": 0}

        class SilentMetadataEngine(FakeEngine):
            def unlock_handshake(self, debug=0):
                probe_calls["handshake"] += 1
                return super().unlock_handshake(debug=debug)

            def read_device_info(self, debug=0):
                probe_calls["info"] += 1
                return super().read_device_info(debug=debug)

            def list_sessions(self, debug=0):
                probe_calls["sessions"] += 1
                return []

        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=lambda device, background_reader=True: SilentMetadataEngine(device, model=None),
            snapshot_function=lambda _backend: (),
            sleep_function=sleep_calls.append,
        )
        state = controller.scan()
        self.assertTrue(state.connected)
        self.assertEqual(state.model, "PO-x00 family device (model not reported)")
        self.assertEqual(
            sleep_calls,
            [wizard.SCAN_BOOT_RETRY_DELAY_SECONDS] * wizard.SCAN_BOOT_RETRY_ATTEMPTS,
        )
        expected_probes = 1 + wizard.SCAN_BOOT_RETRY_ATTEMPTS
        self.assertEqual(probe_calls["handshake"], expected_probes)
        self.assertEqual(probe_calls["info"], expected_probes)
        self.assertEqual(probe_calls["sessions"], expected_probes)

    def test_scan_protocol_b_without_model_does_not_retry(self):
        sleep_calls: list[float] = []
        probe_calls = {"info": 0}

        class CountingProtocolBEngine(FakeEngine):
            def read_device_info(self, debug=0):
                probe_calls["info"] += 1
                return super().read_device_info(debug=debug)

        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(
                backend_name="serial",
                descriptor={"vid_hex": "10C4", "pid_hex": "EA60"},
                protocol_name="cms50f37",
            ),
            engine_factory=lambda device, background_reader=True: CountingProtocolBEngine(
                device, protocol_name="cms50f37", model=None
            ),
            snapshot_function=lambda _backend: (),
            sleep_function=sleep_calls.append,
        )
        state = controller.scan()
        self.assertTrue(state.connected)
        self.assertEqual(sleep_calls, [])
        self.assertEqual(probe_calls["info"], 1)

    def test_poll_snapshot_changed(self):
        snapshots = iter([
            (),
            (),
            (("hidraw", "/dev/hidraw3", "28E9", False),),
            (("hidraw", "/dev/hidraw3", "28E9", True),),
        ])
        controller = wizard.WizardController(snapshot_function=lambda _backend: next(snapshots))
        controller.last_snapshot = next(snapshots)
        self.assertFalse(controller.poll_snapshot_changed())
        self.assertTrue(controller.poll_snapshot_changed())
        self.assertTrue(controller.poll_snapshot_changed())

    def test_default_save_dialog_target_inserts_collision_postfix(self):
        save_dir = os.path.join(self.temp_dir.name, "saves")
        os.makedirs(save_dir)
        config.set_workdir(save_dir)
        sessions = _make_sessions()
        controller = wizard.WizardController(snapshot_function=lambda _backend: ())
        folder, filename = controller.default_save_dialog_target(sessions, extension="html")
        self.assertEqual(folder, save_dir)
        self.assertTrue(filename.endswith(".html"))
        with open(os.path.join(folder, filename), "w", encoding="utf-8") as handle:
            handle.write("existing")
        _, next_filename = controller.default_save_dialog_target(sessions, extension="html")
        self.assertTrue(next_filename.endswith("_1.html"))

    def test_remember_save_directory_updates_config(self):
        save_dir = os.path.join(self.temp_dir.name, "custom_saves")
        os.makedirs(save_dir)
        controller = wizard.WizardController(snapshot_function=lambda _backend: ())
        controller.remember_save_directory(os.path.join(save_dir, "report.html"))
        self.assertEqual(config.get_workdir(), save_dir)

    def test_download_sessions_full_progress_and_device_id(self):
        progress_events = []
        save_path = os.path.join(self.temp_dir.name, "out.html")
        shared_id = {"value": "user"}

        def engine_factory(device, background_reader=True):
            engine = FakeEngine(device, device_id=shared_id["value"])
            original_set = engine.set_device_id

            def _set(new_id, debug=0):
                confirmed = original_set(new_id, debug=debug)
                shared_id["value"] = confirmed
                return confirmed

            engine.set_device_id = _set
            return engine

        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=engine_factory,
            snapshot_function=lambda _backend: (),
        )
        ok, confirmed, err = controller.set_device_id("Alice")
        self.assertTrue(ok)
        self.assertEqual(confirmed, "Alice")
        self.assertEqual(err, "")
        outcome = controller.download_sessions(
            _make_sessions(),
            save_path,
            on_progress=lambda progress: progress_events.append(progress),
        )
        self.assertTrue(outcome.ok)
        self.assertFalse(outcome.cancelled)
        self.assertEqual(outcome.saved_path, os.path.abspath(save_path))
        self.assertEqual(outcome.finished_count, 2)
        self.assertTrue(progress_events)
        with open(save_path, encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn('"device_id": "Alice"', content)

    def test_set_device_id_rejects_invalid_and_protocol_b(self):
        controller = wizard.WizardController(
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
        ok_bad, _, err_bad = controller.set_device_id("TOO_LONG_ID")
        self.assertFalse(ok_bad)
        self.assertIn("1–7 ASCII characters", err_bad)

        ok_proto_b, _, err_proto_b = controller.set_device_id("Alice")
        self.assertFalse(ok_proto_b)
        self.assertIn("protocol B", err_proto_b)

    def test_download_sessions_cancel_zero_finished_writes_nothing(self):
        cancel_event = threading.Event()
        cancel_event.set()
        save_path = os.path.join(self.temp_dir.name, "cancelled.html")
        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=lambda device, background_reader=True: FakeEngine(device),
            snapshot_function=lambda _backend: (),
        )
        outcome = controller.download_sessions(_make_sessions(), save_path, cancel_event=cancel_event)
        self.assertFalse(outcome.ok)
        self.assertTrue(outcome.cancelled)
        self.assertIsNone(outcome.saved_path)
        self.assertEqual(outcome.finished_count, 0)
        self.assertFalse(os.path.exists(save_path))

    def test_download_sessions_cancel_partial_saves_completed(self):
        save_path = os.path.join(self.temp_dir.name, "partial.csv")

        def engine_factory(device, background_reader=True):
            engine = FakeEngine(device)
            engine.cancel_on_session = 2
            return engine

        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=engine_factory,
            snapshot_function=lambda _backend: (),
        )
        outcome = controller.download_sessions(_make_sessions(), save_path)
        self.assertFalse(outcome.ok)
        self.assertTrue(outcome.cancelled)
        self.assertEqual(outcome.saved_path, os.path.abspath(save_path))
        self.assertEqual(outcome.finished_count, 1)
        self.assertTrue(os.path.exists(save_path))

    def test_delete_all_recordings_and_sync_time(self):
        shared_sessions = _make_sessions()
        engine_holder = []

        def engine_factory(device, background_reader=True):
            engine = FakeEngine(device, sessions=shared_sessions)
            engine_holder.append(engine)
            return engine

        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=engine_factory,
            snapshot_function=lambda _backend: (),
        )
        fixed_time = datetime(2026, 12, 23, 21, 0, 0)
        ok, error_message = controller.sync_device_time(now_function=lambda: fixed_time)
        self.assertTrue(ok)
        self.assertEqual(error_message, "")
        self.assertEqual(engine_holder[0].set_time_calls, [fixed_time])

        erase_ok, refreshed = controller.delete_all_recordings()
        self.assertTrue(erase_ok)
        self.assertTrue(refreshed.connected)
        self.assertEqual(refreshed.sessions, [])
        self.assertEqual(engine_holder[1].clear_calls, [0])

    def test_delete_all_recordings_closes_engine_before_scan_when_erase_unsupported(self):
        open_handles = {"count": 0}

        class ExclusiveDevice(FakeDevice):
            def connect(self):
                if open_handles["count"] > 0:
                    raise OSError("device already open")
                open_handles["count"] += 1
                return super().connect()

            def close(self):
                if self.connected:
                    open_handles["count"] -= 1
                super().close()

        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: ExclusiveDevice(
                backend_name="serial",
                descriptor={"vid_hex": "10C4", "pid_hex": "EA60"},
                protocol_name="cms50f37",
            ),
            engine_factory=lambda device, background_reader=True: FakeEngine(
                device, protocol_name="cms50f37", model="50D(A)+"
            ),
            snapshot_function=lambda _backend: (),
        )
        erase_ok, refreshed = controller.delete_all_recordings()
        self.assertFalse(erase_ok)
        self.assertTrue(refreshed.connected)
        self.assertEqual(open_handles["count"], 0)

    def test_download_sessions_cancel_partial_save_oserror_returns_outcome(self):
        save_path = os.path.join(self.temp_dir.name, "partial.csv")

        def engine_factory(device, background_reader=True):
            engine = FakeEngine(device)
            engine.cancel_on_session = 2
            return engine

        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=engine_factory,
            snapshot_function=lambda _backend: (),
        )
        with mock.patch.object(controller, "_save_records", side_effect=OSError("disk full")):
            outcome = controller.download_sessions(_make_sessions(), save_path)
        self.assertFalse(outcome.ok)
        self.assertTrue(outcome.cancelled)
        self.assertIsNone(outcome.saved_path)
        self.assertEqual(outcome.finished_count, 1)
        self.assertIn("Failed to save partial download: disk full", outcome.error_message)

    def test_convert_spo2_to_html(self):
        from fiedle400 import export

        spo2_path = os.path.join(self.temp_dir.name, "sample.spo2")
        html_path = os.path.join(self.temp_dir.name, "sample.html")
        export.export_records(
            [
                {"timestamp": "2026-10-18T22:41:07", "spo2": 97, "heart_rate": 65, "flags": "ok"},
                {"timestamp": "2026-10-18T22:41:08", "spo2": 96, "heart_rate": 66, "flags": "ok"},
            ],
            output_filename=spo2_path,
            format="spo2",
        )
        controller = wizard.WizardController(snapshot_function=lambda _backend: ())
        config.set_device_id("Bob")
        directory, suggested_name = controller.suggest_converted_html_target(spo2_path)
        self.assertEqual(directory, self.temp_dir.name)
        self.assertEqual(suggested_name, "sample.html")
        written = controller.convert_spo2_to_html(spo2_path, html_path)
        self.assertEqual(written, os.path.abspath(html_path))
        with open(html_path, encoding="utf-8") as handle:
            self.assertIn('"device_id": "Bob"', handle.read())

    def test_format_session_start_clockless_and_convert_zero_date_spo2(self):
        from fiedle400 import export

        clockless_session = protocol.SessionInfo(session_id=1, user_id=1, record_count=9, timestamp=None)
        self.assertEqual(wizard.format_session_start(clockless_session), "00:00:00")

        spo2_path = os.path.join(self.temp_dir.name, "po250.spo2")
        html_path = os.path.join(self.temp_dir.name, "po250.html")
        with open(spo2_path, "wb") as handle:
            handle.write(
                export.build_spo2_binary(
                    [
                        {"timestamp": "00:00:00", "spo2": 97, "heart_rate": 65, "flags": "ok"},
                        {"timestamp": "00:00:01", "spo2": 96, "heart_rate": 66, "flags": "ok"},
                    ]
                )
            )
        controller = wizard.WizardController(snapshot_function=lambda _backend: ())
        written = controller.convert_spo2_to_html(spo2_path, html_path)
        self.assertEqual(written, os.path.abspath(html_path))
        with open(html_path, encoding="utf-8") as handle:
            html_content = handle.read()
        self.assertIn("00:00:00", html_content)
        self.assertIn("00:00:01", html_content)

    def test_event_parameters_apply_to_download_and_convert_html(self):
        from fiedle400 import export

        controller = wizard.WizardController(
            device_factory=lambda **_kwargs: FakeDevice(),
            engine_factory=lambda device, background_reader=True: FakeEngine(device),
            snapshot_function=lambda _backend: (),
        )
        updated = controller.set_event_parameters(
            desat_drop=3,
            desat_min_time=12,
            desat_criteria=90,
            pulse_drop=7,
            pulse_min_time=11,
        )
        self.assertEqual(controller.get_event_parameters(), updated)

        download_html = os.path.join(self.temp_dir.name, "download_custom.html")
        outcome = controller.download_sessions(_make_sessions(), download_html)
        self.assertTrue(outcome.ok)
        with open(download_html, encoding="utf-8") as handle:
            downloaded_content = handle.read()
        self.assertIn('"drop": 3, "min_time": 12, "max_time": 180, "criteria": 90', downloaded_content)
        self.assertIn('"drop": 7, "min_time": 11, "max_time": 180', downloaded_content)

        spo2_path = os.path.join(self.temp_dir.name, "convert_custom.spo2")
        converted_html = os.path.join(self.temp_dir.name, "convert_custom.html")
        export.export_records(
            [{"timestamp": "2026-10-18T22:41:07", "spo2": 97, "heart_rate": 65, "flags": "ok"}],
            output_filename=spo2_path,
            format="spo2",
        )
        controller.convert_spo2_to_html(spo2_path, converted_html)
        with open(converted_html, encoding="utf-8") as handle:
            converted_content = handle.read()
        self.assertIn('"drop": 3, "min_time": 12, "max_time": 180, "criteria": 90', converted_content)
        self.assertIn('"drop": 7, "min_time": 11, "max_time": 180', converted_content)

        reset_values = controller.reset_event_parameters()
        self.assertEqual(reset_values, config.DEFAULT_EVENT_PARAMETERS)


class TestCliConfigDeviceId(WizardControllerTestBase):
    def test_config_command_sets_and_shows_device_id(self):
        args_set = SimpleNamespace(workdir=None, device_id="Alice")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exit_code = cli.command_config(args_set)
        self.assertEqual(exit_code, 0)
        self.assertEqual(config.get_device_id(), "Alice")

        args_show = SimpleNamespace(workdir=None, device_id=None)
        output_show = io.StringIO()
        with contextlib.redirect_stdout(output_show):
            exit_code_show = cli.command_config(args_show)
        self.assertEqual(exit_code_show, 0)
        self.assertIn("Device ID", output_show.getvalue())
        self.assertIn("Alice", output_show.getvalue())


if __name__ == "__main__":
    unittest.main()
