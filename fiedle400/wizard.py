"""Headless controller for the fiedle400 graphical wizard (P127, docs/WIZARD_UI.md).

Coordinates passive OS device enumeration polling, read-only device inspection,
session downloads with progress and cancellation, local username and save-folder
preferences, RTC synchronization, PO-400 flash erase, and .spo2-to-HTML conversion.
Contains zero GUI toolkit imports so it stays testable without a display server.
"""

from dataclasses import dataclass, field
from datetime import datetime
import os
import sys
from typing import Callable, List, Optional, Tuple

from fiedle400 import browser, config, device_helpers, export, hid_driver, protocol, recording, serial_engine, serial_port, spo2_viewer
from fiedle400.hid_driver import PulsoxHidDevice
from fiedle400.protocol.hardware import HID_USB_IDS

NOT_REPORTED = "not reported by the device"
ERASE_REFUSED = device_helpers.ERASE_REFUSED
PROJECT_URL = device_helpers.PROJECT_URL


@dataclass
class DeviceState:
    """Snapshot of the connected (or disconnected) device displayed on screen 2.1."""

    connected: bool
    status_text: str
    port: str = "—"
    model: str = "—"
    firmware: str = "—"
    serial: str = "—"
    clock_text: str = "—"
    user_id: int = 1
    username: str = "user"
    sessions: List[protocol.SessionInfo] = field(default_factory=list)
    can_erase: bool = False
    can_set_time: bool = False
    protocol_name: str = "po400"
    model_warning: str = ""


@dataclass
class DownloadProgress:
    """Overall and per-recording download progress delivered to the UI."""

    session_index: int
    session_total: int
    session_start_text: str
    session_duration_text: str
    current_records: int
    current_target: int
    overall_records: int
    overall_target: int
    percent: int


@dataclass
class DownloadOutcome:
    """Final result of a background download workflow."""

    ok: bool
    cancelled: bool
    saved_path: Optional[str]
    finished_count: int
    warnings: List[str] = field(default_factory=list)
    error_message: Optional[str] = None


def format_duration_clock(total_seconds: int) -> str:
    """Format seconds as HH:MM:SS for the wizard recordings table and progress view."""
    clamped = max(0, int(total_seconds))
    hours = clamped // 3600
    minutes = (clamped % 3600) // 60
    seconds = clamped % 60
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def format_session_start(session: protocol.SessionInfo) -> str:
    """Format a session start timestamp for display."""
    if session.timestamp is None:
        return "00:00:00"
    return session.timestamp.strftime("%Y-%m-%d %H:%M:%S")


def _normalize_backend(backend: Optional[str]) -> Optional[str]:
    if backend is None:
        return None
    normalized = backend.lower().strip()
    if normalized in ("raw", "hidraw"):
        return "hidraw"
    if normalized in ("hid", "api", "hidapi"):
        return "hid"
    if normalized in ("serial", "com", "tty"):
        return "serial"
    return normalized


def passive_device_snapshot(backend: Optional[str] = None) -> tuple:
    """Return an immutable snapshot of OS-enumerated devices without opening any handle."""
    selected_backend = _normalize_backend(backend)
    entries = []

    if selected_backend in (None, "hidraw") and sys.platform.startswith("linux"):
        try:
            for device_path, uevent_text, is_readable in hid_driver.find_pulsox_hid_devices():
                entries.append(("hidraw", str(device_path), str(uevent_text), bool(is_readable)))
        except Exception:
            pass

    if selected_backend == "hid" or (selected_backend is None and not sys.platform.startswith("linux")):
        try:
            import hid

            supported_ids = set(HID_USB_IDS)
            for item in hid.enumerate():
                vendor_id = item.get("vendor_id")
                product_id = item.get("product_id")
                if (vendor_id, product_id) not in supported_ids:
                    continue
                raw_path = item.get("path", "")
                if isinstance(raw_path, bytes):
                    path_text = raw_path.decode("utf-8", errors="ignore")
                else:
                    path_text = str(raw_path)
                entries.append(("hid", path_text, f"{vendor_id:04X}", f"{product_id:04X}"))
        except Exception:
            pass

    if selected_backend in (None, "serial"):
        try:
            for port, vendor_hex, product_hex in serial_port.find_serial_candidates():
                is_accessible = (
                    os.access(port, os.R_OK | os.W_OK)
                    if sys.platform.startswith("linux")
                    else True
                )
                entries.append(("serial", str(port), str(vendor_hex), str(product_hex), bool(is_accessible)))
        except Exception:
            pass

    return tuple(sorted(entries))


class WizardController:
    """Stateful, GUI-independent controller driving all wizard operations."""

    def __init__(
        self,
        device_path: Optional[str] = None,
        backend: Optional[str] = None,
        verbose: int = 0,
        device_factory=PulsoxHidDevice,
        engine_factory=serial_engine.make_engine,
        snapshot_function: Callable[[Optional[str]], tuple] = passive_device_snapshot,
        browser_opener: Optional[Callable[[str], bool]] = None,
    ):
        self.device_path = device_path
        self.backend = backend
        self.verbose = verbose
        self.device_factory = device_factory
        self.engine_factory = engine_factory
        self.snapshot_function = snapshot_function
        self.browser_opener = browser_opener
        self.last_snapshot: Optional[tuple] = None

    def _open_engine(self):
        device = self.device_factory(device_path=self.device_path, backend=self.backend)
        node_path = device.connect()
        try:
            engine = self.engine_factory(device, background_reader=True)
        except Exception:
            device.close()
            raise
        return device, node_path, engine

    def scan(self) -> DeviceState:
        """Connect briefly to inspect device metadata and sessions, then close the handle."""
        self.last_snapshot = self.snapshot_function(self.backend)
        username = self.get_username()
        try:
            device, node_path, engine = self._open_engine()
        except PermissionError as error:
            if sys.platform.startswith("linux"):
                status_text = f"Permission denied — run sudo ./fiedle400_setup-udev.sh ({error})"
            else:
                status_text = f"Permission denied — {error}"
            return DeviceState(connected=False, status_text=status_text, username=username)
        except Exception:
            return DeviceState(
                connected=False,
                status_text="Not detected — plug in USB and turn device on",
                username=username,
            )

        try:
            handshake_user_id = engine.unlock_handshake(debug=self.verbose)
            info_result = engine.read_device_info(debug=self.verbose)
            sessions = engine.list_sessions(debug=self.verbose)
            can_erase = device_helpers.erase_supported(device)
            protocol_name = getattr(engine, "protocol", "po400")
            if not isinstance(protocol_name, str):
                protocol_name = "po400"
            can_set_time = protocol_name != "cms50f37"
        except Exception:
            return DeviceState(
                connected=False,
                status_text="Not detected — plug in USB and turn device on",
                username=username,
            )
        finally:
            engine.close()

        device_info = info_result.get("device_info") if isinstance(info_result, dict) else None
        hardware_id = getattr(device_info, "hardware_id", None) if device_info is not None else None
        firmware_value = getattr(device_info, "firmware_version", None) if device_info is not None else None
        serial_value = getattr(device_info, "serial_number", None) if device_info is not None else None
        rtc_time_text = info_result.get("rtc_time_text") if isinstance(info_result, dict) else None
        active_user_id = info_result.get("active_user_id") if isinstance(info_result, dict) else None

        if not isinstance(active_user_id, int) or active_user_id < 1:
            active_user_id = (
                handshake_user_id
                if isinstance(handshake_user_id, int) and handshake_user_id >= 1
                else 1
            )

        clock_text = rtc_time_text if (rtc_time_text and rtc_time_text != "N/A") else NOT_REPORTED
        model_text = protocol.describe_model(hardware_id, protocol_name)
        model_warning = ""
        if not protocol.is_known_model(hardware_id, protocol_name):
            model_warning = (
                "This model has not been tested with fiedle400 yet. Downloading should work "
                f"but is unconfirmed; please send the output of 'fiedle400 info' to {PROJECT_URL}/issues"
            )

        return DeviceState(
            connected=True,
            status_text="Connected",
            port=node_path or "—",
            model=model_text,
            firmware=firmware_value or NOT_REPORTED,
            serial=serial_value or NOT_REPORTED,
            clock_text=clock_text,
            user_id=active_user_id,
            username=username,
            sessions=list(sessions or []),
            can_erase=can_erase,
            can_set_time=can_set_time,
            protocol_name=protocol_name,
            model_warning=model_warning,
        )

    def poll_snapshot_changed(self) -> bool:
        """Compare current passive OS enumeration against the last recorded snapshot."""
        current_snapshot = self.snapshot_function(self.backend)
        if current_snapshot != self.last_snapshot:
            self.last_snapshot = current_snapshot
            return True
        return False

    def get_username(self) -> str:
        """Return the configured local username for User #1 exports."""
        return config.get_username()

    def set_username(self, username: Optional[str]) -> str:
        """Persist the local username for User #1 exports and return the normalized value."""
        config.set_username(username)
        return config.get_username()

    def default_open_directory(self) -> str:
        """Resolve the default folder for file dialogs (env override > saved > default/cwd)."""
        try:
            override_directory = config.explicit_workdir(None)
        except config.WorkdirError:
            override_directory = None
        if override_directory:
            return override_directory

        configured = config.get_workdir()
        if configured:
            usable = config.ensure_usable_directory(configured)
            if usable:
                return usable

        default_directory = config.default_workdir()
        if os.path.isdir(default_directory):
            return default_directory
        return os.getcwd()

    def default_save_dialog_target(
        self,
        selected_sessions: List[protocol.SessionInfo],
        extension: str = "html",
    ) -> Tuple[str, str]:
        """Return (initialdir, initialfile) with upfront collision postfixing (P057)."""
        folder = self.default_open_directory()
        filename = export.generate_iso_filename(selected_sessions, extension=extension)
        available_path = export.get_next_available_filename(os.path.join(folder, filename))
        return folder, os.path.basename(available_path)

    def remember_save_directory(self, chosen_path: str) -> None:
        """Persist the chosen save folder unless FIEDLE400_WORKDIR overrides it."""
        try:
            if config.explicit_workdir(None) is not None:
                return
        except config.WorkdirError:
            return
        directory = os.path.dirname(os.path.abspath(chosen_path))
        usable = config.ensure_usable_directory(directory)
        if usable:
            config.set_workdir(usable)

    def _save_records(self, records: List[dict], target_path: str) -> str:
        return export.export_records(
            records,
            output_filename=target_path,
            username=self.get_username(),
        )

    def download_sessions(
        self,
        selected_sessions: List[protocol.SessionInfo],
        target_path: str,
        on_progress: Optional[Callable[[DownloadProgress], None]] = None,
        cancel_event=None,
    ) -> DownloadOutcome:
        """Download selected sessions oldest-first and write the requested output file."""
        from fiedle400.engine.device import DownloadCancelledError

        ordered_sessions = sorted(
            selected_sessions,
            key=lambda session: (session.timestamp is None, session.timestamp or datetime.min),
        )
        overall_target = sum(max(session.record_count, 0) for session in ordered_sessions)
        completed_records: List[dict] = []
        completed_count = 0
        finished_count = 0
        cancel_check = cancel_event.is_set if cancel_event is not None else None

        try:
            _device, _node_path, engine = self._open_engine()
        except Exception as error:
            return DownloadOutcome(
                ok=False,
                cancelled=False,
                saved_path=None,
                finished_count=0,
                warnings=[],
                error_message=str(error),
            )

        engine.download_warnings = []
        try:
            total_sessions = len(ordered_sessions)
            for session_index, session in enumerate(ordered_sessions, start=1):
                if cancel_check is not None and cancel_check():
                    raise DownloadCancelledError("Download cancelled by user.")

                session_start_text = format_session_start(session)
                session_duration_text = format_duration_clock(session.duration_seconds)
                session_target = max(session.record_count, 0)

                def report_progress(
                    current_records: int,
                    current_target: int,
                    active_index: int = session_index,
                    active_start: str = session_start_text,
                    active_duration: str = session_duration_text,
                    base_completed: int = completed_count,
                    default_target: int = session_target,
                ) -> None:
                    if on_progress is None:
                        return
                    effective_target = current_target if (current_target and current_target > 0) else default_target
                    overall_records = base_completed + current_records
                    if overall_target > 0:
                        percent = min(100, max(0, int(round((overall_records * 100) / overall_target))))
                    elif effective_target > 0:
                        percent = min(100, max(0, int(round((current_records * 100) / effective_target))))
                    else:
                        percent = 0
                    on_progress(
                        DownloadProgress(
                            session_index=active_index,
                            session_total=total_sessions,
                            session_start_text=active_start,
                            session_duration_text=active_duration,
                            current_records=current_records,
                            current_target=effective_target,
                            overall_records=overall_records,
                            overall_target=overall_target,
                            percent=percent,
                        )
                    )

                session_records = engine.download_session(
                    session,
                    debug=self.verbose,
                    on_progress=report_progress,
                    cancel_check=cancel_check,
                )
                completed_records.extend(session_records)
                completed_count += len(session_records)
                finished_count += 1
                report_progress(len(session_records), session_target)

            warnings = list(getattr(engine, "download_warnings", []) or [])
            protocol_name = getattr(engine, "protocol", "po400")
        except DownloadCancelledError:
            warnings = list(getattr(engine, "download_warnings", []) or [])
            if completed_records:
                saved_path = None
                try:
                    saved_path = self._save_records(completed_records, target_path)
                    error_message = (
                        f"Download cancelled. Saved {finished_count} completed "
                        f"recording(s) to {os.path.basename(saved_path)}."
                    )
                except OSError as save_error:
                    error_message = f"Download cancelled.\n\nFailed to save partial download: {save_error}"
                return DownloadOutcome(
                    ok=False,
                    cancelled=True,
                    saved_path=saved_path,
                    finished_count=finished_count,
                    warnings=warnings,
                    error_message=error_message,
                )
            return DownloadOutcome(
                ok=False,
                cancelled=True,
                saved_path=None,
                finished_count=0,
                warnings=warnings,
                error_message=None,
            )
        except Exception as error:
            warnings = list(getattr(engine, "download_warnings", []) or [])
            saved_path = None
            error_message = str(error)
            if completed_records:
                try:
                    saved_path = self._save_records(completed_records, target_path)
                    error_message = (
                        f"{error_message}\n\nSaved {finished_count} completed "
                        f"recording(s) to {os.path.basename(saved_path)}."
                    )
                except Exception as save_error:
                    error_message = f"{error_message}\n\nFailed to save partial download: {save_error}"
            return DownloadOutcome(
                ok=False,
                cancelled=False,
                saved_path=saved_path,
                finished_count=finished_count,
                warnings=warnings,
                error_message=error_message,
            )
        finally:
            engine.close()

        try:
            saved_path = self._save_records(completed_records, target_path)
        except Exception as error:
            return DownloadOutcome(
                ok=False,
                cancelled=False,
                saved_path=None,
                finished_count=finished_count,
                warnings=warnings,
                error_message=str(error),
            )

        if protocol_name != "cms50f37":
            probe_out_alert = device_helpers.probe_out_alert(completed_records)
            if probe_out_alert:
                warnings.append(probe_out_alert)

        return DownloadOutcome(
            ok=True,
            cancelled=False,
            saved_path=saved_path,
            finished_count=len(ordered_sessions),
            warnings=warnings,
            error_message=None,
        )

    def delete_all_recordings(self) -> Tuple[bool, DeviceState]:
        """Erase all stored recordings (PO-400 only) and return (ok, refreshed_state)."""
        try:
            device, _node_path, engine = self._open_engine()
        except Exception:
            return False, self.scan()

        try:
            if not device_helpers.erase_supported(device):
                erase_ok = False
            else:
                erase_ok = bool(engine.clear_memory(0, debug=self.verbose))
        except Exception:
            erase_ok = False
        finally:
            engine.close()

        refreshed = self.scan()
        return erase_ok, refreshed

    def sync_device_time(self, now_function: Callable[[], datetime] = datetime.now) -> Tuple[bool, str]:
        """Synchronize the device RTC clock to system time."""
        try:
            _device, _node_path, engine = self._open_engine()
        except Exception as error:
            return False, str(error)

        try:
            if getattr(engine, "protocol", "po400") == "cms50f37":
                return False, "Setting the clock is not supported for the PO-250 (protocol B)."
            confirmed = engine.set_rtc_time(now_function(), debug=self.verbose)
        except Exception as error:
            return False, str(error)
        finally:
            engine.close()

        if confirmed:
            return True, ""
        return False, "The device did not confirm the new time (no 0xF3 reply)."

    def suggest_converted_html_target(self, source_path: str) -> Tuple[str, str]:
        """Return (directory, filename) for converting a recording file to HTML."""
        directory = os.path.dirname(os.path.abspath(source_path)) or os.getcwd()
        stem = os.path.splitext(os.path.basename(source_path))[0]
        available_path = export.get_next_available_filename(os.path.join(directory, f"{stem}.html"))
        return directory, os.path.basename(available_path)

    def convert_spo2_to_html(self, source_path: str, target_path: str) -> str:
        """Load an on-disk recording file and write a standalone HTML viewer report."""
        _start_time, records = recording.load_session_file(source_path)
        html_content = spo2_viewer.build_viewer_html(records, username=self.get_username())
        output_path = os.path.abspath(target_path)
        with open(output_path, "w", encoding="utf-8") as html_file:
            html_file.write(html_content)
        return output_path

    def open_in_browser(self, path: str) -> bool:
        """Open a saved HTML file in the system default web browser."""
        if self.browser_opener is not None:
            return bool(self.browser_opener(path))
        return bool(browser.open_in_viewer(path))
