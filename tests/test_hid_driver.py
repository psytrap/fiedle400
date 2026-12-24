"""Unit tests for PO-400 dual-backend HID driver (hidraw and hid)."""

import sys
import unittest
from unittest.mock import MagicMock, patch

from fiedle400.hid_driver import (
    HidBackend,
    LinuxHidrawBackend,
    PulsoxHidDevice,
    resolve_default_backend,
)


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
            payload_64 = bytes([0x7D] + [0x00] * 63)
            backend.write_report(payload_64)
            mock_device_instance.write.assert_called_with(bytes([0x00]) + payload_64)

            # Test read_report
            mock_device_instance.read.return_value = [0xF0, 0x70]
            data = backend.read_report(64)
            self.assertEqual(data, bytes([0xF0, 0x70]))

            # Test read_report empty
            mock_device_instance.read.return_value = []
            self.assertIsNone(backend.read_report(64))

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

            payload_64 = bytes([0x7D] + [0x00] * 63)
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


if __name__ == "__main__":
    unittest.main()
