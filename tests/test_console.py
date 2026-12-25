"""Mock tests for Windows owned-console detachment (fiedle400.console), runnable on any OS."""

import io
import os
import types
import unittest

from fiedle400 import console


class _FakeTtyStream:
    def isatty(self):
        return True

    def write(self, _text):
        raise OSError(6, "The handle is invalid")

    def flush(self):
        raise OSError(6, "The handle is invalid")


class FakeKernel32:
    """Stands in for kernel32 with a given console owner process count."""

    def __init__(self, processes=1, hwnd=0x1234):
        self.processes = processes
        self.hwnd = hwnd
        self.calls = []

    def GetConsoleProcessList(self, pids, size):
        return self.processes

    def GetConsoleWindow(self):
        return self.hwnd

    def FreeConsole(self):
        self.calls.append(("free",))
        return 1


class FakeUser32:
    """Stands in for user32 to record ShowWindow calls."""

    def __init__(self, log):
        self.log = log

    def ShowWindow(self, hwnd, command):
        self.log.append(("show", hwnd, command))
        return 1


def _fake_non_tty_streams():
    return types.SimpleNamespace(stdin=io.StringIO(), stdout=io.StringIO(), stderr=io.StringIO())


class TestDetachOwnedConsoleForGui(unittest.TestCase):
    def test_noop_off_windows(self):
        kernel = FakeKernel32()
        self.assertFalse(
            console.detach_owned_console_for_gui(
                kernel32=kernel, platform="linux", streams=_fake_non_tty_streams()
            )
        )
        self.assertEqual(kernel.calls, [])

    def test_owned_console_calls_free_console(self):
        kernel = FakeKernel32(processes=1)
        self.assertTrue(
            console.detach_owned_console_for_gui(
                kernel32=kernel, platform="win32", frozen=False, streams=_fake_non_tty_streams()
            )
        )
        self.assertEqual(kernel.calls, [("free",)])

    def test_frozen_onefile_counts_bootloader_as_owner(self):
        kernel = FakeKernel32(processes=2)
        self.assertTrue(
            console.detach_owned_console_for_gui(
                kernel32=kernel, platform="win32", frozen=True, streams=_fake_non_tty_streams()
            )
        )
        self.assertEqual(kernel.calls, [("free",)])

        non_frozen = FakeKernel32(processes=2)
        self.assertFalse(
            console.detach_owned_console_for_gui(
                kernel32=non_frozen, platform="win32", frozen=False, streams=_fake_non_tty_streams()
            )
        )
        self.assertEqual(non_frozen.calls, [])

    def test_shared_console_is_left_alone(self):
        kernel = FakeKernel32(processes=3)
        self.assertFalse(
            console.detach_owned_console_for_gui(
                kernel32=kernel, platform="win32", frozen=True, streams=_fake_non_tty_streams()
            )
        )
        self.assertEqual(kernel.calls, [])

    def test_api_failure_is_silent(self):
        kernel = FakeKernel32()
        kernel.FreeConsole = lambda: 0
        self.assertFalse(
            console.detach_owned_console_for_gui(
                kernel32=kernel, platform="win32", frozen=False, streams=_fake_non_tty_streams()
            )
        )

        def boom(*args):
            raise OSError("no console")

        second_kernel = FakeKernel32()
        second_kernel.FreeConsole = boom
        self.assertFalse(
            console.detach_owned_console_for_gui(
                kernel32=second_kernel, platform="win32", frozen=False, streams=_fake_non_tty_streams()
            )
        )

    def test_hides_console_window_before_free_console(self):
        kernel = FakeKernel32(processes=2, hwnd=0xCAFE)
        user32 = FakeUser32(kernel.calls)
        self.assertTrue(
            console.detach_owned_console_for_gui(
                kernel32=kernel,
                user32=user32,
                platform="win32",
                frozen=True,
                streams=_fake_non_tty_streams(),
            )
        )
        self.assertEqual(kernel.calls, [("show", 0xCAFE, console.SW_HIDE), ("free",)])

    def test_shared_console_does_not_hide_window(self):
        kernel = FakeKernel32(processes=3, hwnd=0xCAFE)
        user32 = FakeUser32(kernel.calls)
        self.assertFalse(
            console.detach_owned_console_for_gui(
                kernel32=kernel,
                user32=user32,
                platform="win32",
                frozen=True,
                streams=_fake_non_tty_streams(),
            )
        )
        self.assertEqual(kernel.calls, [])

    def test_redirects_detached_tty_streams_to_devnull_and_keeps_redirected_files(self):
        file_stderr = io.StringIO()
        streams = types.SimpleNamespace(
            stdin=_FakeTtyStream(),
            stdout=_FakeTtyStream(),
            stderr=file_stderr,
        )
        kernel = FakeKernel32(processes=1)
        try:
            self.assertTrue(
                console.detach_owned_console_for_gui(
                    kernel32=kernel, platform="win32", frozen=False, streams=streams
                )
            )
            self.assertEqual(streams.stdin.name, os.devnull)
            self.assertEqual(streams.stdout.name, os.devnull)
            self.assertIs(streams.stderr, file_stderr)
            streams.stdout.write("Session #1 download complete\n")
            streams.stdout.flush()
        finally:
            for stream in (streams.stdin, streams.stdout):
                if hasattr(stream, "close"):
                    stream.close()

    def test_announce_gui_loading_only_writes_to_owned_windows_console(self):
        owned_streams = _fake_non_tty_streams()
        self.assertTrue(
            console.announce_gui_loading(
                kernel32=FakeKernel32(processes=2),
                platform="win32",
                frozen=True,
                streams=owned_streams,
            )
        )
        self.assertEqual(owned_streams.stdout.getvalue(), "Loading fiedle400...\n")

        shared_streams = _fake_non_tty_streams()
        self.assertFalse(
            console.announce_gui_loading(
                kernel32=FakeKernel32(processes=3),
                platform="win32",
                frozen=True,
                streams=shared_streams,
            )
        )
        self.assertEqual(shared_streams.stdout.getvalue(), "")

        linux_streams = _fake_non_tty_streams()
        self.assertFalse(
            console.announce_gui_loading(
                kernel32=FakeKernel32(processes=1),
                platform="linux",
                frozen=False,
                streams=linux_streams,
            )
        )
        self.assertEqual(linux_streams.stdout.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
