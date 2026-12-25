"""Windows owned-console detachment for GUI launch.

When fiedle400.exe is started from the Start Menu or by double-click, Windows gives
it a fresh console that only belongs to fiedle400. Launching the tkinter GUI
detaches from that owned console so no empty terminal window sits behind the GUI.

A console shared with cmd.exe, PowerShell or another program belongs to the user,
so it is left attached. Every failure is silent: detaching is cosmetic and must
never stop the GUI from launching.
"""

import ctypes
import os
import sys
from ctypes import wintypes

SW_HIDE = 0


def _load_kernel32():
    if sys.platform != "win32":
        raise RuntimeError("kernel32 is only available on Windows")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetConsoleProcessList.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
    kernel32.GetConsoleProcessList.restype = wintypes.DWORD
    kernel32.GetConsoleWindow.argtypes = []
    kernel32.GetConsoleWindow.restype = wintypes.HWND
    kernel32.FreeConsole.argtypes = []
    kernel32.FreeConsole.restype = wintypes.BOOL
    return kernel32


def _load_user32():
    if sys.platform != "win32":
        raise RuntimeError("user32 is only available on Windows")
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    return user32


def console_is_owned(kernel32, frozen: bool) -> bool:
    """True when no other program shares this console.

    A PyInstaller one-file build runs as two processes (bootloader + Python),
    so two attached processes still means the console is ours.
    """
    pids = (wintypes.DWORD * 8)()
    count = kernel32.GetConsoleProcessList(pids, len(pids))
    if count <= 0:
        return False
    return count <= (2 if frozen else 1)


def _snapshot_tty_streams(streams) -> dict[str, bool]:
    """Record which stdio streams are attached to a console before FreeConsole()."""
    was_tty: dict[str, bool] = {}
    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(streams, name, None)
        if stream is None:
            was_tty[name] = True
            continue
        try:
            was_tty[name] = bool(stream.isatty())
        except Exception:
            was_tty[name] = True
    return was_tty


def _redirect_detached_stdio(was_tty: dict[str, bool], streams) -> None:
    """Point detached console stdio streams to os.devnull so print() never raises WinError 6."""
    for name, mode in (("stdin", "r"), ("stdout", "w"), ("stderr", "w")):
        stream = getattr(streams, name, None)
        needs_redirect = stream is None or was_tty.get(name, False)
        if not needs_redirect and stream is not None and mode == "w":
            try:
                stream.flush()
            except OSError:
                needs_redirect = True
        if needs_redirect:
            try:
                setattr(streams, name, open(os.devnull, mode, encoding="utf-8"))
            except OSError:
                pass


def announce_gui_loading(
    message: str = "Loading fiedle400...",
    kernel32=None,
    platform: str | None = None,
    frozen: bool | None = None,
    streams=None,
) -> bool:
    """Print a brief loading notice to an owned Windows console before Tk starts.

    Left silent off Windows, in shared consoles (cmd.exe/PowerShell), or on any
    error so CLI output and startup are never affected.
    """
    platform = sys.platform if platform is None else platform
    if platform != "win32":
        return False
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    target_streams = sys if streams is None else streams
    try:
        if kernel32 is None:
            kernel32 = _load_kernel32()
        if not console_is_owned(kernel32, frozen):
            return False
        stdout = getattr(target_streams, "stdout", None)
        if stdout is None:
            return False
        stdout.write(f"{message}\n")
        stdout.flush()
        return True
    except Exception:
        return False


def detach_owned_console_for_gui(
    kernel32=None,
    user32=None,
    platform: str | None = None,
    frozen: bool | None = None,
    streams=None,
) -> bool:
    """Hide and detach from a console that fiedle400 owns when launching the GUI.

    In a PyInstaller one-file build the parent bootloader stays attached to the
    console while the Python child runs, so FreeConsole() alone leaves the empty
    console window visible. Hiding the console HWND via ShowWindow(SW_HIDE) before
    FreeConsole() removes the window immediately, and redirecting detached stdio
    streams to os.devnull prevents subsequent print() calls from raising WinError 6.

    Returns True when FreeConsole succeeded, False when left attached (not Windows,
    shared console, or any API failure).
    """
    platform = sys.platform if platform is None else platform
    if platform != "win32":
        return False
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    target_streams = sys if streams is None else streams
    try:
        if kernel32 is None:
            kernel32 = _load_kernel32()
        if not console_is_owned(kernel32, frozen):
            return False
        hwnd = kernel32.GetConsoleWindow() if hasattr(kernel32, "GetConsoleWindow") else 0
        if hwnd:
            if user32 is None and sys.platform == "win32":
                user32 = _load_user32()
            if user32 is not None:
                user32.ShowWindow(hwnd, SW_HIDE)
        was_tty = _snapshot_tty_streams(target_streams)
        detached = bool(kernel32.FreeConsole())
        if detached:
            _redirect_detached_stdio(was_tty, target_streams)
        return detached
    except Exception:
        return False
