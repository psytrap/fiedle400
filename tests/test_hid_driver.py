"""Unit tests for PO-400 dual-backend HID driver (hidraw and hid)."""

import sys
import types
import unittest
from unittest import mock
from unittest.mock import MagicMock, patch

from fiedle400 import hid_driver, serial_port
from fiedle400.hid_driver import (
    HidBackend,
    LinuxHidrawBackend,
    PulsoxHidDevice,
    resolve_default_backend,
)
from fiedle400.protocol import Framing, ResponseHeader


class TestHidDriverBackends(unittest.TestCase):
    """Test suite for driver backend resolution and abstraction."""

    def test_resolve_default_backend(self):
        with patch("sys.platform", "linux"):
            self.assertEqual(resolve_default_backend(), "hidraw")

        with patch("sys.platform", "win32"):
            self.assertEqual(resolve_default_backend(), "hid")

        with patch("sys.platform", "darwin"):
            self.assertEqual(resolve_default_backend(), "hid")

    def test_pulsox_hid_device_default_linux(self):
        with patch("sys.platform", "linux"):
            device = PulsoxHidDevice(device_path="/dev/hidraw1")
            self.assertEqual(device.backend_name, "hidraw")
            self.assertIsInstance(device._backend, LinuxHidrawBackend)

    def test_pulsox_hid_device_default_windows(self):
        with patch("sys.platform", "win32"):
            device = PulsoxHidDevice()
            self.assertEqual(device.backend_name, "hid")
            self.assertIsInstance(device._backend, HidBackend)

    def test_pulsox_hid_device_explicit_hidraw_on_windows_fails(self):
        with patch("sys.platform", "win32"):
            with self.assertRaises(RuntimeError) as context:
                PulsoxHidDevice(backend="hidraw")
            self.assertIn("only supported on Linux", str(context.exception))

    def test_pulsox_hid_device_invalid_backend(self):
        with self.assertRaises(ValueError):
            PulsoxHidDevice(backend="invalid_backend")

    def test_hid_backend_missing_library(self):
        backend = HidBackend()
        with patch.dict(sys.modules, {"hid": None}):
            with self.assertRaises(RuntimeError) as context:
                backend.connect()
            self.assertIn("pip install hid", str(context.exception))

    def test_hid_backend_with_mock_cython_device(self):
        """Test with cython-hidapi style (hid.device)."""
        mock_hid = MagicMock(spec=["device", "enumerate"])
        mock_device_instance = MagicMock()
        mock_hid.device.return_value = mock_device_instance
        mock_hid.enumerate.return_value = [{"path": b"\\\\?\\hid#vid_28e9&pid_028a"}]

        with patch.dict(sys.modules, {"hid": mock_hid}):
            backend = HidBackend()
            connected_path = backend.connect()
            self.assertEqual(connected_path, "\\\\?\\hid#vid_28e9&pid_028a")
            mock_device_instance.set_nonblocking.assert_called_once_with(1)

            # Test write_report prepends 0x00 Report ID for 64-byte payload
            payload_64 = bytes([Framing.HEADER_BYTE_0] + [0x00] * (Framing.REPORT_LENGTH - 1))
            backend.write_report(payload_64)
            mock_device_instance.write.assert_called_with(bytes([0x00]) + payload_64)

            # Test read_report
            mock_device_instance.read.return_value = [ResponseHeader.COMMAND_ACK, 0x70]
            data = backend.read_report(Framing.REPORT_LENGTH)
            self.assertEqual(data, bytes([ResponseHeader.COMMAND_ACK, 0x70]))

            # Test read_report empty
            mock_device_instance.read.return_value = []
            self.assertIsNone(backend.read_report(Framing.REPORT_LENGTH))

            # Test close
            backend.close()
            mock_device_instance.close.assert_called_once()

    def test_hid_backend_with_mock_ctypes_device(self):
        """Test with ctypes hid style (hid.Device)."""
        mock_hid = MagicMock(spec=["Device", "enumerate"])
        mock_device_instance = MagicMock()
        mock_hid.Device.return_value = mock_device_instance
        mock_hid.enumerate.return_value = [{"path": b"/dev/hidraw10"}]

        with patch.dict(sys.modules, {"hid": mock_hid}):
            backend = HidBackend()
            connected_path = backend.connect()
            self.assertEqual(connected_path, "/dev/hidraw10")
            self.assertTrue(mock_device_instance.nonblocking)

            payload_64 = bytes([Framing.HEADER_BYTE_0] + [0x00] * (Framing.REPORT_LENGTH - 1))
            backend.write_report(payload_64)
            mock_device_instance.write.assert_called_with(bytes([0x00]) + payload_64)

            backend.close()
            mock_device_instance.close.assert_called_once()

    def test_linux_hidraw_backend_descriptor_info_fails_closed_when_missing(self):
        from fiedle400.device_helpers import erase_supported

        backend = LinuxHidrawBackend(device_path="/dev/hidraw_dummy")
        meta = backend.get_descriptor_info()
        self.assertIn("manufacturer", meta)
        self.assertIn("product", meta)
        self.assertIsNone(meta["vid_hex"])
        self.assertIsNone(meta["pid_hex"])
        self.assertIsNone(meta["hid_id"])
        self.assertIn("Linux sysfs", meta["metadata_source"])
        self.assertFalse(erase_supported(backend))

    def test_hid_backend_descriptor_info_fails_closed_when_unenumerated(self):
        from fiedle400.device_helpers import erase_supported

        mock_hid = MagicMock(spec=["Device", "enumerate"])
        mock_hid.Device.return_value = MagicMock()
        mock_hid.enumerate.return_value = []

        with patch.dict(sys.modules, {"hid": mock_hid}):
            backend = HidBackend(device_path="/dev/hidraw_foreign")
            backend.connect()
            meta = backend.get_descriptor_info()
            self.assertIsNone(meta["vid_hex"])
            self.assertIsNone(meta["pid_hex"])
            self.assertIsNone(meta["hid_id"])
            self.assertFalse(erase_supported(backend))

    def test_pulsox_hid_device_descriptor_fallback_fails_closed(self):
        from fiedle400.device_helpers import erase_supported

        device = PulsoxHidDevice(backend="hid")
        device._backend = object()  # no get_descriptor_info()
        meta = device.get_descriptor_info()
        self.assertIsNone(meta["vid_hex"])
        self.assertIsNone(meta["pid_hex"])
        self.assertIsNone(meta["hid_id"])
        self.assertFalse(erase_supported(device))

    def test_hid_backend_connect_finds_explicit_device_on_second_usb_id(self):
        """P132 Bug #1: --device pointing at 0483:5751 must not stop at a 28E9:028A hit."""
        from fiedle400.device_helpers import erase_supported

        mock_hid = MagicMock(spec=["device", "enumerate"])
        mock_hid.device.return_value = MagicMock()

        def fake_enumerate(vid, pid):
            if (vid, pid) == (0x28E9, 0x028A):
                return [{"path": b"/dev/hidraw0", "vendor_id": 0x28E9, "product_id": 0x028A}]
            if (vid, pid) == (0x0483, 0x5751):
                return [{"path": b"/dev/hidraw5", "vendor_id": 0x0483, "product_id": 0x5751,
                         "product_string": "STM32 HID"}]
            return []

        mock_hid.enumerate.side_effect = fake_enumerate
        with patch.dict(sys.modules, {"hid": mock_hid}):
            backend = HidBackend(device_path="/dev/hidraw5")
            backend.connect()
            meta = backend.get_descriptor_info()
            self.assertEqual(meta["vid_hex"], "0483")
            self.assertEqual(meta["pid_hex"], "5751")
            self.assertEqual(meta["product"], "STM32 HID")
            self.assertFalse(erase_supported(backend))

    def test_hid_backend_descriptor_info(self):
        mock_hid = MagicMock(spec=["Device", "enumerate"])
        mock_device_instance = MagicMock()
        mock_hid.Device.return_value = mock_device_instance
        mock_hid.enumerate.return_value = [{
            "path": b"\\\\?\\hid#vid_28e9&pid_028a",
            "vendor_id": 0x28E9,
            "product_id": 0x028A,
            "manufacturer_string": "Contec Medical Systems",
            "product_string": "Pulse Oximeter",
            "serial_number": "50F",
            "release_number": 0x0100,
            "interface_number": 0,
        }]

        with patch.dict(sys.modules, {"hid": mock_hid}):
            backend = HidBackend()
            backend.connect()
            meta = backend.get_descriptor_info()
            self.assertEqual(meta["manufacturer"], "Contec Medical Systems")
            self.assertEqual(meta["product"], "Pulse Oximeter")
            self.assertEqual(meta["serial_number"], "50F")
            self.assertEqual(meta["release_number"], "v1.00 (BCD 0x0100)")
            self.assertEqual(meta["bus_path"], "HID Interface #0")
            self.assertEqual(meta["vid_hex"], "28E9")
            self.assertEqual(meta["pid_hex"], "028A")
            self.assertIn("import hid", meta["metadata_source"])

    def test_hid_backend_descriptor_info_empty_whitespace_not_fabricated(self):
        """Verify that whitespace or missing strings in USB descriptors return None, not fake strings."""
        mock_hid = MagicMock(spec=["Device", "enumerate"])
        mock_device_instance = MagicMock()
        mock_hid.Device.return_value = mock_device_instance
        # PO-400 actual behavior: 8 spaces in manufacturer string
        mock_hid.enumerate.return_value = [{
            "path": b"/dev/hidraw10",
            "vendor_id": 0x28E9,
            "product_id": 0x028A,
            "manufacturer_string": "        ",
            "product_string": "Pulse Oximeter",
            "serial_number": "",
            "release_number": 0x0100,
            "interface_number": 0,
        }]

        with patch.dict(sys.modules, {"hid": mock_hid}):
            backend = HidBackend()
            backend.connect()
            meta = backend.get_descriptor_info()
            self.assertIsNone(meta["manufacturer"])
            self.assertEqual(meta["product"], "Pulse Oximeter")
            self.assertIsNone(meta["serial_number"])


class Finding07HidrawPermission(unittest.TestCase):
    def test_a_readable_second_device_is_used(self):
        devices = [("/dev/hidraw0", "HID_ID=0003:000028E9:0000028A", False),
                   ("/dev/hidraw1", "HID_ID=0003:000028E9:0000028A", True)]
        with mock.patch.object(hid_driver, "find_pulsox_hid_devices", lambda: devices), \
                mock.patch.object(hid_driver.os, "open", lambda path, flags: 7):
            self.assertEqual(hid_driver.LinuxHidrawBackend().connect(), "/dev/hidraw1")

    def test_no_readable_hid_device_falls_back_to_serial(self):
        devices = [("/dev/hidraw0", "HID_ID=0003:000028E9:0000028A", False)]
        with mock.patch.object(hid_driver, "find_pulsox_hid_devices", lambda: devices), \
                mock.patch.object(hid_driver.sys, "platform", "linux"), \
                mock.patch.object(serial_port, "find_serial_candidates", lambda: [("/dev/ttyUSB0", "10C4", "EA60")]), \
                mock.patch.object(serial_port.SerialBackend, "connect", lambda self: "/dev/ttyUSB0"):
            device = hid_driver.PulsoxHidDevice()
            self.assertEqual(device.connect(), "/dev/ttyUSB0")
        self.assertEqual(device.backend_name, "serial")

    def test_the_permission_hint_stays_when_serial_finds_nothing_either(self):
        devices = [("/dev/hidraw0", "HID_ID=0003:000028E9:0000028A", False)]

        def no_oximeter(self):
            raise RuntimeError("No oximeter answered on the serial port(s) found")

        with mock.patch.object(hid_driver, "find_pulsox_hid_devices", lambda: devices), \
                mock.patch.object(hid_driver.sys, "platform", "linux"), \
                mock.patch.object(serial_port, "find_serial_candidates", lambda: [("/dev/ttyUSB0", "10C4", "EA60")]), \
                mock.patch.object(serial_port.SerialBackend, "connect", no_oximeter):
            with self.assertRaises(PermissionError):
                hid_driver.PulsoxHidDevice().connect()


class Finding08HidInfoFollowsTheChosenDevice(unittest.TestCase):
    def test_enum_info_is_the_named_device(self):
        class Dev:
            def open_path(self, path):
                self.path = path

            def set_nonblocking(self, flag):
                pass

        listed = [{"path": b"/dev/hidraw0", "vendor_id": 0x28E9, "product_id": 0x028A, "product_string": "first"},
                  {"path": b"/dev/hidraw5", "vendor_id": 0x28E9, "product_id": 0x028A, "product_string": "second"}]
        hid = types.SimpleNamespace(enumerate=lambda vid, pid: listed if vid == 0x28E9 else [], device=Dev)
        with mock.patch.dict(sys.modules, {"hid": hid}):
            backend = hid_driver.HidBackend("/dev/hidraw5")
            backend.connect()
        self.assertEqual(backend._enum_info.get("product_string"), "second")

    def test_a_named_device_not_in_the_list_gives_no_borrowed_info(self):
        class Dev:
            def open_path(self, path):
                pass

            def set_nonblocking(self, flag):
                pass

        listed = [{"path": b"/dev/hidraw0", "vendor_id": 0x0483, "product_id": 0x5751}]
        hid = types.SimpleNamespace(enumerate=lambda vid, pid: listed if vid == 0x0483 else [], device=Dev)
        with mock.patch.dict(sys.modules, {"hid": hid}):
            backend = hid_driver.HidBackend("/dev/hidraw5")
            backend.connect()
        self.assertEqual(backend._enum_info, {})


class Finding11OneBlockingRead(unittest.TestCase):
    def test_every_backend_shares_one_blocking_read(self):
        for backend in (serial_port.SerialBackend, hid_driver.LinuxHidrawBackend, hid_driver.HidBackend):
            self.assertIs(backend.read_report_blocking, serial_port.read_report_blocking, backend.__name__)


if __name__ == "__main__":
    unittest.main()
