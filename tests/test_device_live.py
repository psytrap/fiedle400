"""Physical Hardware Integration Tests for Pulsox PO-400 USB HID Device.

This test suite executes end-to-end communication tests directly against
a connected physical PO-400 device.

The suite is opt-in: it only runs when FIEDLE400_LIVE=1 is set, so the default
`python3 -m unittest discover` run is pure mocks and its result does not depend
on whether (or in what state) a device happens to be attached. With
FIEDLE400_LIVE=1 and no reachable device, the suite fails loudly instead of
silently skipping.

    FIEDLE400_LIVE=1 python3 -m unittest tests.test_device_live -v

Platform coverage: tests 01 and 02 exercise Linux sysfs and the hidraw backend
and are skipped elsewhere with a reason naming the platform. Test 01b gives the
same detection coverage through hid.enumerate(), the path Windows and macOS use;
test 03 drives the 'hid' backend everywhere. Tests 04-06 are platform-neutral.
Off Linux the 'hid' module is the only way to reach the device, so a missing
'hid' fails there instead of skipping.
"""

import os
import sys
import tempfile
import time
import unittest

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

from fiedle400 import config
from fiedle400.hid_driver import (
    PulsoxHidDevice,
    find_pulsox_hid_devices,
)
from fiedle400.serial_engine import SerialDeviceEngine

IS_LINUX = sys.platform.startswith("linux")
LINUX_ONLY_REASON = f"Linux-only (sysfs / hidraw); not applicable on {sys.platform}."
VENDOR_ID, PRODUCT_ID = 0x28E9, 0x028A


def import_hid_or_skip(test: unittest.TestCase):
    """Import the 'hid' module. Missing is a skip on Linux (hidraw covers it) but a failure elsewhere."""
    try:
        import hid
        return hid
    except ImportError:
        if IS_LINUX:
            test.skipTest("The 'hid' library is not installed (optional on Linux, where hidraw is used).")
        test.fail(f"The 'hid' library is required on {sys.platform}: pip install hidapi")


def is_device_connected() -> bool:
    """Checks if a physical Pulsox PO-400 device is connected and readable."""
    try:
        devices = find_pulsox_hid_devices()
        if devices and devices[0][2]:  # device_path, uevent, is_readable
            return True
    except Exception:
        pass

    try:
        import hid
        matched = hid.enumerate(0x28E9, 0x028A)
        if matched:
            return True
    except Exception:
        pass

    return False


def wait_for_hidraw_reattach(timeout: float = 5.0, interval: float = 0.02) -> bool:
    """Waits for the kernel hidraw node to come back after a libusb-backed open.

    The libusb build of the 'hid' module detaches the kernel usbhid driver while
    it holds the device, which makes /dev/hidraw* vanish for the duration. The
    node reappears a few tens of milliseconds after close, once udev has
    re-applied its rules. Without this barrier a fast-following hidraw test sees
    the missing node and fails with a misleading PermissionError.

    Returns True once a readable node is back, False if the timeout elapsed.
    Off Linux there is no hidraw node and no kernel-driver detach (Windows uses
    the native HID API), so there is nothing to wait for and it returns True.
    """
    if not sys.platform.startswith("linux"):
        return True
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            devices = find_pulsox_hid_devices()
            if devices and devices[0][2]:  # device_path, uevent, is_readable
                return True
        except Exception:
            pass
        time.sleep(interval)
    return False


LIVE_ENABLED = config.getenv("FIEDLE400_LIVE") == "1"  # PO400_LIVE still works
LOCK_PATH = os.path.join(tempfile.gettempdir(), "fiedle400-live-tests.lock")
LOCK_TIMEOUT_SECONDS = 120.0


def acquire_device_lock(path: str = LOCK_PATH, timeout: float = LOCK_TIMEOUT_SECONDS):
    """Serialises live-device test runs across processes.

    Two test processes opening the oximeter at once collide (and the libusb
    backend even makes /dev/hidraw* vanish for the other one), producing
    failures that are not real. Returns the open lock file, or None where
    fcntl is unavailable. Raises TimeoutError if another run holds the lock.
    """
    if fcntl is None:
        return None
    file = open(path, "w")
    deadline = time.monotonic() + timeout
    while True:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return file
        except BlockingIOError as error:
            if time.monotonic() >= deadline:
                file.close()
                raise TimeoutError(f"Another live-device test run still holds {path} after {timeout:.0f}s.") from error
            time.sleep(0.1)


@unittest.skipUnless(LIVE_ENABLED, "Hardware tests are opt-in: set FIEDLE400_LIVE=1 with a PO-400 attached.")
class TestLiveDevice(unittest.TestCase):
    """End-to-end hardware tests against real Pulsox PO-400 device."""

    @classmethod
    def setUpClass(cls):
        cls._lock = acquire_device_lock()
        # Detect at run time (not import time), right before the tests use the device.
        if not is_device_connected():
            cls._release_lock()
            raise AssertionError(
                "FIEDLE400_LIVE=1 but no readable Pulsox PO-400 was found "
                "(check the USB cable, power, and the udev rules in README.md)."
            )

    @classmethod
    def tearDownClass(cls):
        cls._release_lock()

    @classmethod
    def _release_lock(cls):
        lock = getattr(cls, "_lock", None)
        if lock is not None:
            lock.close()  # closing the file releases the flock
            cls._lock = None

    @unittest.skipUnless(IS_LINUX, LINUX_ONLY_REASON)
    def test_01_device_detection(self):
        """Verifies that find_pulsox_hid_devices discovers the connected hardware."""
        devices = find_pulsox_hid_devices()
        self.assertTrue(len(devices) >= 1, "Expected at least one PO-400 device detected via sysfs.")
        device_path, uevent_text, is_readable = devices[0]
        self.assertTrue(device_path.startswith("/dev/hidraw"))
        self.assertTrue(is_readable, f"Device node {device_path} is not readable/writable by current user.")
        self.assertIn("000028E9", uevent_text.upper())
        self.assertIn("0000028A", uevent_text.upper())

    def test_01b_hid_enumeration(self):
        """Verifies the device is visible through hid.enumerate(), the detection path off Linux."""
        hid = import_hid_or_skip(self)
        matched = hid.enumerate(VENDOR_ID, PRODUCT_ID)
        self.assertTrue(matched, f"hid.enumerate(0x{VENDOR_ID:04X}, 0x{PRODUCT_ID:04X}) returned no interfaces.")
        first = matched[0]
        self.assertEqual(first.get("vendor_id"), VENDOR_ID, f"enumerate entry: {first!r}")
        self.assertEqual(first.get("product_id"), PRODUCT_ID, f"enumerate entry: {first!r}")
        self.assertTrue(first.get("path"), f"enumerate entry has no path: {first!r}")

    @unittest.skipUnless(IS_LINUX, LINUX_ONLY_REASON)
    def test_02_hidraw_backend_connection_and_descriptors(self):
        """Verifies connection and descriptor extraction using native Linux hidraw."""
        device = PulsoxHidDevice(backend="hidraw")
        node_path = device.connect()
        try:
            self.assertTrue(device.is_connected())
            self.assertEqual(device.backend_name, "hidraw")
            self.assertTrue(node_path.startswith("/dev/hidraw"))

            meta = device.get_descriptor_info()
            self.assertEqual(meta["vid_hex"], "28E9")
            self.assertEqual(meta["pid_hex"], "028A")
            self.assertIn("Linux sysfs", meta["metadata_source"])
        finally:
            device.close()
        self.assertFalse(device.is_connected())

    def test_03_hid_backend_connection_and_descriptors(self):
        """Verifies connection and descriptor extraction using cross-platform import hid."""
        import_hid_or_skip(self)

        device = PulsoxHidDevice(backend="hid")
        device.connect()
        try:
            self.assertTrue(device.is_connected())
            self.assertEqual(device.backend_name, "hid")

            meta = device.get_descriptor_info()
            self.assertEqual(meta["vid_hex"], "28E9")
            self.assertEqual(meta["pid_hex"], "028A")
            self.assertIn("import hid", meta["metadata_source"])
        finally:
            device.close()
            # Linux/libusb only: do not leak the detached-kernel-driver state into later hidraw tests.
            self.assertTrue(
                wait_for_hidraw_reattach(),
                "Kernel hidraw node did not reappear after closing the libusb-backed handle.",
            )
        self.assertFalse(device.is_connected())

    def test_04_handshake_and_device_info(self):
        """Verifies hardware handshake and reads device info descriptors from firmware."""
        device = PulsoxHidDevice()
        device.connect()
        try:
            engine = SerialDeviceEngine(device)
            result = engine.read_device_info(debug=0)

            self.assertIn("device_info", result, f"read_device_info result: {result!r}")
            self.assertIn("active_user_id", result, f"read_device_info result: {result!r}")
            self.assertIn("rtc_time_text", result, f"read_device_info result: {result!r}")

            info = result["device_info"]
            self.assertEqual(result["active_user_id"], 1, f"read_device_info result: {result!r}")
            # This device never answers the firmware/geometry queries (0xAD, 9E 40 04
            # give a bare ACK) -- T4/T7 (RELEASE_PLAN.md 3d) made that honest instead of
            # printing a hard-coded fallback, so flash_geometry is correctly None here,
            # not the string an unpatched decoder used to invent. hardware_id ('50F') and
            # user_profile ARE genuinely reported and should stay populated.
            self.assertIsNone(info.flash_geometry, f"device_info: {info!r}")
            self.assertEqual(info.hardware_id, "50F", f"device_info: {info!r}")
            self.assertEqual(info.user_profile, "user", f"device_info: {info!r}")
            self.assertNotEqual(result["rtc_time_text"], "N/A", f"read_device_info result: {result!r}")
        finally:
            device.close()

    def test_05_rtc_clock_read(self):
        """The clock query gets the 8-byte 0xF2 reply seen in every recording (PROTOCOL.md §3.3).

        If this fails because the bytes differ, the device does report its clock after
        all: record the exchange and update PROTOCOL.md before decoding anything.
        """
        device = PulsoxHidDevice()
        device.connect()
        try:
            engine = SerialDeviceEngine(device)
            reply = engine.read_rtc_time(debug=0)
            self.assertIsNotNone(reply, "No reply to the clock query.")
            self.assertEqual(reply, bytes.fromhex("f200000207000c07"), reply.hex(" "))
        finally:
            device.close()

    def test_06_list_stored_sessions(self):
        """Verifies scanning flash memory index table for stored recording sessions."""
        device = PulsoxHidDevice()
        device.connect()
        try:
            engine = SerialDeviceEngine(device)
            sessions = engine.list_sessions(debug=0)
            self.assertIsInstance(sessions, list)
            for session in sessions:
                self.assertGreaterEqual(session.session_id, 1, f"session: {session!r}")
                self.assertGreaterEqual(session.record_count, 0, f"session: {session!r}")
                self.assertGreaterEqual(session.stored_duration_seconds, 0, f"session: {session!r}")
        finally:
            device.close()


if __name__ == "__main__":
    unittest.main()
