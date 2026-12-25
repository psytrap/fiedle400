"""fiedle400 Command-Line Interface (CLI).

Commands:
  info     - Read hardware model, firmware version, and USB descriptors.
  sessions - List stored recording sessions on device.
  download - Extract recorded sessions and save them (HTML viewer by default).
  clear    - Delete stored recording sessions from device flash memory.
  set-time - Set device Real-Time Clock (RTC).
  set-id   - Write the 7-character Device ID to a PO-400.
  selftest - Read-only hardware check across available backends.
  config   - Show or change stored settings.
  view     - Open a temporary HTML viewer for a recording on disk.
  convert  - Convert a recording on disk (.spo2, .csv, .json) to an HTML report.
"""

import argparse
import codecs
import os
import platform
import sys
from datetime import datetime
from typing import Any

from fiedle400 import (
    __version__,
    browser,
    config,
    desaturation,
    device_helpers,
    export,
    protocol,
    serial_engine,
)
from fiedle400.hid_driver import PulsoxHidDevice

PROJECT_URL = device_helpers.PROJECT_URL

# ASCII stand-ins for symbols on consoles whose encoding cannot represent them.
_ASCII_FALLBACKS = {
    "❌": "[X]",    # cross mark
    "✅": "[OK]",   # white heavy check mark
    "⚠": "[!]",    # warning sign
    "✓": "v",      # check mark
    "✗": "x",      # ballot x
    "\U0001f4ca": "*",  # bar chart
    "\U0001f50d": "*",  # magnifying glass
    "\U0001f552": "*",  # clock face
    "└": "\\",     # box drawings up and right
    "├": "+",      # box drawings vertical and right
    "─": "-",      # box drawings horizontal
    "│": "|",      # box drawings vertical
    "—": "-",      # em dash
    "️": "",       # variation selector-16, renders as nothing
}

_ENCODING_ERROR_HANDLER = "fiedle400_ascii_fallback"


def _ascii_fallback_error_handler(error):
    """Codec error handler: substitute ASCII for characters the console cannot encode."""
    if not isinstance(error, UnicodeEncodeError):
        raise error
    bad = error.object[error.start:error.end]
    return ("".join(_ASCII_FALLBACKS.get(char, "?") for char in bad), error.end)


def _configure_output_encoding() -> None:
    """Keep output printable on consoles with a legacy single-byte codepage."""
    codecs.register_error(_ENCODING_ERROR_HANDLER, _ascii_fallback_error_handler)
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(errors=_ENCODING_ERROR_HANDLER)
        except (ValueError, OSError, AttributeError):
            pass


def tool_version_line() -> str:
    """Tool version plus runtime info for pasted bug reports."""
    build = "standalone binary" if getattr(sys, "frozen", False) else f"Python {platform.python_version()}"
    return f"{__version__} ({build}, {platform.system()} {platform.release()}, {platform.machine()})"


def _connect(args, purpose: str):
    """Open the device selected by -d/-b (or auto-detect) for a command handler."""
    print(f"Connecting to pulse oximeter to {purpose}...")
    try:
        device = PulsoxHidDevice(device_path=getattr(args, "device", None), backend=getattr(args, "backend", None))
        node_path = device.connect()
    except Exception as error:
        print(f"Error connecting: {error}")
        return None, None
    print(f"Connected to {node_path}!")
    return device, node_path


def _protocol_b_unsupported(engine, message: str) -> bool:
    """Close `engine` and return True when it speaks protocol B (PO-250)."""
    if getattr(engine, "protocol", None) != "cms50f37":
        return False
    print(message)
    engine.close()
    return True


def _report_erase(ok, what: str = "the recordings") -> None:
    """Report erase outcome after `clear_memory` re-lists the device."""
    if ok:
        print(f"✅ Erased {what} from the device.")
    else:
        print(f"⚠️ {what[:1].upper() + what[1:]} still listed on the device after the erase.")


def _resolve_recording_file(filepath: str | None) -> str | None:
    """Return `filepath` or the latest recording in cwd, then configured workdir."""
    from fiedle400 import recording
    if filepath:
        return filepath
    search = [os.getcwd()]
    workdir = config.get_workdir()
    if workdir and os.path.abspath(workdir) != search[0]:
        search.append(workdir)
    resolved = next(filter(None, (recording.find_latest_session_file(directory) for directory in search)), None)
    if not resolved:
        print(f"❌ No recording (.spo2, .csv, .json) found in: {', '.join(search)}")
        return None
    return resolved


def _print_event_defaults(event_parameters: dict[str, int]) -> None:
    print(
        f"Desaturation  : drop >= {event_parameters['desat_drop']}%, "
        f"min {event_parameters['desat_min_time']}-{desaturation.MAX_TIME} s, "
        f"severe < {event_parameters['desat_criteria']}%"
    )
    print(
        f"Pulse-rate    : drop >= {event_parameters['pulse_drop']} bpm, "
        f"min {event_parameters['pulse_min_time']}-{desaturation.MAX_TIME} s"
    )


def command_config(args) -> int:
    """Handler for 'config': show or change stored settings."""
    changed = False
    if getattr(args, "workdir", None):
        chosen = config.ensure_usable_directory(args.workdir)
        if not chosen:
            print(f"❌ Cannot create or write to: {args.workdir}")
            return 1
        saved = config.set_workdir(chosen)
        if not saved:
            print(f"❌ Could not write the settings file at {config.config_path()}")
            return 1
        print(f"✅ Working directory set to: {chosen}")
        print(f"   Saved in {saved}")
        changed = True

    if getattr(args, "device_id", None) is not None:
        saved = config.set_device_id(args.device_id)
        if not saved:
            print(f"❌ Could not write the settings file at {config.config_path()}")
            return 1
        print(f"✅ Device ID set to: {config.get_device_id()}")
        print(f"   Saved in {saved}")
        changed = True

    reset_event_defaults = bool(getattr(args, "reset_event_defaults", False))
    event_overrides = {
        "desat_drop": getattr(args, "desat_drop", None),
        "desat_min_time": getattr(args, "desat_min_time", None),
        "desat_criteria": getattr(args, "desat_criteria", None),
        "pulse_drop": getattr(args, "pulse_drop", None),
        "pulse_min_time": getattr(args, "pulse_min_time", None),
    }
    has_event_overrides = any(value is not None for value in event_overrides.values())

    if reset_event_defaults:
        try:
            reset_values = config.reset_event_parameters()
        except OSError as error:
            print(f"❌ {error}")
            return 1
        if not has_event_overrides:
            print("✅ Event defaults reset to factory values.")
            _print_event_defaults(reset_values)
        changed = True

    if has_event_overrides:
        try:
            updated_events = config.set_event_parameters(**event_overrides)
        except (ValueError, OSError) as error:
            print(f"❌ {error}")
            return 1
        print("✅ Event defaults updated:")
        _print_event_defaults(updated_events)
        print(f"   Saved in {config.config_path()}")
        changed = True

    if changed:
        return 0

    print(f"Settings file : {config.config_path()}")
    current = config.get_workdir()
    if current:
        print(f"Working dir   : {current}")
    else:
        print(f"Working dir   : (not set; would offer {config.default_workdir()})")
    print(f"Device ID     : {config.get_device_id()}")
    _print_event_defaults(config.get_event_parameters())
    return 0


def command_view(args) -> int:
    """Handler for 'view': open a temporary HTML viewer page in the default browser."""
    from fiedle400 import recording
    filepath = _resolve_recording_file(args.file)
    if not filepath:
        return 1
    try:
        _, records = recording.load_session_file(filepath)
    except (OSError, ValueError) as error:
        print(f"❌ Cannot read {filepath}: {error}")
        return 1
    print(f"Opening {len(records):,} records of {filepath} in the viewer...")
    browser.open_spo2_viewer(
        records,
        filepath,
        device_id=config.get_device_id(),
        event_parameters=config.get_event_parameters(),
    )
    return 0


def command_convert(args) -> int:
    """Handler for 'convert': write a standalone HTML viewer report for a recording."""
    from fiedle400 import recording
    from fiedle400.viewer import spo2_viewer
    filepath = _resolve_recording_file(args.file)
    if not filepath:
        return 1
    try:
        _, records = recording.load_session_file(filepath)
    except (OSError, ValueError) as error:
        print(f"❌ Cannot read {filepath}: {error}")
        return 1
    html_path = os.path.abspath(args.output or os.path.splitext(filepath)[0] + ".html")
    page = spo2_viewer.build_viewer_html(
        records,
        device_id=config.get_device_id(),
        event_parameters=config.get_event_parameters(),
    )
    try:
        with open(html_path, "w", encoding="utf-8") as html_file:
            html_file.write(page)
    except OSError as error:
        print(f"❌ Cannot write {html_path}: {error}")
        return 1
    print(f"✅ Viewer page for {len(records):,} records of {filepath}: {html_path}")
    return 0


def command_download(args) -> int:
    """Handler for 'download': extract stored sessions and write the requested format."""
    download_all = args.session == 0
    verbose_level = getattr(args, "verbose", 0)

    try:
        override_directory = None if args.output else config.explicit_workdir(getattr(args, "workdir", None))
    except config.WorkdirError as error:
        print(f"❌ {error}")
        return 1

    dump_path = None
    if getattr(args, "dump", None) is not None:
        if args.dump == "auto":
            timestamp_text = datetime.now().strftime("%Y%m%d_%H%M%S")
            dump_path = f"fiedle400_download_{timestamp_text}.dump"
        else:
            dump_path = args.dump

    device, _ = _connect(args, "extract recording data")
    if device is None:
        return 1

    engine = serial_engine.make_engine(device, background_reader=True)
    total_records: list[dict[str, Any]] = []
    hardware_device_id: str | None = None
    try:
        returned = engine.download_all_sessions(
            target_session=args.session,
            download_all=download_all,
            timeout_override=args.timeout,
            debug=verbose_level,
            dump_file=dump_path,
            records_out=total_records,
        )
        if isinstance(returned, list):
            total_records = returned
        if total_records and getattr(engine, "protocol", None) != "cms50f37" and hasattr(engine, "read_device_id"):
            try:
                raw_id = engine.read_device_id(debug=verbose_level)
                if isinstance(raw_id, str) and raw_id.strip():
                    hardware_device_id = raw_id.strip()
            except Exception:
                hardware_device_id = None
    except KeyboardInterrupt:
        print("\nDownload interrupted by user. Nothing saved.")
        return 130
    finally:
        engine.close()

    print(f"\nDownload complete. Total records collected across all sessions: {len(total_records)}")
    if not total_records:
        print("❌ No recording data was received from the device, so nothing was saved. "
              "Check that a recording is stored (fiedle400 sessions) and that the device is connected and awake.")
        return 1

    export_format = args.format.lower()
    device_id = hardware_device_id or config.get_device_id()
    if args.output:
        target_path = args.output
    else:
        target_directory = override_directory or config.resolve_workdir()
        default_filename = export.default_filename_for_records(
            total_records,
            extension=export_format,
            device_id=device_id,
        )
        candidate = os.path.join(target_directory, default_filename) if target_directory else default_filename
        target_path = export.get_next_available_filename(os.path.abspath(candidate))

    saved_path = export.export_records(
        total_records,
        output_filename=target_path,
        format=export_format,
        device_id=device_id,
        event_parameters=config.get_event_parameters(),
    )
    print(f"✅ Saved all session recordings to: {saved_path}")
    alert = device_helpers.probe_out_alert(total_records) if getattr(engine, "protocol", None) != "cms50f37" else None
    if alert:
        print(alert)
    if dump_path:
        print(f"🔍 Saved diagnostic raw HID frame dump to: {os.path.abspath(dump_path)}")
    return 0


def command_sessions(args) -> int:
    """Handler for 'sessions': list stored recording sessions on device."""
    device, _ = _connect(args, "query recorded session index")
    if device is None:
        return 1

    engine = serial_engine.make_engine(device, background_reader=True)
    try:
        sessions = engine.list_sessions(debug=getattr(args, "verbose", 0))
    except KeyboardInterrupt:
        print("\nSession query interrupted by user.")
        return 130
    finally:
        engine.close()

    print("\n==================================================")
    print(f"  STORED RECORDING SESSIONS  (fiedle400 v{__version__})")
    print("==================================================")

    if not sessions:
        print("No stored recording sessions found in device memory.")
        print("(Note: To record a session, set Record=ON in the device menu while measuring).")
    else:
        print(f"{'Session ID':<12} | {'User':<6} | {'Records':<10} | {'Duration':<12} | {'Timestamp':<20}")
        print("-" * 73)
        for session in sessions:
            timestamp_text = session.timestamp.strftime("%Y-%m-%d %H:%M:%S") if session.timestamp else "00:00:00"
            mode = "  (Manual mode)" if session.manual else ""
            print(f"{session.session_id:<12} | {session.user_id:<6} | {session.record_count:<10} | {session.duration_text:<12} | {timestamp_text:<20}{mode}")
        print(f"\nTotal sessions found: {len(sessions)}")

    return 0


def command_clear(args) -> int:
    """Handler for 'clear': delete stored recording sessions from device flash."""
    session_id = args.session
    target_text = f"Session #{session_id}" if session_id > 0 else "ALL stored recording sessions"

    if not args.yes:
        confirm = input(f"⚠️ Are you sure you want to permanently DELETE {target_text} from device memory? [y/N]: ").strip()
        if confirm.lower() not in ["y", "yes"]:
            print("Operation cancelled.")
            return 0

    device, _ = _connect(args, f"delete {target_text}")
    if device is None:
        return 1

    if not device_helpers.erase_supported(device):
        print(f"⚠️ {device_helpers.ERASE_REFUSED}")
        device.close()
        return 1

    engine = serial_engine.make_engine(device, background_reader=True)
    try:
        ok = engine.clear_memory(session_id=session_id, debug=getattr(args, "verbose", 0))
    except KeyboardInterrupt:
        print("\nOperation interrupted by user.")
        return 130
    finally:
        engine.close()

    _report_erase(ok, target_text)
    if not ok and engine.single_erase_unsupported is True:
        print("   The device did not accept erasing a single recording (T-074). "
              "'fiedle400 clear' without -s erases all of them.")
    return 0 if ok else 1


def command_set_time(args) -> int:
    """Handler for 'set-time': synchronize device RTC to timestamp or current system time."""
    if hasattr(args, "timestamp") and args.timestamp:
        try:
            target_date_time = datetime.fromisoformat(args.timestamp.replace(" ", "T"))
        except ValueError:
            print(f"❌ Error: Invalid timestamp format '{args.timestamp}'. Expected 'YYYY-MM-DD HH:MM:SS'.")
            return 1
    else:
        target_date_time = datetime.now()

    timestamp_text = target_date_time.strftime("%Y-%m-%d %H:%M:%S")
    device, _ = _connect(args, "set Real-Time Clock (RTC)")
    if device is None:
        return 1

    engine = serial_engine.make_engine(device, background_reader=True)
    if _protocol_b_unsupported(engine, "Setting the clock is not supported for the PO-250 (protocol B)."):
        return 1
    try:
        print(f"Sending Set-RTC command (0x83) for timestamp: {timestamp_text}...")
        confirmed = engine.set_rtc_time(target_date_time, debug=getattr(args, "verbose", 0))
    except KeyboardInterrupt:
        print("\nSet RTC interrupted by user. The clock may or may not have been set.")
        return 130
    finally:
        engine.close()

    if not confirmed:
        print("❌ The device did not confirm the new time (no F3 reply), so the clock may not be set.")
        return 1
    print("Received device ACK: Real-Time Clock synchronized!")
    print(f"✅ Successfully set PO-400 device clock to: {timestamp_text}")
    return 0


def command_set_id(args) -> int:
    """Handler for 'set-id': validate and write the 7-character PO-400 Device ID."""
    try:
        validated_id = protocol.validate_device_id(args.device_id)
    except ValueError as error:
        print(f"❌ {error}")
        return 1

    device, _ = _connect(args, "set Device ID")
    if device is None:
        return 1

    engine = serial_engine.make_engine(device, background_reader=True)
    if _protocol_b_unsupported(engine, "Setting the Device ID is not supported for the PO-250 (protocol B)."):
        return 1
    try:
        print(f"Sending Set Device ID command (0x8F 0x03) for ID: {validated_id!r}...")
        confirmed_id = engine.set_device_id(validated_id, debug=getattr(args, "verbose", 0))
    except KeyboardInterrupt:
        print("\nSet Device ID interrupted by user.")
        return 130
    except (NotImplementedError, RuntimeError, ValueError) as error:
        print(f"❌ {error}")
        return 1
    finally:
        engine.close()

    config.set_device_id(confirmed_id)
    print(f"✅ Successfully set PO-400 Device ID to: {confirmed_id}")
    return 0


def _run_backend_checks(backend: str, device_path_arg: str | None, verbose: int = 0) -> list:
    """Run read-only selftest checks against one backend. Returns (label, ok, detail) tuples."""
    checks = []

    def check(label, probe):
        try:
            detail = probe()
        except Exception as error:
            checks.append((label, False, str(error)))
            return None
        if not detail:
            checks.append((label, False, "no data returned (device gave no usable reply)"))
            return None
        checks.append((label, True, detail))
        return detail

    if sys.platform.startswith("linux") and backend != "serial":
        def _detect():
            from fiedle400.hid_driver import find_pulsox_hid_devices
            devices = find_pulsox_hid_devices()
            if not devices:
                raise RuntimeError("no device found via sysfs")
            device_path, _, is_readable = devices[0]
            if not is_readable:
                raise RuntimeError(
                    f"{device_path} found but not readable/writable -- missing udev rule? "
                    f"Run: sudo fiedle400_setup-udev.sh"
                )
            return device_path
        check("Device detected (sysfs)", _detect)

    device = PulsoxHidDevice(device_path=device_path_arg, backend=backend)
    node_path = check("Connect", lambda: device.connect())
    if node_path is None:
        return checks

    engine = serial_engine.make_engine(device, background_reader=True)
    try:
        def _device_info():
            result = engine.read_device_info(debug=verbose)
            hardware_id = result["device_info"].hardware_id
            if getattr(engine, "protocol", None) != "cms50f37":
                return hardware_id
            if not result.get("handshake_ok"):
                return None
            return hardware_id or "handshake ok, no model string reported"
        check("Handshake + device info", _device_info)
        if getattr(engine, "protocol", None) == "cms50f37":
            print("  (i) Clock query skipped -- not supported for the PO-250 (protocol B).")
        else:
            check("Clock query answered", lambda: (engine.read_rtc_time(debug=verbose) or b"").hex(" "))
        check("Session index", lambda: f"{len(engine.list_sessions(debug=verbose))} session(s)")
    finally:
        engine.close()

    return checks


def command_selftest(args) -> int:
    """Handler for 'selftest': read-only hardware check across available backends."""
    from fiedle400 import serial_port
    from fiedle400.hid_driver import available_backends

    explicit_backend = getattr(args, "backend", None)
    device_path_arg = getattr(args, "device", None)
    verbose = getattr(args, "verbose", 0)
    if explicit_backend:
        backends = [explicit_backend]
    elif serial_port.is_serial_path(device_path_arg):
        backends = ["serial"]
    else:
        backends = available_backends()

    print(f"Running selftest on backend '{backends[0]}'...\n")
    primary_checks = _run_backend_checks(backends[0], device_path_arg, verbose=verbose)
    primary_ok = _print_selftest_results(primary_checks)

    for backend in backends[1:]:
        print(f"\nAlso probing backend '{backend}' (informational -- does not affect the result above):\n")
        _print_selftest_results(_run_backend_checks(backend, device_path_arg, verbose=verbose))

    return 0 if primary_ok else 1


def _print_selftest_results(checks) -> bool:
    all_ok = True
    for label, ok, detail in checks:
        mark = "✅" if ok else "❌"
        print(f"  {mark} {label:<28} {detail}")
        all_ok = all_ok and ok
    print()
    print("✅ All checks passed." if all_ok else "❌ Some checks failed -- see above.")
    return all_ok


def command_info(args) -> int:
    """Handler for 'info': read hardware model, firmware, and USB descriptors."""
    device, node_path = _connect(args, "read device information")
    if device is None:
        return 1

    meta = device.get_descriptor_info()
    engine = serial_engine.make_engine(device, background_reader=True)
    try:
        result = engine.read_device_info(debug=getattr(args, "verbose", 0))
        info = result["device_info"]
        active_user_id = result["active_user_id"]
        rtc_time_text = result["rtc_time_text"]
    except KeyboardInterrupt:
        print("\nOperation interrupted by user.")
        return 130
    finally:
        engine.close()

    backend_label = {"hidraw": "Linux hidraw (native)", "serial": "USB serial (115200 baud)"}.get(
        device.backend_name, "hid (cross-platform)")

    readable, writable = True, True
    if node_path.startswith("/dev/"):
        readable = os.access(node_path, os.R_OK)
        writable = os.access(node_path, os.W_OK)

    vid_hex = meta.get("vid_hex") or "unknown"
    pid_hex = meta.get("pid_hex") or "unknown"
    decoded_model, model_source = protocol.decode_usb_vid_pid(vid_hex, pid_hex)

    not_reported = "not reported by the device"
    firmware_text = (info.firmware_version if info else None) or not_reported
    serial_text = (info.serial_number if info else None) or not_reported
    device_id_text = ((info.device_id or info.user_profile) if info else None) or not_reported
    geometry_text = (info.flash_geometry if info else None) or not_reported
    model_text = (info.hardware_id if info else None) or not_reported

    print("\n==================================================")
    print("  PULOX OXIMETER DEVICE & HARDWARE INFORMATION")
    print("==================================================")
    print(f"  fiedle400 Tool Version     : {tool_version_line()}")
    print(f"  Device Path / Node     : {node_path}")
    model_lines = device_helpers.model_lines(device, info.hardware_id if info else None)
    print(f"  Detected Model         : {model_lines[0]}")
    print(f"  Active Backend         : {backend_label}")
    print(f"  Hardware Model         : {decoded_model}")
    print(f"  └─ Provenance Source   : [{model_source}]")
    print(f"  USB Vendor:Product ID  : {vid_hex}:{pid_hex}")
    print(f"  USB Product Name       : {meta.get('product') or 'N/A (Not reported in USB descriptor)'}")
    print(f"  USB Manufacturer       : {meta.get('manufacturer') or 'N/A (Not reported in USB descriptor)'}")
    if meta.get("serial_number"):
        print(f"  USB Serial Descriptor  : {meta['serial_number']}")
    if meta.get("release_number"):
        print(f"  USB Hardware Release   : {meta['release_number']}")
    if meta.get("bus_path"):
        print(f"  USB Bus / Topology     : {meta['bus_path']}")
    print(f"  Descriptor Data Source : {meta.get('metadata_source', 'N/A')}")
    print(f"  Read/Write Access      : Readable={readable}, Writable={writable}")
    print(f"  Device Model Descriptor: {model_text}")
    print(f"  Firmware Version       : {firmware_text}")
    print(f"  Serial Number          : {serial_text}")
    print(f"  Device ID              : {device_id_text}")
    print(f"  Active Session User ID : User #{active_user_id}")
    print(f"  Device Clock           : {rtc_time_text}")
    print(f"  Storage Memory Geometry: {geometry_text}")
    print("==================================================\n")
    for line in model_lines[1:]:
        print(f"⚠️ {line}\n")

    return 0


DEVICE_HELP = "Specific device path or /dev/hidraw node path (optional)."
BACKEND_HELP = ("Driver backend: 'hidraw' (default on Linux), 'hid' (default on Windows / Linux testing) or "
                "'serial' (USB-serial models; picked automatically when no HID device is found).")
VERBOSE_HELP = "Verbosity level (-v for packet logging, -vv for raw HID frames + packets)."


def _add_device_options(subparser) -> None:
    """-d, -b and -v on a subcommand, defaulting to SUPPRESS so they never overwrite root options."""
    subparser.add_argument("-d", "--device", default=argparse.SUPPRESS, help=DEVICE_HELP)
    subparser.add_argument("-b", "--backend", "--driver", dest="backend", choices=["hidraw", "hid", "serial"],
                           default=argparse.SUPPRESS, help=BACKEND_HELP)
    subparser.add_argument("-v", "--verbose", dest="verbose", action="count", default=argparse.SUPPRESS, help=VERBOSE_HELP)


def run_default_ui(args) -> int:
    """Launch the tkinter GUI, or print a concise CLI hint when unavailable."""
    from fiedle400 import console, wizard_gui
    console.announce_gui_loading()
    try:
        return wizard_gui.run_wizard_gui(args)
    except wizard_gui.GuiUnavailableError as error:
        print(f"GUI unavailable ({error}).")
        print("Run 'fiedle400 --help' for CLI subcommands (e.g. 'fiedle400 sessions', 'fiedle400 download').")
        return 1


def main(argv: list[str] | None = None):
    _configure_output_encoding()
    parser = argparse.ArgumentParser(
        prog="fiedle400",
        description="CLI tool to query device information and extract recordings from Pulox pulse oximeters.",
        epilog=f"Project page, documentation and bug reports: {PROJECT_URL}",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("-d", "--device", help=DEVICE_HELP)
    parser.add_argument("-b", "--backend", "--driver", dest="backend", choices=["hidraw", "hid", "serial"], default=None, help=BACKEND_HELP)
    parser.add_argument("-v", "--verbose", action="count", default=0, help=VERBOSE_HELP)

    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    parser_info = subparsers.add_parser("info", help="Read hardware model, firmware version, and USB descriptors.")
    parser_info.set_defaults(func=command_info)

    parser_sessions = subparsers.add_parser("sessions", help="List all stored recording sessions on device.")
    parser_sessions.set_defaults(func=command_sessions)

    parser_download = subparsers.add_parser("download", help="Download recorded sessions from device memory (defaults to ALL sessions).")
    parser_download.add_argument("-s", "--session", type=int, default=0, help="Specific session ID to download (default: 0 = download ALL sessions).")
    parser_download.add_argument("-o", "--output", help="Output file path (default: ISO/download-timestamped file in the configured working directory). Its extension (.html, .spo2, .csv, .json) picks the format.")
    parser_download.add_argument("--workdir", help="Directory for this download only (overrides FIEDLE400_WORKDIR and the stored setting; not saved). Ignored with -o.")
    parser_download.add_argument("-f", "--format", choices=list(export.EXPORT_FORMATS), default="html", help="Output format: 'html' (default: the viewer page with the data inside), 'spo2' (SpO2 Assistant / OSCAR), 'csv', or 'json'.")
    parser_download.add_argument("-t", "--timeout", type=int, default=0, help="Override maximum read duration per session in seconds (default: 0 = full session duration).")
    parser_download.add_argument("--dump", nargs="?", const="auto", help="Save diagnostic raw HID frame dump file (optional custom filename).")
    parser_download.set_defaults(func=command_download)

    parser_clear = subparsers.add_parser("clear", help="Clear/delete stored recording sessions from device flash memory.")
    parser_clear.add_argument("-s", "--session", type=int, default=0, help="Future/experimental: delete one session ID (not supported by current PO-400 Auto-mode firmware; default: 0 = delete ALL sessions).")
    parser_clear.add_argument("-y", "--yes", action="store_true", help="Bypass confirmation prompt.")
    parser_clear.set_defaults(func=command_clear)

    parser_set_time = subparsers.add_parser("set-time", help="Set device Real-Time Clock (RTC) to specified timestamp or current system time.")
    parser_set_time.add_argument("timestamp", nargs="?", help="Optional timestamp string 'YYYY-MM-DD HH:MM:SS' (defaults to current system time).")
    parser_set_time.set_defaults(func=command_set_time)

    parser_set_id = subparsers.add_parser("set-id", help="Write the 7-character Device ID to a connected PO-400.")
    parser_set_id.add_argument(
        "device_id",
        metavar="ID",
        help=f"Device ID ({protocol.DEVICE_ID_ALLOWED_DESCRIPTION}).",
    )
    parser_set_id.set_defaults(func=command_set_id)

    parser_selftest = subparsers.add_parser("selftest", help="Read-only hardware check: detection, connect, handshake, RTC, sessions.")
    parser_selftest.set_defaults(func=command_selftest)

    parser_config = subparsers.add_parser("config", help="Show or change stored settings (e.g. where recordings are saved).")
    parser_config.add_argument("--workdir", help="Set the directory new recordings are saved in.")
    parser_config.add_argument("--device-id", dest="device_id", default=None, help="Set the fallback Device ID for offline view/convert (empty string resets to 'user').")
    parser_config.add_argument(
        "--desat-drop",
        type=int,
        default=None,
        help=f"Default desaturation fall in %% ({config.DESAT_DROP_MIN}-{config.DESAT_DROP_MAX}).",
    )
    parser_config.add_argument(
        "--desat-min-time",
        type=int,
        default=None,
        help=f"Default desaturation minimum duration in s ({config.DESAT_MIN_TIME_MIN}-{config.DESAT_MIN_TIME_MAX}).",
    )
    parser_config.add_argument(
        "--desat-criteria",
        type=int,
        default=None,
        help=f"Default severe desaturation threshold in %% ({config.DESAT_CRITERIA_MIN}-{config.DESAT_CRITERIA_MAX}).",
    )
    parser_config.add_argument(
        "--pulse-drop",
        type=int,
        default=None,
        help=f"Default pulse-rate fall in bpm ({config.PULSE_DROP_MIN}-{config.PULSE_DROP_MAX}).",
    )
    parser_config.add_argument(
        "--pulse-min-time",
        type=int,
        default=None,
        help=f"Default pulse-rate minimum duration in s ({config.PULSE_MIN_TIME_MIN}-{config.PULSE_MIN_TIME_MAX}).",
    )
    parser_config.add_argument(
        "--reset-event-defaults",
        action="store_true",
        help="Reset event-detection defaults to factory values.",
    )
    parser_config.set_defaults(func=command_config)

    parser_view = subparsers.add_parser("view", help="Open a temporary HTML viewer for a recording on disk (.spo2, .csv, or .json).")
    parser_view.add_argument("file", nargs="?", help="Recording file (.spo2, .csv, or .json). Defaults to the latest in cwd, then workdir.")
    parser_view.set_defaults(func=command_view)

    parser_convert = subparsers.add_parser("convert", help="Convert a recording on disk (.spo2, .csv, or .json) to a standalone HTML report.")
    parser_convert.add_argument("file", nargs="?", help="Recording file (.spo2, .csv, or .json). Defaults to the latest in cwd, then workdir.")
    parser_convert.add_argument("-o", "--output", help="Where to write the HTML report (default: <recording>.html next to the recording).")
    parser_convert.set_defaults(func=command_convert)

    for subparser in [parser_info, parser_sessions, parser_download, parser_clear, parser_set_time, parser_set_id, parser_selftest]:
        _add_device_options(subparser)

    args = parser.parse_args(argv)
    handler = args.func if args.command else run_default_ui
    exit_code = run_guarded(handler, args)
    sys.exit(exit_code)


def run_guarded(handler, args) -> int:
    """Run a command handler, turning unexpected errors into a short message and exit code.

    Set FIEDLE400_DEBUG=1 to get the full traceback instead.
    """
    try:
        return handler(args)
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
    except ConnectionError as error:
        print(f"❌ {error}", file=sys.stderr)
        return 1
    except Exception as error:
        if config.getenv("FIEDLE400_DEBUG"):
            raise
        print(f"❌ fiedle400 {__version__}: unexpected error: {type(error).__name__}: {error}", file=sys.stderr)
        print("   Re-run with FIEDLE400_DEBUG=1 for the full traceback.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    main()
