"""Default web browser resolution and temporary HTML viewer launching."""

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any

_LINUX_DESKTOP_DIRECTORIES = (
    os.path.expanduser("~/.local/share/applications"),
    "/usr/share/applications",
    "/var/lib/snapd/desktop/applications",
)

_WINDOWS_FILE_PLACEHOLDERS = ("%1", "%L", "%l")

VIEWER_PAGE_SECONDS = 5  # how long the browser gets to read the temp page before it is removed
XDG_SETTINGS_TIMEOUT_SECONDS = 5


def _resolve_linux_browser_argv(path: str):
    """Resolve the real default web browser on Linux via `xdg-settings`.

    `xdg-open <file>.html` reads the text/html MIME association, which can drift
    independently from `xdg-settings default-web-browser` (e.g., to Thunderbird).
    Returns argv to open `path`, or None so callers can fall back to `xdg-open`.
    """
    try:
        result = subprocess.run(
            ["xdg-settings", "get", "default-web-browser"],
            capture_output=True, text=True, timeout=XDG_SETTINGS_TIMEOUT_SECONDS,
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
    """Parse a desktop entry's `Exec=` value into argv opening `path`, or None."""
    try:
        tokens = shlex.split(exec_value)
    except ValueError:
        return None  # unbalanced quotes: let the caller fall back to xdg-open
    parts = [token for token in tokens if not (len(token) == 2 and token[0] == "%")]
    return parts + [path] if parts else None


def _resolve_windows_browser_argv(path: str):
    """Resolve the real default web browser on Windows via the `http` URL association.

    Avoids `os.startfile` failures when `.html` has no file-extension association
    even though a default web browser is registered (T-064).
    """
    try:
        import winreg as _winreg
    except ImportError:
        return None
    winreg: Any = _winreg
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


def _windows_command_argv(command: str, path: str):
    """Parse a Windows registry `shell\\open\\command` string into argv opening `path`."""
    try:
        parts = shlex.split(command, posix=False)
    except ValueError:
        return None
    if not parts:
        return None
    # posix=False preserves backslashes for Windows paths but keeps surrounding quotes.
    parts = [part[1:-1] if len(part) >= 2 and part[0] == part[-1] == '"' else part for part in parts]
    argv, placed = [], False
    for part in parts:
        for placeholder in _WINDOWS_FILE_PLACEHOLDERS:
            if placeholder in part:
                part = part.replace(placeholder, path)
                placed = True
        argv.append(part)
    return argv if placed else argv + [path]


def open_in_viewer(path: str) -> bool:
    """Open `path` in the system default web browser. Never raises."""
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


def viewer_temporary_directory(saved_path: str) -> str:
    """Return the directory beside `saved_path` for temporary HTML viewer files.

    Reuses the recording's own folder so confined snap/flatpak browsers (with
    isolated `/tmp` and restricted dot-directories) can read the generated page.
    """
    directory = os.path.dirname(os.path.abspath(saved_path))
    return directory or os.getcwd()


def open_spo2_viewer(
    records: list,
    saved_path: str,
    device_id: str | None = None,
    event_parameters: dict[str, int] | None = None,
) -> None:
    """Build a temporary HTML viewer page for `records`, open it, and delete it afterward."""
    from fiedle400.viewer import spo2_viewer
    html = spo2_viewer.build_viewer_html(
        records,
        device_id=device_id,
        event_parameters=event_parameters,
    )
    viewer_directory = viewer_temporary_directory(saved_path)
    os.makedirs(viewer_directory, exist_ok=True)
    temporary_file_descriptor, temporary_path = tempfile.mkstemp(suffix=".html", dir=viewer_directory)
    os.close(temporary_file_descriptor)
    try:
        with open(temporary_path, "w", encoding="utf-8") as html_file:
            html_file.write(html)
        if open_in_viewer(temporary_path):
            time.sleep(VIEWER_PAGE_SECONDS)
        else:
            print(f"   Could not open a viewer; the data is still at: {saved_path}")
    finally:
        try:
            os.remove(temporary_path)
        except OSError:
            pass
