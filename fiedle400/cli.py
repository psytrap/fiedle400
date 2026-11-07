"""Pulsox PO-400 Command-Line Interface (CLI).

Commands:
  info     - Read hardware model, firmware version, and USB descriptors.
  sessions - List all stored recording sessions on device.
  download - Extract recorded sessions from device and save them (HTML viewer by default).
  view     - Open the HTML viewer for a recording already on disk.
"""

import argparse
import codecs
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from typing import List, Optional

try:
    import readline  # noqa: F401  (side effect) Enable terminal arrow keys, line editing, and history in input()
except ImportError:
    pass

from fiedle400 import __version__, config, console, export, protocol, serial_engine
from fiedle400.hid_driver import PulsoxHidDevice

ANSI_ESCAPE_RE = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')

PROJECT_URL = "https://github.com/psytrap/fiedle400"

# ASCII stand-ins for the symbols this CLI prints, used only on consoles whose
# encoding cannot represent them (see _configure_output_encoding).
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
    """Keep output printable on consoles with a legacy codepage.

    Windows consoles default to a single-byte codepage -- cp1252 or cp850 on a
    German install -- which cannot encode the box-drawing characters and symbols
    used throughout this CLI. Writing one raises UnicodeEncodeError and aborts
    the command mid-output; it even kills run_guarded's own error message, whose
    first character is one of them.

    Rather than forcing UTF-8 (which would emit mojibake on exactly those
    consoles) or deleting the symbols (which would degrade every terminal that
    renders them correctly), install an error handler so each character survives
    where the encoding supports it and falls back to ASCII only where it does not.
    """
    codecs.register_error(_ENCODING_ERROR_HANDLER, _ascii_fallback_error_handler)
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue  # Not a TextIOWrapper (redirected, wrapped, or Python < 3.7)
        try:
            reconfigure(errors=_ENCODING_ERROR_HANDLER)
        except (ValueError, OSError, AttributeError):
            pass  # Best effort: a stream we cannot reconfigure is left as it was


def tool_version_line() -> str:
    """Tool version plus the runtime it runs on, for reports users paste into bug reports."""
    build = "standalone binary" if getattr(sys, "frozen", False) else f"Python {platform.python_version()}"
    return f"{__version__} ({build}, {platform.system()} {platform.release()}, {platform.machine()})"


_LINUX_DESKTOP_DIRECTORIES = (
    os.path.expanduser("~/.local/share/applications"),
    "/usr/share/applications",
    "/var/lib/snapd/desktop/applications",
)


def _resolve_linux_browser_argv(path: str):
    """Resolves the real default *web browser* on Linux via `xdg-settings`
    and returns the argv to open `path` with it, or None if that fails for
    any reason (caller falls back to plain `xdg-open`).

    `xdg-open <file>.html` consults the text/html MIME association
    (`xdg-mime query default text/html`), which is a separate setting from
    "default browser" (`xdg-settings default-web-browser`, used for http/https
    links) and can drift from it independently -- e.g. a file manager's
    "Open With... Always use this" on one .html file rewrites only the MIME
    association, not the browser setting. On a system where that drifted to
    a mail client (observed: Thunderbird, which does not even declare
    text/html in its own .desktop file -- something else set it), plain
    `xdg-open` on the generated viewer silently opened a mail compose window
    instead of a browser. Asking for the browser specifically sidesteps that
    class of drift regardless of what text/html currently points to.
    """
    try:
        result = subprocess.run(
            ["xdg-settings", "get", "default-web-browser"],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    desktop_file = result.stdout.strip()
    if not desktop_file:
        return None

    for directory in _LINUX_DESKTOP_DIRECTORIES:
        full_path = os.path.join(directory, desktop_file)
        if not os.path.isfile(full_path):
            continue
        try:
            with open(full_path, encoding="utf-8") as entry_file:
                for line in entry_file:
                    if not line.startswith("Exec="):
                        continue
                    argv = _desktop_exec_argv(line[len("Exec="):], path)
                    if argv:
                        return argv
        except OSError:
            continue
    return None


def _desktop_exec_argv(exec_value: str, path: str):
    """The argv a desktop entry's `Exec=` value runs to open `path`, or None.

    The value is split with shell quoting rules (the desktop-entry spec's own
    quoting is a subset), so a quoted program path with spaces stays one
    argument (T-111). Field codes (%u, %f, %U, %F, ...) are exactly two
    characters starting with '%'; they are dropped, keeping any other fixed
    arguments the entry specifies, and `path` goes last.
    """
    try:
        tokens = shlex.split(exec_value)
    except ValueError:
        return None  # unbalanced quotes: let the caller fall back to xdg-open
    parts = [token for token in tokens if not (len(token) == 2 and token[0] == "%")]
    return parts + [path] if parts else None


def _resolve_windows_browser_argv(path: str):
    """Resolves the real default *web browser* on Windows via the registry
    (the user's `http` URL-association choice) and returns the argv to open
    `path` with it, or None if that fails for any reason (caller falls back
    to `os.startfile`).

    `os.startfile`/`ShellExecute` opens `path` through its *file-extension*
    association (`.html` -> some ProgId), which is a separate setting from
    "default browser" (`http`'s URL association, used for web links) and can
    be missing even when a default browser is perfectly well configured --
    observed live on a real Windows 8.1 machine (T-064): `assoc .html`
    reported no association at all, so every `os.startfile(...)` on a
    generated viewer page failed outright, even though a browser was
    installed and usable. Asking for the browser specifically (mirrors
    _resolve_linux_browser_argv's same reasoning on Linux) sidesteps that.
    """
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice",
        ) as key:
            prog_id, _ = winreg.QueryValueEx(key, "ProgId")
    except OSError:
        return None
    if not prog_id:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{prog_id}\\shell\\open\\command") as key:
            command, _ = winreg.QueryValueEx(key, "")
    except OSError:
        return None
    if not command:
        return None
    return _windows_command_argv(command, path)


_WINDOWS_FILE_PLACEHOLDERS = ("%1", "%L", "%l")


def _windows_command_argv(command: str, path: str):
    """The argv a registry `shell\\open\\command` value runs to open `path`, or None.

    The file goes wherever the command names it: `%1` or `%L` (long path), also
    inside a token such as `-url=%1` (T-111). A command with no placeholder gets
    the file appended, as Windows itself does, instead of starting the browser
    with no file.
    """
    try:
        parts = shlex.split(command, posix=False)
    except ValueError:
        return None
    if not parts:
        return None
    # posix=False preserves backslashes (needed for Windows paths) but leaves the
    # quote characters themselves in each token, so strip a matching pair by hand.
    parts = [part[1:-1] if len(part) >= 2 and part[0] == part[-1] == '"' else part for part in parts]
    argv, placed = [], False
    for part in parts:
        for placeholder in _WINDOWS_FILE_PLACEHOLDERS:
            if placeholder in part:
                part = part.replace(placeholder, path)
                placed = True
        argv.append(part)
    return argv if placed else argv + [path]


def _open_in_viewer(path: str) -> bool:
    """Open a file in the system's default viewer. Returns False if that did not work.

    Uses what each OS already ships: `open` (macOS) and, on Linux and
    Windows, the real default *browser* resolved explicitly when possible
    (see _resolve_linux_browser_argv / _resolve_windows_browser_argv), each
    falling back to that platform's generic opener (`xdg-open`, `os.startfile`)
    if resolution fails. Never raises, so a missing viewer cannot lose a download.
    """
    try:
        if sys.platform.startswith("win"):
            browser_argv = _resolve_windows_browser_argv(path)
            if browser_argv:
                try:
                    subprocess.Popen(browser_argv, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except OSError:
                    pass  # fall through to os.startfile below
            os.startfile(path)  # type: ignore[attr-defined]
            return True
        if sys.platform != "darwin":
            browser_argv = _resolve_linux_browser_argv(path)
            if browser_argv:
                try:
                    subprocess.Popen(browser_argv, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except OSError:
                    pass  # fall through to plain xdg-open below
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        if shutil.which(opener) is None:
            return False
        subprocess.Popen([opener, path], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def _viewer_temporary_directory(saved_path: str) -> str:
    """Where the HTML viewer's disposable temp file gets written: the same
    folder as `saved_path`, the .spo2 file just saved there.

    Reusing that folder, rather than a dedicated one, sidesteps two real
    constraints found live against an actual snap Firefox install (not
    assumed): a strictly-confined snap/flatpak browser gets its own
    isolated, private /tmp via its mount namespace, so a file written to
    the host's /tmp (tempfile.mkstemp()'s default) is invisible to it even
    though opening it reports success ("File not found" every time); and
    a snap's "home" interface grants the rest of $HOME but typically
    excludes hidden dot-directories, so e.g. ~/.config/fiedle400/... got
    "Access to the file was denied" too. The save folder is wherever the
    user already chose to keep their data -- not a system path, not
    hidden -- so it was never going to hit either problem; using it
    instead of inventing a new directory also means one less place for
    files to accumulate.

    `saved_path` with no directory component (a bare filename, saved
    relative to the cwd) resolves to the current directory explicitly,
    not an empty string.

    The filename inside this directory is still a random
    tempfile.mkstemp() name, not a fixed one -- only the directory
    changed. Platform note: the file is still *removed* the same way on
    every platform (a short sleep, then os.remove in a try/except) -- but
    that removal is not equally reliable everywhere. Linux lets a file be
    unlinked while another process still has it open (the browser keeps
    reading via its existing handle); Windows generally does not, unless
    the browser explicitly opened the file with share-delete access. So on
    a slow Windows machine where the browser is still loading past the
    sleep window, cleanup can silently fail (already handled -- the
    try/except just leaves the file) rather than always succeeding the
    way it does on Linux. An occasional leftover file sitting right next
    to the user's own recording is a minor cost, not a bug to chase.
    """
    directory = os.path.dirname(os.path.abspath(saved_path))
    return directory or os.getcwd()


VIEWER_PAGE_SECONDS = 5  # how long the browser gets to read the temp page before it is removed


def _open_spo2_viewer(records: list, saved_path: str) -> None:
    """Builds the HTML viewer for `records`, opens it, and cleans up the
    generated temp file afterward (T-005) -- the browser is given
    VIEWER_PAGE_SECONDS to read the file before it's removed (2 s until T-111,
    too short for a browser that starts cold); `saved_path` is the
    already-saved .spo2 file this falls back to pointing at if opening the
    viewer fails. See _viewer_temporary_directory for why the file goes where it does.
    """
    from fiedle400 import spo2_viewer
    html = spo2_viewer.build_viewer_html(records)
    viewer_directory = _viewer_temporary_directory(saved_path)
    os.makedirs(viewer_directory, exist_ok=True)
    temporary_file_descriptor, temporary_path = tempfile.mkstemp(suffix=".html", dir=viewer_directory)
    os.close(temporary_file_descriptor)
    try:
        with open(temporary_path, "w", encoding="utf-8") as html_file:
            html_file.write(html)
        if _open_in_viewer(temporary_path):
            time.sleep(VIEWER_PAGE_SECONDS)  # let the browser read the file before it's removed
        else:
            print(f"   Could not open a viewer; the data is still at: {saved_path}")
    finally:
        try:
            os.remove(temporary_path)
        except OSError:
            pass


def clean_input(prompt: str = "") -> str:
    """Wrapper around built-in input() that strips ANSI escape sequences and non-printable control chars."""
    raw = input(prompt)
    cleaned = ANSI_ESCAPE_RE.sub("", raw)
    cleaned = "".join(char for char in cleaned if char.isprintable() or char in " \t")
    return cleaned.strip()


def _connect(args, purpose: str):
    """Opens the device named by -d/-b (or the first one found) for a command handler.

    Prints what it is doing and returns (device, node_path), or (None, None) after
    printing why the connection failed.
    """
    print(f"Connecting to Pulsox PO-400 to {purpose}...")
    try:
        device = PulsoxHidDevice(device_path=getattr(args, "device", None), backend=getattr(args, "backend", None))
        node_path = device.connect()
    except Exception as error:
        print(f"Error connecting: {error}")
        return None, None
    print(f"Connected to {node_path}!")
    return device, node_path


def command_config(args) -> int:
    """Handler for 'config': show or change stored settings."""
    if args.workdir:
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
        return 0

    print(f"Settings file : {config.config_path()}")
    current = config.get_workdir()
    if current:
        print(f"Working dir   : {current}")
    else:
        print(f"Working dir   : (not set; would offer {config.default_workdir()})")
    return 0


def command_view(args) -> int:
    """Handler for 'view': show a recording on disk in the HTML viewer (T-013).

    Default: open the viewer without leaving a file behind (same path as the
    wizard's .spo2 option). With --convert: write <recording>.html (or -o)
    next to the recording, open nothing.
    """
    from fiedle400 import recording, spo2_viewer
    if args.output and not args.convert:
        print("❌ -o/--output needs --convert (view alone leaves no file behind).")
        return 1
    filepath = args.file
    if not filepath:
        search = [os.getcwd()]
        workdir = config.get_workdir()
        if workdir and os.path.abspath(workdir) != search[0]:
            search.append(workdir)
        filepath = next(filter(None, (recording.find_latest_session_file(directory) for directory in search)), None)
        if not filepath:
            print(f"❌ No recording (.spo2, .csv, .json) found in: {', '.join(search)}")
            return 1
    try:
        _, records = recording.load_session_file(filepath)
    except (OSError, ValueError) as error:
        print(f"❌ Cannot read {filepath}: {error}")
        return 1
    if args.convert:
        html_path = os.path.abspath(args.output or os.path.splitext(filepath)[0] + ".html")
        page = spo2_viewer.build_viewer_html(records)  # before the old page is opened (T-115 #5)
        try:
            with open(html_path, "w", encoding="utf-8") as html_file:
                html_file.write(page)
        except OSError as error:
            print(f"❌ Cannot write {html_path}: {error}")
            return 1
        print(f"✅ Viewer page for {len(records):,} records of {filepath}: {html_path}")
        return 0
    print(f"Opening {len(records):,} records of {filepath} in the viewer...")
    _open_spo2_viewer(records, filepath)
    return 0


def _protocol_b_unsupported(engine, message: str) -> bool:
    """True (after closing `engine`) when it speaks protocol B (the PO-250): the one place that
    decides what protocol B does not support, so 'detect', 'read-time' and 'set-time' all refuse
    it the same way and all exit 1 (T-110 #8)."""
    if getattr(engine, "protocol", None) != "cms50f37":
        return False
    print(message)
    engine.close()
    return True


def command_detect(args) -> int:
    """Handler for 'detect' subcommand to run live Serial Packet Detector & Decoder."""
    device, _ = _connect(args, "listen for live readings")
    if device is None:
        return 1

    engine = serial_engine.make_engine(device, background_reader=True)
    if _protocol_b_unsupported(
            engine, "Live mode is not supported for the PO-250 (protocol B); use 'sessions' and 'download'."):
        return 1
    print("==================================================")
    print(f"  PO-400 SERIAL PACKET DETECTOR & DECODER ENGINE  (fiedle400 v{__version__})")
    print("==================================================")
    print("Listening for HID report packets... (Press Ctrl+C to stop)\n")

    count = 0
    try:
        while True:
            events = engine.read_packets()
            for event in events:
                count += 1
                spo2_text = f"{event.spo2}%" if event.spo2 else "N/A"
                heart_rate_text = f"{event.heart_rate} bpm" if event.heart_rate else "N/A"
                print(f"[{count:04d}] Type={event.packet_type:<15} | SpO2={spo2_text:<6} | HR={heart_rate_text:<8} | Status={event.status_text}")
            time.sleep(0.01)
    except KeyboardInterrupt:
        print("\nPacket detector stopped by user.")
    finally:
        engine.close()

    return 0


def _probe_out_alert(records: List[dict]) -> Optional[str]:
    """Builds a one-time alert message if any record carries the storage-path
    finger-out sentinel (flags == "probe-out"), the exact signal RELEASE_PLAN.md
    T1 fixed but has never been confirmed against real hardware -- synthetic
    frames only so far. Returns None if no such record is present.

    Deliberately checks for the literal string "probe-out" only, not any
    status string containing it (e.g. legacy "probe-out,searching,low-perfusion"
    combos), since that legacy flag-byte path is separately already verified
    on real hardware (T1's table entry) and this alert is specifically about
    the previously-unverified sentinel path.
    """
    hits = sum(1 for record in records if record.get("flags") == "probe-out")
    if not hits:
        return None
    return (
        "\n" + "=" * 70 + "\n"
        "FINGER-OUT (PROBE-OUT) DETECTED IN DOWNLOADED DATA\n"
        + "=" * 70 + "\n"
        f"{hits} of {len(records)} record(s) show a finger-out reading via the "
        "storage-path sentinel (SpO2 127 / pulse 255). This specific code path "
        "(RELEASE_PLAN.md T1) has never been confirmed against real hardware "
        "before -- please open a bug report at "
        f"{PROJECT_URL}/issues with this download's "
        "saved file attached, so this can finally be verified.\n"
        + "=" * 70
    )


def _export_records_to_file(
    records: List[dict],
    output_filename: Optional[str] = None,
    format: str = "spo2",
    output_directory: Optional[str] = None,
) -> str:
    """Helper to save extracted records as HTML viewer page, .SpO2, CSV, or JSON."""
    return export.export_records(
        records, output_filename=output_filename, format=format, output_directory=output_directory
    )


def command_download(args):
    """Handler for 'download' subcommand using SerialDeviceEngine."""
    download_all = args.all or args.session == 0
    verbose_level = getattr(args, "verbose", 0)

    # Validate an explicit --workdir / FIEDLE400_WORKDIR before touching the device,
    # so a typo fails in a second rather than after a long download.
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
    # Filled session by session, so Ctrl+C keeps the sessions already finished (T-111).
    total_records = []
    interrupted = False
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
    except KeyboardInterrupt:
        interrupted = True
        print("\nDownload interrupted by user.")
    finally:
        engine.close()

    if interrupted and not total_records:
        print("Nothing was saved: no session had finished downloading.")
        return 1
    if not interrupted:
        print(f"\nDownload complete. Total records collected across all sessions: {len(total_records)}")
    if not total_records:
        print("❌ No recording data was received from the device, so nothing was saved. "
              "Check that a recording is stored (fiedle400 sessions) and that the device is connected and awake.")
        return 1
    # Precedence: -o, then --workdir, then FIEDLE400_WORKDIR, then the stored
    # setting (prompting once on a first interactive run), then the cwd.
    target_directory = None if args.output else (override_directory or config.resolve_workdir())
    saved_path = _export_records_to_file(
        total_records, args.output, args.format.lower(), output_directory=target_directory
    )
    if interrupted:
        print(f"⚠️ Saved the {len(total_records):,} records of the sessions finished before the "
              f"interruption to: {saved_path}")
        return 1
    print(f"✅ Saved all session recordings to: {saved_path}")
    # The alert asks PO-400 owners to confirm its storage sentinel; a PO-250's "no reading"
    # samples are a different, documented code (PROTOCOL_B.md), so it does not apply there.
    alert = _probe_out_alert(total_records) if getattr(engine, "protocol", None) != "cms50f37" else None
    if alert:
        print(alert)
    if dump_path:
        print(f"🔍 Saved diagnostic raw HID frame dump to: {os.path.abspath(dump_path)}")
    return 0





def command_sessions(args):
    """Handler for 'sessions' subcommand to query session index table using SerialDeviceEngine."""
    device, _ = _connect(args, "query recorded session index")
    if device is None:
        return 1

    engine = serial_engine.make_engine(device, background_reader=True)
    try:
        sessions = engine.list_sessions(debug=getattr(args, "verbose", 0))
    except KeyboardInterrupt:
        print("\nSession query interrupted by user.")
        return 1
    finally:
        engine.close()


    print("\n==================================================")
    print(f"  PULSOX PO-400 STORED RECORDING SESSIONS  (fiedle400 v{__version__})")
    print("==================================================")

    if not sessions:
        print("No stored recording sessions found in device memory.")
        print("(Note: To record a session, set Record=ON in PO-400 menu while measuring).")
    else:
        print(f"{'Session ID':<12} | {'User':<6} | {'Records':<10} | {'Duration':<12} | {'Timestamp':<20}")
        print("-" * 73)
        for session in sessions:
            timestamp_text = session.timestamp.strftime("%Y-%m-%d %H:%M:%S") if session.timestamp else "N/A"
            mode = "  (Manual mode)" if session.manual else ""
            print(f"{session.session_id:<12} | {session.user_id:<6} | {session.record_count:<10} | {session.duration_text:<12} | {timestamp_text:<20}{mode}")
        print(f"\nTotal sessions found: {len(sessions)}")

    return 0


def command_clear(args):
    """Handler for 'clear' subcommand to delete stored recording sessions."""
    session_id = args.session
    target_text = f"Session #{session_id}" if session_id > 0 else "ALL stored recording sessions"
    
    if not args.yes:
        confirm = clean_input(f"⚠️ Are you sure you want to permanently DELETE {target_text} from device memory? [y/N]: ")
        if confirm.lower() not in ["y", "yes"]:
            print("Operation cancelled.")
            return 0

    device, _ = _connect(args, f"delete {target_text}")
    if device is None:
        return 1

    if not _erase_supported(device):
        print(f"⚠️ {ERASE_REFUSED}")
        device.close()
        return 1

    engine = serial_engine.make_engine(device, background_reader=True)
    try:
        ok = engine.clear_memory(session_id=session_id, debug=getattr(args, "verbose", 0))
    except KeyboardInterrupt:
        print("\nOperation interrupted by user.")
        return 1
    finally:
        engine.close()

    _report_erase(ok, target_text)
    if not ok and engine.single_erase_unsupported is True:
        print("   The device did not accept erasing a single recording (T-074). "
              "'fiedle400 clear' without -s erases all of them.")
    return 0 if ok else 1


ERASE_USB_ID = ("28E9", "028A")  # the PO-400, the only device erase was ever tested on


def _erase_supported(device) -> bool:
    """Erase is only sent to the PO-400's USB ID (T-101: other models are download-only).

    Fails closed (T-111): a device whose USB ID cannot be read is not erased. Both HID
    drivers always report a VID/PID (the PO-400's when the descriptor read fails), so a
    real PO-400 is not refused by this.
    """
    if getattr(device, "backend_name", None) == "serial":
        return False
    try:
        meta = device.get_descriptor_info()
        vid, pid = meta.get("vid_hex"), meta.get("pid_hex")
    except Exception:
        return False
    if not isinstance(vid, str) or not isinstance(pid, str):
        return False
    return (vid.upper(), pid.upper()) == ERASE_USB_ID


ERASE_REFUSED = ("Erase is only enabled for the PO-400 (USB 28E9:028A). This device is "
                 "download-only in fiedle400; erase its recordings on the device itself.")


def _model_lines(device, model_string) -> List[str]:
    """What T-104 shows about the connected device: model, transport, and a request for
    the `info` output when the model is not one fiedle400 was tested with."""
    try:
        meta = device.get_descriptor_info()
    except Exception:
        meta = {}
    vid, pid = meta.get("vid_hex"), meta.get("pid_hex")
    vid = vid if isinstance(vid, str) and vid else "?"
    pid = pid if isinstance(pid, str) and pid else "?"
    transport = "USB serial" if getattr(device, "backend_name", None) == "serial" else "USB HID"
    wire = getattr(device, "protocol", "po400")
    wire = wire if isinstance(wire, str) else "po400"
    lines = [f"{protocol.describe_model(model_string, wire)}  ({transport}, {vid}:{pid})"]
    if not protocol.is_known_model(model_string, wire):
        lines.append("This model has not been tested with fiedle400 yet. Downloading should work but is "
                     f"unconfirmed; please send the output of 'fiedle400 info' to {PROJECT_URL}/issues")
    return lines


def _report_erase(ok, what: str = "the recordings") -> None:
    """Says whether the erase worked; clear_memory lists the recordings again to find out."""
    if ok:
        print(f"✅ Erased {what} from the device.")
    else:
        print(f"⚠️ {what[:1].upper() + what[1:]} still listed on the device after the erase.")


def command_read_time(args):
    """Handler for 'read-time': sends the clock query and shows the device's reply.

    The PO-400 has answered with the same 8 bytes in every recording (PROTOCOL.md §3.3),
    so the reply is shown raw instead of being decoded into a time.
    """
    device, _ = _connect(args, "read its clock")
    if device is None:
        return 1

    engine = serial_engine.make_engine(device, background_reader=True)
    if _protocol_b_unsupported(
            engine, "\n🕒 Device clock: not read; the PO-250 (protocol B) has no clock query in fiedle400."):
        return 1
    try:
        reply = engine.read_rtc_time(debug=getattr(args, "verbose", 0))

        if reply:
            print("\n🕒 Device clock: not reported by the device.")
            print(f"   The PO-400 answers the clock query with the same bytes every time: {reply.hex(' ')}")
            print("   Session start times come from the session header instead; use 'set-time' to set the clock.")
        else:
            print("\n🕒 Device clock: no reply to the clock query.")

    except KeyboardInterrupt:
        print("\nRead RTC interrupted by user.")
        return 1
    finally:
        engine.close()
    return 0


def command_set_time(args):
    """Handler for 'set-time' subcommand to set device RTC timestamp using SerialDeviceEngine."""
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
    if getattr(engine, "protocol", None) == "cms50f37":
        engine.set_rtc_time(target_date_time)  # prints its own refusal, sends nothing (T-105)
        engine.close()
        return 1
    try:
        print(f"Sending Set-RTC command (0x83) for timestamp: {timestamp_text}...")
        confirmed = engine.set_rtc_time(target_date_time, debug=getattr(args, "verbose", 0))
    except KeyboardInterrupt:
        print("\nSet RTC interrupted by user. The clock may or may not have been set.")
        return 1
    finally:
        engine.close()

    if not confirmed:
        print("❌ The device did not confirm the new time (no F3 reply), so the clock may not be set.")
        return 1
    print("Received device ACK: Real-Time Clock synchronized!")
    print(f"✅ Successfully set PO-400 device clock to: {timestamp_text}")
    print(f"   Command format: python3 -m fiedle400.cli set-time \"{timestamp_text}\"")
    return 0


def _run_backend_checks(backend: str, device_path_arg: Optional[str]) -> list:
    """Runs the selftest check set against one backend. Returns a (label, ok, detail) list."""
    checks = []  # (label, ok, detail)

    def check(label, probe):
        # A falsy/None result is treated as a failure, not just an exception:
        # a backend that silently gets a bare ACK instead of real data (seen on
        # this Linux machine's libusb-backed 'hid' install -- RELEASE_PLAN.md
        # notes) raises nothing, so "no exception" alone would wrongly show a
        # green check for data that never actually arrived.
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

    if sys.platform.startswith("linux"):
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
            result = engine.read_device_info(debug=0)
            hardware_id = result["device_info"].hardware_id
            if getattr(engine, "protocol", None) != "cms50f37":
                return hardware_id
            # The PO-250's own model string is unknown (PROTOCOL_B.md); a device that answers
            # the hello but sends no model string is not a handshake failure (T-110 #2).
            if not result.get("handshake_ok"):
                return None
            return hardware_id or "handshake ok, no model string reported"
        check("Handshake + device info", _device_info)
        if getattr(engine, "protocol", None) == "cms50f37":
            print("  (i) Clock query skipped -- not supported for the PO-250 (protocol B).")
        else:
            check("Clock query answered", lambda: (engine.read_rtc_time(debug=0) or b"").hex(" "))
        check("Session index", lambda: f"{len(engine.list_sessions(debug=0))} session(s)")
    finally:
        engine.close()

    return checks


def command_selftest(args) -> int:
    """Handler for 'selftest': a quick, read-only hardware check with no env var needed.

    Running this subcommand IS the explicit signal that a hardware check is wanted --
    unlike the FIEDLE400_LIVE-gated unittest suite (tests/test_device_live.py), which
    must stay silent by default so `python -m unittest discover` is deterministic
    whether or not a device happens to be plugged in. This command exists so a
    deliberate, one-off real-hardware check does not need that incantation.

    Strictly read-only: detection, connect, handshake, RTC read, session listing.
    No data is written to the device and no session is downloaded.

    When no `-b/--backend` is given, every backend this platform can attempt
    (`hid_driver.available_backends()`) is checked in one run -- no need to
    re-invoke this command once per backend to see the full picture. Only the
    primary backend's result decides the exit code: a known-flaky secondary
    backend (e.g. RELEASE_PLAN.md T8) is shown, not hidden, but does not turn
    an otherwise-healthy device into a reported failure.
    """
    from fiedle400.hid_driver import available_backends

    explicit_backend = getattr(args, "backend", None)
    device_path_arg = getattr(args, "device", None)
    backends = [explicit_backend] if explicit_backend else available_backends()

    print(f"Running selftest on backend '{backends[0]}'...\n")
    primary_checks = _run_backend_checks(backends[0], device_path_arg)
    primary_ok = _print_selftest_results(primary_checks)

    for backend in backends[1:]:
        print(f"\nAlso probing backend '{backend}' (informational -- does not affect the result above):\n")
        _print_selftest_results(_run_backend_checks(backend, device_path_arg))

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


def command_info(args):
    """Handler for 'info' subcommand to read hardware and firmware information."""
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
        return 1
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
    profile_text = (info.user_profile if info else None) or not_reported
    geometry_text = (info.flash_geometry if info else None) or not_reported
    model_text = (info.hardware_id if info else None) or not_reported

    print("\n==================================================")
    print("  PULOX OXIMETER DEVICE & HARDWARE INFORMATION")
    print("==================================================")
    print(f"  fiedle400 Tool Version     : {tool_version_line()}")
    print(f"  Device Path / Node     : {node_path}")
    model_lines = _model_lines(device, info.hardware_id if info else None)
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
    print(f"  User Profile String    : {profile_text}")
    print(f"  Active Session User ID : User #{active_user_id}")
    print(f"  Device Clock           : {rtc_time_text}")
    print(f"  Storage Memory Geometry: {geometry_text}")
    print("==================================================\n")
    for line in model_lines[1:]:
        print(f"⚠️ {line}\n")

    return 0


def parse_session_selection(selection_text: str, available_sessions: List[protocol.SessionInfo]) -> List[protocol.SessionInfo]:
    """Parses user input into an ordered, deduplicated list of SessionInfo objects.
    
    Supports:
      - 'a', 'all': returns all available sessions
      - '1': single session ID
      - '1,3,4': comma-separated IDs
      - '1-3': inclusive range of session IDs
      - combinations: '1-3, 5, 7-8'
    """
    raw = ANSI_ESCAPE_RE.sub("", selection_text)
    raw = "".join(char for char in raw if char.isprintable() or char in " \t").strip().lower()
    if not raw:
        raise ValueError("No session selected.")

    if raw in ("a", "all"):
        if not available_sessions:
            raise ValueError("No sessions available to download.")
        return list(available_sessions)

    session_map = {session.session_id: session for session in available_sessions}
    selected_ids = []

    parts = [item.strip() for item in raw.split(",") if item.strip()]
    for part in parts:
        if "-" in part:
            bounds = [bound.strip() for bound in part.split("-", 1)]
            if not bounds[0].isdigit() or not bounds[1].isdigit():
                raise ValueError(f"Invalid range syntax: '{part}'")
            start_id, end_id = int(bounds[0]), int(bounds[1])
            if start_id > end_id:
                raise ValueError(f"Range start cannot exceed range end: '{part}'")
            for session_id in range(start_id, end_id + 1):
                if session_id not in session_map:
                    raise ValueError(f"Session #{session_id} does not exist.")
                if session_id not in selected_ids:
                    selected_ids.append(session_id)
        else:
            if not part.isdigit():
                raise ValueError(f"Invalid session number or syntax: '{part}'")
            session_id = int(part)
            if session_id not in session_map:
                raise ValueError(f"Session #{session_id} does not exist.")
            if session_id not in selected_ids:
                selected_ids.append(session_id)

    if not selected_ids:
        raise ValueError("No valid sessions selected.")

    # Oldest first, whatever order they were typed in ("3,1"): the sessions are joined into one
    # file, and a .SpO2 file can only run forward in time (T-115 #3).
    picked = [session_map[session_id] for session_id in selected_ids]
    return sorted(picked, key=lambda session: (session.timestamp is None, session.timestamp or datetime.min))


def generate_iso_filename(selected_sessions: List[protocol.SessionInfo], extension: str = "spo2") -> str:
    """Generates a uniform filename with ISO start and end datetimes.
    
    Format: fiedle400_{start_iso}_{end_iso}.{ext}
    e.g.: fiedle400_2026-09-06T100516_2026-09-06T105028.spo2
    """
    now = datetime.now()
    valid_starts = [session.timestamp for session in selected_sessions if session.timestamp]
    start_date_time = min(valid_starts) if valid_starts else now

    valid_ends = [
        (session.timestamp + timedelta(seconds=session.duration_seconds))
        for session in selected_sessions if session.timestamp
    ]
    if valid_ends:
        end_date_time = max(valid_ends)
    else:
        total_seconds = sum(session.duration_seconds for session in selected_sessions)
        end_date_time = start_date_time + timedelta(seconds=max(total_seconds, 60))

    start_iso = start_date_time.strftime("%Y-%m-%dT%H%M%S")
    end_iso = end_date_time.strftime("%Y-%m-%dT%H%M%S")
    clean_extension = extension.lower().lstrip(".")
    return f"fiedle400_{start_iso}_{end_iso}.{clean_extension}"


def get_next_available_filename(filepath: str, max_attempts: int = 10000) -> str:
    """Generate next available filename by appending a counter suffix (_1, _2, etc.) that does not yet exist on disk."""
    if not os.path.exists(filepath):
        return filepath
    base, extension = os.path.splitext(filepath)
    match = re.search(r"^(.*)_(\d+)$", base)
    if match:
        prefix = match.group(1)
        index = int(match.group(2)) + 1
    else:
        prefix = base
        index = 1

    for _ in range(max_attempts):
        candidate = f"{prefix}_{index}{extension}"
        if not os.path.exists(candidate):
            return candidate
        index += 1

    return f"{prefix}_{index}{extension}"


def _wizard_output_directory(override_directory: Optional[str]) -> str:
    """Folder the wizard saves into, with the same precedence as `download` (T-111):
    FIEDLE400_WORKDIR, then the stored setting (asked once on a first interactive run),
    then the current directory."""
    return override_directory or config.resolve_workdir()


def _wizard_save_path(filename: str, directory: str) -> str:
    """A typed file name relative to the wizard's save folder; an absolute or ~ path
    stays as typed."""
    expanded = os.path.expanduser(filename)
    if os.path.isabs(expanded) or not directory:
        return expanded
    return os.path.join(directory, expanded)


def _saved_format(saved_path: str, chosen_format: str) -> str:
    """The format export_records actually wrote: a recognised extension on the typed
    name wins over the format picked from the menu (T-111)."""
    extension = os.path.splitext(saved_path)[1].lower().lstrip(".")
    return extension if extension in export.EXPORT_FORMATS else chosen_format


def _offer_erase_after_download(engine, selected_sessions, sessions, verbose_level) -> bool:
    """The wizard's erase offer after a saved download.

    The default stays [Y/n] in every case (psytrap, 2026-11-05). The device only erases
    all recordings at once (T-074), so after a download of only some recordings, or one
    with warnings, the prompt first says what the erase would lose (T-111). Returns True
    when the erase was sent.
    """
    missing = len(sessions) - len(selected_sessions)
    warnings = len(engine.download_warnings or [])
    if missing:
        print(f"\n[!] {missing} of the {len(sessions)} recordings on the device were not downloaded.")
    if warnings:
        print(f"\n[!] {warnings} warning(s) were raised during the download; some data may be missing.")
    if missing or warnings:
        print("[!] Erasing deletes ALL recordings on the device, including those.")
    erase_input = clean_input("\nErase recordings from device flash? [Y/n]: ").lower()
    erase = erase_input in ("", "y", "yes")
    if erase:
        _report_erase(engine.clear_memory(0, debug=verbose_level))
    else:
        print("Flash recordings preserved.")
    return erase


def run_interactive_wizard(args) -> int:
    """Interactive text-based wizard prompt when fiedle400 is run without subcommands.

    Connects and reads the device once; the session index is read again only after an
    erase changed it (T-111).
    """
    device_path = getattr(args, "device", None)
    backend = getattr(args, "backend", None)
    verbose_level = getattr(args, "verbose", 0)

    # Validate FIEDLE400_WORKDIR before touching the device, as `download` does.
    try:
        override_directory = config.explicit_workdir(None)
    except config.WorkdirError as error:
        print(f"❌ {error}")
        return 1
    output_directory = None

    print("\n============================================================")
    print("          PULOX PO-400 INTERACTIVE USER INTERFACE")
    print(f"          fiedle400 v{__version__}".rstrip())
    print(f"          {PROJECT_URL}")
    print("============================================================")

    print("\nConnecting to device...")
    try:
        device = PulsoxHidDevice(device_path=device_path, backend=backend)
        node_path = device.connect()
        print(f"[✓] Connected to {node_path}")
    except Exception as error:
        print(f"[✗] Error connecting to device: {error}")
        return 1

    engine = serial_engine.make_engine(device, background_reader=True)
    try:
        # 1. Hardware handshake & active user (each engine speaks its own protocol's hello)
        active_user_id = engine.unlock_handshake(debug=verbose_level)
        print(f"[✓] Hardware Handshake    : ACK (User #{active_user_id})")

        # 2. Device info (model, firmware, serial)
        device_info_result = engine.read_device_info(debug=verbose_level)
        info = device_info_result.get("device_info", protocol.DeviceInfo())
        rtc_text = device_info_result.get("rtc_time_text", "N/A")

        not_reported = "not reported by the device"
        model_text = info.hardware_id or not_reported
        firmware_text = info.firmware_version or not_reported
        serial_text = info.serial_number or not_reported
        profile_text = info.user_profile or not_reported

        model_lines = _model_lines(device, info.hardware_id)
        can_erase = _erase_supported(device)
        print(f"[✓] Detected Model        : {model_lines[0]}")
        for line in model_lines[1:]:
            print(f"[!] {line}")
        print(f"[✓] Device Descriptor     : {model_text}")
        print(f"[✓] Firmware Version      : {firmware_text} | Serial: {serial_text}")
        print(f"[✓] Device Clock (RTC)    : {rtc_text}")
        print(f"[✓] User Profile String   : {profile_text}")

        sessions = None  # None: (re)read the session index at the top of the menu loop
        while True:
            # 3. Flash session discovery
            if sessions is None:
                print("\nScanning flash memory for recorded sessions...")
                sessions = engine.list_sessions(debug=verbose_level)

            if not sessions:
                print("No recorded sessions found in flash memory.")
                print("\n------------------------------------------------------------")
                print("Actions:")
                print("  [C]   Clear / format device flash memory")
                print("  [Q]   Quit")
                print("------------------------------------------------------------")
                action = clean_input("Select action [c, q]: ").lower()
                if action in ("c", "clear") and not can_erase:
                    print(f"[!] {ERASE_REFUSED}")
                elif action in ("c", "clear"):
                    confirm = clean_input("⚠️ Are you sure you want to format device flash memory? [y/N]: ").lower()
                    if confirm in ("y", "yes"):
                        _report_erase(engine.clear_memory(0, debug=verbose_level))
                print("Goodbye!")
                return 0

            print(f"\nFound {len(sessions)} recorded session(s):")
            for session in sessions:
                timestamp_text = session.timestamp.strftime("%Y-%m-%d %H:%M:%S") if session.timestamp else "N/A"
                mode = "  (Manual mode)" if session.manual else ""
                print(f"  [{session.session_id}] {timestamp_text}  |  Duration: {session.duration_text} ({session.record_count:,} records){mode}")

            print("\n------------------------------------------------------------")
            print("Actions:")
            print("  [W]   Download Wizard (all sessions, save, erase device) [Default]")
            print("  [#]   Download session(s) — e.g. single (1), list (1,3,4), or range (1-3)")
            print("  [A]   Download all sessions (a or all)")
            print("  [C]   Clear / erase device flash memory")
            print("  [Q]   Quit")
            print("------------------------------------------------------------\n")

            choice = clean_input(">>> Select action [default: W]: ")
            if not choice or choice.lower() in ("w", "wizard"):
                confirm_wizard = clean_input("\nStart Download Wizard to download all sessions? [Y/n]: ").lower()
                if confirm_wizard not in ("", "y", "yes"):
                    print("Download Wizard cancelled.")
                    continue
                selected_sessions = sessions
            elif choice.lower() in ("a", "all"):
                selected_sessions = sessions
            elif choice.lower() in ("q", "quit", "exit"):
                print("Goodbye!")
                return 0
            elif choice.lower() in ("c", "clear") and not can_erase:
                print(f"[!] {ERASE_REFUSED}")
                continue
            elif choice.lower() in ("c", "clear"):
                confirm = clean_input("⚠️ Are you sure you want to permanently DELETE ALL recordings from device memory? [y/N]: ").lower()
                if confirm in ("y", "yes"):
                    _report_erase(engine.clear_memory(0, debug=verbose_level))
                    sessions = None
                return_answer = clean_input("\nReturn to main menu? [y/N]: ").lower()
                if return_answer in ("y", "yes"):
                    continue
                print("Goodbye!")
                return 0
            elif choice.isalpha():
                print(f"[!] Unknown action: '{choice}'. Valid actions: [W] Wizard, [A] All, [C] Clear, [Q] Quit, or session number(s).")
                continue
            else:
                try:
                    selected_sessions = parse_session_selection(choice, sessions)
                except ValueError as value_error:
                    print(f"[!] {value_error}")
                    continue

            print("\nOutput format:")
            print("  [1]   html (default) -- chart and report page, opens in any browser")
            print("  [2]   spo2 -- for SpO2 Assistant and OSCAR")
            print("  [3]   csv")
            print("  [4]   json")
            _format_map = {"": "html", "1": "html", "html": "html",
                        "2": "spo2", "spo2": "spo2",
                        "3": "csv", "csv": "csv",
                        "4": "json", "json": "json"}
            format_input = clean_input("Select format [1-4; default: 1]: ").strip().lower()
            format_choice = _format_map.get(format_input)
            while format_choice is None:
                format_input = clean_input(f"[!] Unknown format '{format_input}'. Enter 1, 2, 3 or 4: ").strip().lower()
                format_choice = _format_map.get(format_input)

            if output_directory is None:
                output_directory = _wizard_output_directory(override_directory)
            default_filename = generate_iso_filename(selected_sessions, extension=format_choice)
            if output_directory:
                print(f"\nFolder: {output_directory}")
            filename_input = clean_input(f"\nSave as [default: {default_filename}]: ")
            out_filename = _wizard_save_path(filename_input or default_filename, output_directory)

            # Overwrite protection if target file already exists
            file_confirmed = True
            while os.path.exists(out_filename):
                overwrite_answer = clean_input(f"⚠️ File '{out_filename}' already exists. Overwrite? [y/N]: ").lower()
                if overwrite_answer in ("y", "yes"):
                    break
                suggested_filename = get_next_available_filename(out_filename)
                alternative_filename = clean_input(f"Save as [default: {suggested_filename}; 'q' to cancel]: ")
                if alternative_filename.lower() in ("q", "quit", "cancel"):
                    print("Download cancelled.")
                    file_confirmed = False
                    break
                out_filename = suggested_filename if not alternative_filename else _wizard_save_path(alternative_filename, output_directory)

            if not file_confirmed:
                continue

            engine.download_warnings = []
            all_records = []
            finished_sessions = 0
            interrupted = False
            try:
                for index, session in enumerate(selected_sessions, 1):
                    print(f"\nDownloading Session #{session.session_id} ({index}/{len(selected_sessions)})...")
                    records = engine.download_session(session, debug=verbose_level)
                    all_records.extend(records)
                    finished_sessions += 1
            except KeyboardInterrupt:
                interrupted = True
                print("\nDownload interrupted by user.")
                if not all_records:
                    print("Nothing was saved: no session had finished downloading.")
                    return 1

            saved_path = _export_records_to_file(all_records, out_filename, format_choice)
            if interrupted:
                # T-111: keep what finished; never offer the erase after an interrupted download.
                print(f"\n⚠️  Saved {len(all_records):,} records of the {finished_sessions} session(s) finished "
                      f"before the interruption to: {saved_path}")
                print("Flash recordings preserved.")
                return 1
            if engine.download_warnings:
                print(f"\n⚠️  Saved {len(all_records):,} records across {len(selected_sessions)} session(s) to: "
                      f"{saved_path} -- but {len(engine.download_warnings)} warning(s) were raised during "
                      f"download (see above); some data may be missing.")
            else:
                print(f"\n✅ Successfully saved {len(all_records):,} records across {len(selected_sessions)} session(s) to: {saved_path}")
            saved_format = _saved_format(saved_path, format_choice)
            if saved_format == "html":
                # T-012: the page is the saved file; opening it now is optional (default no).
                if clean_input("Open it in your browser now? [y/N]: ").lower() in ("y", "yes"):
                    if not _open_in_viewer(saved_path):
                        print(f"   Could not open a browser; the page is at: {saved_path}")
            elif saved_format == "spo2":
                if clean_input("Open it in the HTML viewer now? [y/N]: ").lower() in ("y", "yes"):
                    _open_spo2_viewer(all_records, saved_path)

            if not can_erase:
                print(f"\n[!] {ERASE_REFUSED}")
            else:
                if _offer_erase_after_download(engine, selected_sessions, sessions, verbose_level):
                    sessions = None  # the erase changed the index; read it again

            # Offer return to menu with default = NO
            result_input = clean_input("\nReturn to main menu? [y/N]: ").lower()
            if result_input in ("y", "yes"):
                continue
            print("Goodbye!")
            return 0

    except KeyboardInterrupt:
        print("\nOperation cancelled by user.")
        return 1
    finally:
        engine.close()


DEVICE_HELP = "Specific device path or /dev/hidraw node path (optional)."
BACKEND_HELP = ("Driver backend: 'hidraw' (default on Linux), 'hid' (default on Windows / Linux testing) or "
                "'serial' (USB-serial models; picked automatically when no HID device is found).")
VERBOSE_HELP = "Verbosity level (-v for packet logging, -vv for raw HID frames + packets)."


def _add_device_options(subparser, debug_alias: bool = False) -> None:
    """-d, -b and -v on a subcommand, defaulting to SUPPRESS so they never overwrite the
    main parser's value."""
    subparser.add_argument("-d", "--device", default=argparse.SUPPRESS, help=DEVICE_HELP)
    subparser.add_argument("-b", "--backend", "--driver", dest="backend", choices=["hidraw", "hid", "serial"],
                           default=argparse.SUPPRESS, help=BACKEND_HELP)
    verbose_flags = ("-v", "--verbose", "--debug") if debug_alias else ("-v", "--verbose")
    subparser.add_argument(*verbose_flags, dest="verbose", action="count", default=argparse.SUPPRESS, help=VERBOSE_HELP)


def main(argv: Optional[List[str]] = None):
    _configure_output_encoding()
    console.enlarge_owned_console()
    parser = argparse.ArgumentParser(
        prog="fiedle400",
        description="CLI tool to query device information and extract recordings from Pulsox PO-400 USB HID pulse oximeter.",
        epilog=f"Project page, documentation and bug reports: {PROJECT_URL}",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("-d", "--device", help=DEVICE_HELP)
    parser.add_argument("-b", "--backend", "--driver", dest="backend", choices=["hidraw", "hid", "serial"], default=None, help=BACKEND_HELP)
    parser.add_argument("-v", "--verbose", action="count", default=0, help=VERBOSE_HELP)
    
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    # Subcommand: info
    parser_info = subparsers.add_parser("info", help="Read hardware model, firmware version, and USB descriptors.")
    parser_info.set_defaults(func=command_info)

    # Subcommand: sessions
    parser_sessions = subparsers.add_parser("sessions", help="List all stored recording sessions on device.")
    parser_sessions.set_defaults(func=command_sessions)

    # Subcommand: download
    parser_download = subparsers.add_parser("download", help="Download recorded sessions from device memory (defaults to ALL sessions).")
    parser_download.add_argument("-s", "--session", type=int, default=0, help="Specific session ID to download (default: 0 = download ALL sessions).")
    parser_download.add_argument("-a", "--all", action="store_true", help="Download ALL stored recording sessions (default).")
    parser_download.add_argument("-o", "--output", help="Output file path (default: fiedle400_all_sessions_<timestamp>.html in the configured working directory). Its extension (.html, .spo2, .csv, .json) picks the format.")
    parser_download.add_argument("--workdir", help="Directory for this download only (overrides FIEDLE400_WORKDIR and the stored setting; not saved). Ignored with -o.")
    parser_download.add_argument("-f", "--format", choices=list(export.EXPORT_FORMATS), default="html", help="Output format: 'html' (default: the viewer page with the data inside), 'spo2' (SpO2 Assistant / OSCAR), 'csv', or 'json'.")
    parser_download.add_argument("-t", "--timeout", type=int, default=0, help="Override maximum read duration per session in seconds (default: 0 = full session duration).")
    parser_download.add_argument("--dump", nargs="?", const="auto", help="Save diagnostic raw HID frame dump file (optional custom filename).")
    parser_download.set_defaults(func=command_download)

    # Subcommand: clear
    parser_clear = subparsers.add_parser("clear", help="Clear/delete stored recording sessions from device flash memory.")
    parser_clear.add_argument("-s", "--session", type=int, default=0, help="Specific session ID to delete (default: 0 = delete ALL sessions).")
    parser_clear.add_argument("-y", "--yes", action="store_true", help="Bypass confirmation prompt.")
    parser_clear.set_defaults(func=command_clear)

    # Subcommand: read-time
    parser_read_time = subparsers.add_parser("read-time", help="Read active device Real-Time Clock (RTC) timestamp.")
    parser_read_time.set_defaults(func=command_read_time)

    # Subcommand: set-time
    parser_set_time = subparsers.add_parser("set-time", help="Set device Real-Time Clock (RTC) to specified timestamp or current system time.")
    parser_set_time.add_argument("timestamp", nargs="?", help="Optional timestamp string 'YYYY-MM-DD HH:MM:SS' (defaults to current system time).")
    parser_set_time.set_defaults(func=command_set_time)

    # Subcommand: detect
    parser_detect = subparsers.add_parser("detect", help="Run live Serial Packet Detector & Decoder on incoming USB HID stream.")
    parser_detect.set_defaults(func=command_detect)

    # Subcommand: selftest
    parser_selftest = subparsers.add_parser("selftest", help="Read-only hardware check: detection, connect, handshake, RTC, sessions. No FIEDLE400_LIVE needed -- running this command is the explicit signal. Checks every backend this platform supports unless -b picks one.")
    parser_selftest.set_defaults(func=command_selftest)

    # Subcommand: config
    parser_config = subparsers.add_parser("config", help="Show or change stored settings (e.g. where recordings are saved).")
    parser_config.add_argument("--workdir", help="Set the directory new recordings are saved in.")
    parser_config.set_defaults(func=command_config)

    # Subcommand: view
    parser_view = subparsers.add_parser("view", help="Open the HTML viewer for a recording on disk (.spo2, .csv, or .json).")
    parser_view.add_argument("file", nargs="?", help="Recording file (.spo2, .csv, or .json). Defaults to the latest in the current directory, then the working directory.")
    parser_view.add_argument("--convert", action="store_true", help="Write the viewer page as a file (<recording>.html next to the recording) and do not open a browser.")
    parser_view.add_argument("-o", "--output", help="With --convert: where to write the page (default: <recording>.html next to the recording).")
    parser_view.set_defaults(func=command_view)

    # -d/-b/-v are accepted before or after the subcommand. The subcommand copies use
    # SUPPRESS so an option given only before it is not reset to its default (T-111:
    # `fiedle400 -d /dev/hidraw3 clear -y` used to erase whichever device was found first).
    for subparser in [parser_info, parser_sessions, parser_download, parser_clear, parser_read_time, parser_set_time, parser_detect, parser_selftest]:
        _add_device_options(subparser, debug_alias=subparser is parser_download)

    args = parser.parse_args(argv)
    handler = args.func if args.command else run_interactive_wizard
    exit_code = run_guarded(handler, args)
    if exit_code != 0:
        console.pause_before_exit_if_owned()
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
        # e.g. engine.device.DeviceDisconnectedError: the device was unplugged mid-command (T-112)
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
