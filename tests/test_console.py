"""Mock tests for Windows owned-console detachment (fiedle400.console), runnable on any OS."""

import unittest

from fiedle400 import console


class FakeKernel32:
    """Stands in for kernel32 with a given console owner process count."""

    def __init__(self, processes=1):
        self.processes = processes
        self.calls = []

    def GetConsoleProcessList(self, pids, size):
        return self.processes

    def FreeConsole(self):
        self.calls.append(("free",))
        return 1


class TestDetachOwnedConsoleForGui(unittest.TestCase):
    def test_noop_off_windows(self):
        kernel = FakeKernel32()
        self.assertFalse(console.detach_owned_console_for_gui(kernel32=kernel, platform="linux"))
        self.assertEqual(kernel.calls, [])

    def test_owned_console_calls_free_console(self):
        kernel = FakeKernel32(processes=1)
        self.assertTrue(console.detach_owned_console_for_gui(kernel32=kernel, platform="win32", frozen=False))
        self.assertEqual(kernel.calls, [("free",)])

    def test_frozen_onefile_counts_bootloader_as_owner(self):
        kernel = FakeKernel32(processes=2)
        self.assertTrue(console.detach_owned_console_for_gui(kernel32=kernel, platform="win32", frozen=True))
        self.assertEqual(kernel.calls, [("free",)])

        non_frozen = FakeKernel32(processes=2)
        self.assertFalse(console.detach_owned_console_for_gui(kernel32=non_frozen, platform="win32", frozen=False))
        self.assertEqual(non_frozen.calls, [])

    def test_shared_console_is_left_alone(self):
        kernel = FakeKernel32(processes=3)
        self.assertFalse(console.detach_owned_console_for_gui(kernel32=kernel, platform="win32", frozen=True))
        self.assertEqual(kernel.calls, [])

    def test_api_failure_is_silent(self):
        kernel = FakeKernel32()
        kernel.FreeConsole = lambda: 0
        self.assertFalse(console.detach_owned_console_for_gui(kernel32=kernel, platform="win32", frozen=False))

        def boom(*args):
            raise OSError("no console")

        second_kernel = FakeKernel32()
        second_kernel.FreeConsole = boom
        self.assertFalse(console.detach_owned_console_for_gui(kernel32=second_kernel, platform="win32", frozen=False))


if __name__ == "__main__":
    unittest.main()
