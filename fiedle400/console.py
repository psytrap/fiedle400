"""Windows owned-console detachment for GUI launch.

When fiedle400.exe is started from the Start Menu or by double-click, Windows gives
it a fresh console that only belongs to fiedle400. Launching the tkinter GUI
detaches from that owned console so no empty terminal window sits behind the GUI.

A console shared with cmd.exe, PowerShell or another program belongs to the user,
so it is left attached. Every failure is silent: detaching is cosmetic and must
never stop the GUI from launching.
"""

import ctypes
import sys
from ctypes import wintypes


def _load_kernel32():
    if sys.platform != "win32":
        raise RuntimeError("kernel32 is only available on Windows")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetConsoleProcessList.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
    kernel32.GetConsoleProcessList.restype = wintypes.DWORD
    kernel32.FreeConsole.argtypes = []
    kernel32.FreeConsole.restype = wintypes.BOOL
    return kernel32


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


def detach_owned_console_for_gui(
    kernel32=None,
    platform: str | None = None,
    frozen: bool | None = None,
) -> bool:
    """Detach from a console that fiedle400 owns when launching the GUI.

    Returns True when FreeConsole succeeded, False when left attached (not Windows,
    shared console, or any API failure).
    """
    platform = sys.platform if platform is None else platform
    if platform != "win32":
        return False
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    try:
        if kernel32 is None:
            kernel32 = _load_kernel32()
        if not console_is_owned(kernel32, frozen):
            return False
        return bool(kernel32.FreeConsole())
    except Exception:
        return False
