"""Pulsox PO-400 USB HID Device Driver.

Supports three driver backends:
  - 'hidraw': Direct Linux kernel /dev/hidraw nodes (default on Linux, 0 external dependencies).
  - 'hid': Cross-platform HID library via `import hid` (default on Windows & macOS,
           selectable on Linux for cross-platform development/testing).
  - 'serial': USB-serial Contec models (`serial_port.py`, T-101). Picked automatically
              when no HID device is found but a serial one is, or when --device names a
              serial port.
"""

import os
import sys
from typing import Any

from . import serial_port
from .protocol.hardware import HID_USB_IDS
from .protocol.models import Framing

VENDOR_ID_HEX = "28E9"
PRODUCT_ID_HEX = "028A"
VENDOR_ID_INT = 0x28E9
PRODUCT_ID_INT = 0x028A
GENERIC_ST_HID_USB_ID = ("0483", "5751")
SYSFS_MAX_PARENT_DEPTH = 6
UNNUMBERED_REPORT_ID = 0x00

# Where the Linux kernel exposes hidraw nodes. Module constants (not literals in
# the functions) so the test suite can point them at a simulated tree.
SYSFS_HIDRAW_ROOT = "/sys/class/hidraw"
DEVICE_ROOT = "/dev"


def resolve_default_backend() -> str:
    """Returns the default backend based on the host operating system.

    Linux defaults to 'hidraw' (zero dependencies).
    Windows and macOS default to 'hid'.
    """
    if sys.platform.startswith("linux"):
        return "hidraw"
    return "hid"


def available_backends() -> list[str]:
    """Every backend this platform can attempt, default first.

    Linux can attempt both ('hidraw' then 'hid'); everywhere else only 'hid'
    exists ('hidraw' raises by design off Linux). Used so a one-command check
    (`fiedle400 selftest`) can cover every backend without the caller having
    to manually re-run it once per backend with `-b`.
    """
    if sys.platform.startswith("linux"):
        return ["hidraw", "hid"]
    return ["hid"]


def _uevent_matches(uevent: str) -> bool:
    """True if a hidraw uevent belongs to one of the HID IDs SpO2 Assistant scans (T-104)."""
    for line in uevent.splitlines():
        if line.startswith("HID_ID="):
            parts = line.split("=", 1)[1].strip().split(":")
            if len(parts) >= 3:
                try:
                    return (int(parts[1], 16), int(parts[2], 16)) in HID_USB_IDS
                except ValueError:
                    return False
    uevent_upper = uevent.upper()
    return any(f"{vid:04X}" in uevent_upper and f"{pid:04X}" in uevent_upper for vid, pid in HID_USB_IDS)


def find_pulsox_hid_devices() -> list[tuple[str, str, bool]]:
    """Scans system for connected Contec HID oximeters (PO-400 and the other SpO2 Assistant HID ID) via Linux sysfs.

    Returns:
        List of tuples: (device_path, uevent_info, is_readable)
    """
    found_devices: list[tuple[str, str, bool]] = []
    sys_hidraw = SYSFS_HIDRAW_ROOT

    if not os.path.exists(sys_hidraw):
        return found_devices

    for node in sorted(os.listdir(sys_hidraw)):
        uevent_path = os.path.join(sys_hidraw, node, "device", "uevent")
        if os.path.exists(uevent_path):
            try:
                with open(uevent_path, encoding="utf-8", errors="ignore") as uevent:
                    content = uevent.read()
                    if _uevent_matches(content):
                        device_path = os.path.join(DEVICE_ROOT, node)
                        is_readable = os.access(device_path, os.R_OK | os.W_OK)
                        found_devices.append((device_path, content.strip(), is_readable))
            except Exception:
                pass

    return found_devices


def get_usb_sysfs_info(device_path: str) -> tuple[str | None, str | None, str | None]:
    """Traverses sysfs tree dynamically to read USB Manufacturer, Product, and Bus ID.

    Returns:
        tuple: (manufacturer_str, product_str, bus_id)
    """
    node_name = os.path.basename(device_path)
    sysfs_device_directory = os.path.join(SYSFS_HIDRAW_ROOT, node_name, "device")

    if not os.path.exists(sysfs_device_directory):
        return None, None, None

    real_path = os.path.realpath(sysfs_device_directory)
    current = real_path

    manufacturer, product, bus_id = None, None, None

    # Traverse parent directory tree
    for _ in range(SYSFS_MAX_PARENT_DEPTH):
        if not current or current == "/sys" or current == "/":
            break

        manufacturer_file = os.path.join(current, "manufacturer")
        product_file = os.path.join(current, "product")

        if os.path.exists(manufacturer_file) and manufacturer is None:
            try:
                with open(manufacturer_file) as manufacturer_handle:
                    manufacturer = manufacturer_handle.read().strip()
            except Exception:
                pass

        if os.path.exists(product_file) and product is None:
            try:
                with open(product_file) as product_handle:
                    product = product_handle.read().strip()
            except Exception:
                pass

        if manufacturer and product:
            bus_id = os.path.basename(current)
            break
        elif manufacturer or product:
            if bus_id is None:
                bus_id = os.path.basename(current)

        current = os.path.dirname(current)

    return manufacturer, product, bus_id


class LinuxHidrawBackend:
    """Direct Linux /dev/hidraw driver backend using standard library POSIX file descriptors."""

    def __init__(self, device_path: str | None = None):
        self.device_path = device_path
        self._file_descriptor: int | None = None

    def connect(self) -> str:
        """Locates and opens the HID device node."""
        if not self.device_path:
            devices = find_pulsox_hid_devices()
            if not devices:
                raise RuntimeError(
                    "No Pulsox PO-400 device found! Ensure USB cable is plugged in and device is powered ON."
                )
            # The PO-400's own ID first: 0483:5751 is ST's generic HID ID and gets probed (T-104).
            devices.sort(key=lambda device_entry: 0 if "28E9" in device_entry[1].upper() else 1)
            # The first one this user may open (T-114 #7): a second matching node can be readable.
            readable = [device_entry for device_entry in devices if device_entry[2]]
            if not readable:
                raise PermissionError(
                    f"Permission denied accessing '{devices[0][0]}'. "
                    "Run 'sudo chmod 666 /dev/hidraw*' or set up udev rules."
                )
            self.device_path = readable[0][0]

        try:
            open_flags = os.O_RDWR
            if hasattr(os, "O_NONBLOCK"):
                open_flags |= os.O_NONBLOCK
            self._file_descriptor = os.open(self.device_path, open_flags)
            return self.device_path
        except Exception as error:
            raise RuntimeError(f"Failed to open HID device '{self.device_path}': {error}") from error

    def is_connected(self) -> bool:
        return self._file_descriptor is not None

    def write_report(self, report_bytes: bytes) -> int:
        if self._file_descriptor is None:
            raise RuntimeError("Device is not connected.")
        return os.write(self._file_descriptor, report_bytes)

    def read_report(self, max_bytes: int = Framing.REPORT_LENGTH) -> bytes | None:
        if self._file_descriptor is None:
            raise RuntimeError("Device is not connected.")
        try:
            data = os.read(self._file_descriptor, max_bytes)
            return data if data else None
        except BlockingIOError:
            return None

    read_report_blocking = serial_port.read_report_blocking

    @staticmethod
    def _parse_hidraw_uevent(uevent_file: str) -> tuple[str | None, str | None]:
        """Reads `HID_ID` and `HID_NAME` from a Linux hidraw sysfs uevent file."""
        hid_id, hid_name = None, None
        if not os.path.exists(uevent_file):
            return hid_id, hid_name
        try:
            with open(uevent_file, encoding="utf-8", errors="ignore") as uevent:
                for line in uevent:
                    if line.startswith("HID_ID="):
                        hid_id = line.strip().split("=", 1)[1]
                    elif line.startswith("HID_NAME="):
                        hid_name = line.strip().split("=", 1)[1]
        except Exception:
            pass
        return hid_id, hid_name

    def get_descriptor_info(self) -> dict:
        """Extracts USB device descriptor and sysfs metadata on Linux."""
        sysfs_manufacturer, sysfs_product, sysfs_bus = None, None, None
        hid_id, hid_name = None, None
        vid_hex, pid_hex = None, None

        if self.device_path and os.path.exists(self.device_path):
            sysfs_manufacturer, sysfs_product, sysfs_bus = get_usb_sysfs_info(self.device_path)
            node_name = os.path.basename(self.device_path)
            uevent_file = os.path.join(SYSFS_HIDRAW_ROOT, node_name, "device", "uevent")
            hid_id, hid_name = self._parse_hidraw_uevent(uevent_file)

        if hid_id and ":" in hid_id:
            parts = hid_id.split(":")
            if len(parts) >= 3:
                vid_hex, pid_hex = parts[1], parts[2]

        clean_manufacturer = sysfs_manufacturer.strip() if (sysfs_manufacturer and sysfs_manufacturer.strip()) else None
        clean_product = sysfs_product.strip() if (sysfs_product and sysfs_product.strip()) else (hid_name.strip() if (hid_name and hid_name.strip()) else None)

        return {
            "manufacturer": clean_manufacturer,
            "product": clean_product,
            "serial_number": None,
            "release_number": None,
            "bus_path": sysfs_bus,
            "hid_id": hid_id,
            "hid_name": hid_name,
            "vid_hex": vid_hex.upper()[-4:] if vid_hex else None,
            "pid_hex": pid_hex.upper()[-4:] if pid_hex else None,
            "metadata_source": "Linux sysfs (/sys/class/hidraw)",
        }

    def close(self):
        if self._file_descriptor is not None:
            try:
                os.close(self._file_descriptor)
            except Exception:
                pass
            self._file_descriptor = None


def _no_device_message(enumerate_error: BaseException | None = None) -> str:
    """Message for an empty enumeration, distinguishing a broken hidapi from an absent device."""
    if enumerate_error is not None:
        return (
            "The 'hid' library failed while scanning for devices: "
            f"{type(enumerate_error).__name__}: {enumerate_error}\n"
            "This is an installation problem, not a missing device -- hidapi "
            "could not load its native library."
        )
    return (
        "No Pulsox PO-400 device found via 'hid'! "
        "Ensure USB cable is plugged in and device is powered ON."
    )


class HidBackend:
    """Cross-platform driver backend using the `import hid` library."""

    def __init__(self, device_path: str | None = None):
        self.device_path = device_path
        self._device: Any = None
        self._enum_info: dict[str, Any] = {}

    def _get_hid_module(self):
        try:
            import hid
            return hid
        except ImportError as error:
            raise RuntimeError(
                "The 'hid' library is required for the 'hid' backend but is not installed "
                "(or no hidapi DLL/shared library could be found -- the 'hid' import module "
                "itself raises ImportError in that case too, T-063).\n"
                "Install it with: pip install hidapi\n"
                "(On Linux, the default 'hidraw' backend requires no extra libraries)."
            ) from error

    def _entry_for_path(self, matched_list) -> dict:
        """The enumerated entry of the device we open: with --device, the one with that path
        (none if it is not listed), not simply the first one (T-114 #8)."""
        if not self.device_path:
            return matched_list[0]
        wanted = self.device_path.encode("utf-8") if isinstance(self.device_path, str) else self.device_path
        for entry in matched_list:
            path = entry.get("path")
            if isinstance(path, str):
                path = path.encode("utf-8")
            if path == wanted:
                return entry
        return {}

    def _matched_ids(self) -> tuple[int, int]:
        """VID/PID of the enumerated device, for opening it when hidapi gave no path."""
        info = self._enum_info or {}
        return info.get("vendor_id", VENDOR_ID_INT), info.get("product_id", PRODUCT_ID_INT)

    def _enumerate_matching_entries(self, hid) -> tuple[list, BaseException | None]:
        """Scans `HID_USB_IDS` and populates `self._enum_info` for the chosen or first matching entry."""
        matched_list = []
        enumerate_error: BaseException | None = None
        self._enum_info = {}
        try:
            for vid, pid in HID_USB_IDS:
                entries = hid.enumerate(vid, pid)
                if not entries:
                    continue
                if self.device_path:
                    entry = self._entry_for_path(entries)
                    if entry:
                        matched_list = entries
                        self._enum_info = entry
                        break
                else:
                    matched_list = entries
                    self._enum_info = self._entry_for_path(entries)
                    break
        except Exception as error:
            # A hidapi that cannot load its native library fails here. Keep
            # going (the explicit-path case below may still work) but hold
            # the error: reporting it as "no device found" sends people
            # hunting for a cable when the real fault is the install.
            enumerate_error = error
        return matched_list, enumerate_error

    def _open_ctypes_device(self, hid, matched_list: list, enumerate_error: BaseException | None) -> tuple[object, str | None]:
        """Opens a device via the ctypes `hid.Device` layout (apmorton/pyhidapi)."""
        connected_path = self.device_path
        if self.device_path:
            path_bytes = self.device_path.encode("utf-8") if isinstance(self.device_path, str) else self.device_path
            device = hid.Device(path=path_bytes)
        else:
            if not matched_list:
                raise RuntimeError(_no_device_message(enumerate_error))
            raw_path = matched_list[0].get("path")
            if raw_path:
                device = hid.Device(path=raw_path)
                connected_path = raw_path.decode("utf-8", errors="ignore") if isinstance(raw_path, bytes) else str(raw_path)
            else:
                vid, pid = self._matched_ids()
                device = hid.Device(vid, pid)
                connected_path = f"hid:{vid:04X}:{pid:04X}"
        device.nonblocking = True
        return device, connected_path

    def _open_cython_device(self, hid, matched_list: list, enumerate_error: BaseException | None) -> tuple[object, str | None]:
        """Opens a device via the cython `hid.device` layout (trezor/cython-hidapi)."""
        connected_path = self.device_path
        device = hid.device()
        if self.device_path:
            path_bytes = self.device_path.encode("utf-8") if isinstance(self.device_path, str) else self.device_path
            device.open_path(path_bytes)
        else:
            if not matched_list:
                raise RuntimeError(_no_device_message(enumerate_error))
            raw_path = matched_list[0].get("path")
            if raw_path:
                device.open_path(raw_path)
                connected_path = raw_path.decode("utf-8", errors="ignore") if isinstance(raw_path, bytes) else str(raw_path)
            else:
                vid, pid = self._matched_ids()
                device.open(vid, pid)
                connected_path = f"hid:{vid:04X}:{pid:04X}"
        device.set_nonblocking(1)
        return device, connected_path

    def connect(self) -> str:
        """Locates and opens the device via import hid."""
        hid = self._get_hid_module()

        try:
            matched_list, enumerate_error = self._enumerate_matching_entries(hid)
            if hasattr(hid, "Device"):
                device, connected_path = self._open_ctypes_device(hid, matched_list, enumerate_error)
            elif hasattr(hid, "device"):
                device, connected_path = self._open_cython_device(hid, matched_list, enumerate_error)
            else:
                raise RuntimeError("Unsupported 'hid' module layout.")

            self._device = device
            self.device_path = connected_path or f"hid:{VENDOR_ID_HEX}:{PRODUCT_ID_HEX}"
            return self.device_path
        except Exception as error:
            if isinstance(error, RuntimeError):
                raise
            raise RuntimeError(f"Failed to open HID device via 'hid': {error}") from error

    def is_connected(self) -> bool:
        return self._device is not None

    def write_report(self, report_bytes: bytes) -> int:
        if self._device is None:
            raise RuntimeError("Device is not connected.")
        # On Windows / hid: prepends 0x00 Report ID for devices using unnumbered reports
        if len(report_bytes) == Framing.REPORT_LENGTH and report_bytes[0] != UNNUMBERED_REPORT_ID:
            payload = bytes([UNNUMBERED_REPORT_ID]) + report_bytes
        else:
            payload = report_bytes
        return self._device.write(payload)

    def read_report(self, max_bytes: int = Framing.REPORT_LENGTH) -> bytes | None:
        if self._device is None:
            raise RuntimeError("Device is not connected.")
        try:
            result = self._device.read(max_bytes)
            return bytes(result) if result else None
        except Exception:
            return None

    read_report_blocking = serial_port.read_report_blocking

    def _read_live_descriptor_string(self, getter_name: str, property_name: str) -> str | None:
        """Reads one live USB string descriptor from either cython or ctypes hid handle."""
        if self._device is None:
            return None
        try:
            if hasattr(self._device, getter_name):
                return getattr(self._device, getter_name)()
            if hasattr(self._device, property_name):
                return getattr(self._device, property_name)
        except Exception:
            pass
        return None

    @staticmethod
    def _clean_descriptor_string(value) -> str | None:
        if isinstance(value, str) and value.strip():
            return value.strip()
        return None

    def get_descriptor_info(self) -> dict:
        """Extracts USB device descriptor metadata via import hid."""
        info = getattr(self, "_enum_info", None) or {}
        manufacturer = info.get("manufacturer_string")
        product = info.get("product_string")
        serial = info.get("serial_number")
        release = info.get("release_number")
        bus_path = f"HID Interface #{info['interface_number']}" if "interface_number" in info else None
        vid_hex = f"{info['vendor_id']:04X}" if ("vendor_id" in info and "product_id" in info) else None
        pid_hex = f"{info['product_id']:04X}" if ("vendor_id" in info and "product_id" in info) else None

        if not manufacturer:
            manufacturer = self._read_live_descriptor_string("get_manufacturer_string", "manufacturer")
        if not product:
            product = self._read_live_descriptor_string("get_product_string", "product")
        if not serial:
            serial = self._read_live_descriptor_string("get_serial_number_string", "serial")

        clean_manufacturer = self._clean_descriptor_string(manufacturer)
        clean_product = self._clean_descriptor_string(product)
        clean_serial = self._clean_descriptor_string(serial)

        release_text = None
        if release is not None and isinstance(release, int):
            release_text = f"v{release >> 8}.{release & 0xFF:02x} (BCD 0x{release:04X})"

        return {
            "manufacturer": clean_manufacturer,
            "product": clean_product,
            "serial_number": clean_serial,
            "release_number": release_text,
            "bus_path": bus_path,
            "hid_id": f"0003:{vid_hex}:{pid_hex}" if (vid_hex and pid_hex) else None,
            "hid_name": clean_product,
            "vid_hex": vid_hex,
            "pid_hex": pid_hex,
            "metadata_source": "USB HID Descriptors (import hid)",
        }

    def close(self):
        if self._device is not None:
            try:
                self._device.close()
            except Exception:
                pass
            self._device = None



class PulsoxHidDevice:
    """Manager for communicating with the Pulsox PO-400 raw HID node.

    Supports 'hidraw' (default on Linux, 0 external dependencies) and
    'hid' (default on Windows/macOS, available on Linux for testing).
    """

    def __init__(self, device_path: str | None = None, backend: str | None = None):
        self.device_path = device_path
        # With no backend chosen, a missing HID device falls back to a USB-serial one (T-101).
        self._auto_backend = backend is None and not device_path

        if backend is None:
            self.backend_name = "serial" if serial_port.is_serial_path(device_path) else resolve_default_backend()
        else:
            requested = backend.lower().strip()
            if requested in ("raw", "hidraw"):
                self.backend_name = "hidraw"
            elif requested in ("hid", "api", "hidapi"):
                self.backend_name = "hid"
            elif requested in ("serial", "com", "tty"):
                self.backend_name = "serial"
            else:
                raise ValueError(f"Unknown backend '{backend}'. Supported backends: 'hidraw', 'hid', 'serial'.")

        self._backend: serial_port.SerialBackend | LinuxHidrawBackend | HidBackend
        if self.backend_name == "serial":
            self._backend = serial_port.SerialBackend(device_path=self.device_path)
        elif self.backend_name == "hidraw":
            if not sys.platform.startswith("linux"):
                raise RuntimeError(
                    f"The 'hidraw' backend is only supported on Linux (current OS: {sys.platform}).\n"
                    "On Windows and macOS, please use the 'hid' backend."
                )
            self._backend = LinuxHidrawBackend(device_path=self.device_path)
        else:
            self._backend = HidBackend(device_path=self.device_path)

    @property
    def _file_descriptor(self) -> int | None:
        """Provides access to the underlying file descriptor when using LinuxHidrawBackend."""
        return getattr(self._backend, "_file_descriptor", None)

    @_file_descriptor.setter
    def _file_descriptor(self, value: int | None):
        if hasattr(self._backend, "_file_descriptor"):
            self._backend._file_descriptor = value

    def connect(self) -> str:
        try:
            self.device_path = self._backend.connect()
            self._probe_generic_hid()
        except PermissionError as permission_error:
            # T-114 #7: a HID node this user cannot open; try a serial model, but keep the
            # permission hint if that finds nothing either.
            if not (self._auto_backend and serial_port.find_serial_candidates()):
                raise
            serial_backend = serial_port.SerialBackend()
            try:
                path = serial_backend.connect()
            except Exception:
                raise permission_error from None
            self.backend_name, self._backend, self.device_path = "serial", serial_backend, path
        except RuntimeError as error:
            if not (self._auto_backend and str(error).startswith("No ")):  # no HID device, not a broken one
                raise
            if not serial_port.find_serial_candidates():
                raise
            self.backend_name = "serial"
            self._backend = serial_port.SerialBackend()
            self.device_path = self._backend.connect()
        return self.device_path

    def _probe_generic_hid(self) -> None:
        """0483:5751 is ST's generic HID demo ID, not an oximeter's own: probe it before use."""
        if self.backend_name == "serial":
            return
        try:
            meta = self._backend.get_descriptor_info()
        except Exception:
            return
        vid, pid = meta.get("vid_hex"), meta.get("pid_hex")
        if not isinstance(vid, str) or not isinstance(pid, str) or (vid.upper(), pid.upper()) != GENERIC_ST_HID_USB_ID:
            return
        if serial_port.probe_model(self._backend) is None:
            path = self.device_path
            self._backend.close()
            raise RuntimeError(f"No Pulsox PO-400 device found (the HID device 0483:5751 at {path} "
                               "did not answer like an oximeter).")

    @property
    def transport(self) -> str:
        """'serial' or 'hid', for messages (T-104)."""
        return "serial" if self.backend_name == "serial" else "hid"

    def is_connected(self) -> bool:
        return self._backend.is_connected()

    def write_report(self, report_bytes: bytes) -> int:
        return self._backend.write_report(report_bytes)

    def read_report(self, max_bytes: int = Framing.REPORT_LENGTH) -> bytes | None:
        return self._backend.read_report(max_bytes)

    def write_raw(self, data: bytes) -> int:
        """Unpadded write; serial only (protocol B, PROTOCOL_B.md §1)."""
        if not isinstance(self._backend, serial_port.SerialBackend):
            raise RuntimeError("write_raw is only supported on serial backends.")
        return self._backend.write_raw(data)

    @property
    def protocol(self) -> str:
        """"cms50f37" for a protocol-B PO-250 found by the serial probe (T-105), else "po400"."""
        return getattr(self._backend, "protocol", "po400")

    @property
    def model_string(self) -> str | None:
        """The model string the serial probe read, or None (HID, or no answer)."""
        return getattr(self._backend, "model_string", None)

    def read_report_blocking(self, max_bytes: int = Framing.REPORT_LENGTH, timeout_seconds: float = 2.0) -> bytes | None:
        return self._backend.read_report_blocking(max_bytes, timeout_seconds)

    def get_descriptor_info(self) -> dict:
        """Returns normalized USB hardware and descriptor metadata from the active backend."""
        if hasattr(self._backend, "get_descriptor_info"):
            return self._backend.get_descriptor_info()
        return {
            "manufacturer": None,
            "product": None,
            "serial_number": None,
            "release_number": None,
            "bus_path": None,
            "hid_id": None,
            "hid_name": None,
            "vid_hex": None,
            "pid_hex": None,
            "metadata_source": "Default fallback",
        }

    def close(self):
        self._backend.close()

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc_value, exc_tb):
        self.close()
