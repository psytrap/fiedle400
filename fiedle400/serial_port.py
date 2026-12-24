"""USB-serial transport for Contec oximeters that are not HID (T-101).

SpO2 Assistant sends the PO-400's command frames unchanged over USB-serial at 115200 baud
(PROTOCOL.md §5), so a serial model needs only a transport, not a new protocol. This module
gives `SerialBackend` the same interface as the HID backends in `hid_driver.py`, so the
engine runs on it unchanged. Standard library only (the shipped binary has no dependencies):
termios on Linux/macOS, the Win32 COM API through ctypes on Windows.

A device that does not answer the PO-x00 probe but answers in protocol B is handled by
`engine.cms50f37.Cms50F37Engine` instead of the PO-400 engine (confirmed on a real Pulox
PO-250 over CP210x `10C4:EA60` in P130; PO-300 remains unconfirmed until P102).
"""

import os
import sys
import time
from typing import Any

from .protocol import cms50f37, manual
from .protocol.checksums import MSB_BIT, SEVEN_BIT_MASK, calculate_checksum_7bit
from .protocol.commands import (
    STORAGE_DELETE_SUBCOMMAND,
    build_hid_command,
    build_unlock_negotiate_handshake,
)
from .protocol.hardware import SERIAL_USB_IDS
from .protocol.models import Framing, Opcode, ResponseHeader

BAUD_RATE = 115200  # SpO2.exe's connect routine, PROTOCOL.md §5
PROTOCOL_A_BAUD_RATE = 19200  # CMS50 legacy Protocol A (CMS50_COMPATIBILITY.md §1)
PROTOCOL_A_LIVE_QUERY = b"\xf6\xf6\xf6"  # Read-only Protocol A hello/live query (OSCAR cms50_loader.cpp)
PROTOCOL_A_FRAME_LENGTH = 5  # Bit-7-synced 5-byte live frame (byte 0 MSB set, bytes 1..4 clear)
PROTOCOL_A_PROBE_TIMEOUT_SECONDS = 0.5
CP210X_USB_ID = ("10C4", "EA60")
REPORT_SIZE = Framing.REPORT_LENGTH
# A reply arrives as one burst (64 bytes take about 5.6 ms at 115200 baud). A gap this long
# ends a "report", so each reply starts at offset 0 like a HID report does.
QUIET_GAP_SECONDS = 0.01

PROBE_TIMEOUT_SECONDS = 0.3
PROBE_POLL_SLEEP = 0.02
PROTOCOL_B_FLUSH_PADDING_COUNT = 7
PROTOCOL_B_MODEL_FRAME_COUNT = 2
SYSFS_MAX_PARENT_DEPTH = 6
READ_CHUNK_SIZE = 256
POSIX_WRITE_TIMEOUT_SECONDS = 1.0
POSIX_WRITE_RETRY_SLEEP = 0.002

HID_PREFIX = bytes([Framing.HEADER_BYTE_0, Framing.HEADER_BYTE_1])
HID_PADDING = bytes([Framing.PADDING_BYTE])
STORAGE_ERASE_CMD_LENGTH = 8
STORAGE_CMD_LENGTH = 9
MANUAL_SERIES_CMD_LENGTH = 5
MODEL_FRAME_LENGTH = 10
PRINTABLE_ASCII_MIN = 0x20
MODEL_QUERY_ARGS = [0x01]

# Win32 COM API flags and timeouts
WIN32_GENERIC_READ = 0x80000000
WIN32_GENERIC_WRITE = 0x40000000
WIN32_OPEN_EXISTING = 3
WIN32_DCB_BINARY = 0x0001
WIN32_DCB_PARITY_ENABLE = 0x0002
WIN32_DCB_DTR_ENABLE = 0x0010
WIN32_DCB_RTS_ENABLE = 0x1000
WIN32_PARITY_NONE = 0
WIN32_PARITY_ODD = 1
WIN32_MAXDWORD = 0xFFFFFFFF
WIN32_WRITE_TIMEOUT_MS = 1000
WIN32_PURGE_TXCLEAR = 0x0004
WIN32_PURGE_RXCLEAR = 0x0008

# Module constant so tests can point it at a simulated tree (as hid_driver.SYSFS_HIDRAW_ROOT).
SYSFS_TTY_ROOT = "/sys/class/tty"


def unpad_report(report: bytes) -> bytes:
    """The command bytes of a 64-byte HID report, without its padding.

    HID reports are padded to 64 bytes (`0x80` after a `7D 81` frame, `0x00` after a bare
    one). A serial line has no reports, and the padding would reach the device as extra
    bytes (`0x80` is itself an opcode), so it is cut off. A bare command ends with its
    checksum (PROTOCOL.md §1.2), which may be `0x00`; that one is kept.
    """
    data = bytes(report)
    if data[:2] == HID_PREFIX:
        return data.rstrip(HID_PADDING)
    fixed = _fixed_length(data)
    if fixed:
        return data[:fixed]
    end = len(data.rstrip(b"\x00"))
    if end == 0:
        return b""
    if end >= 2 and data[end - 1] == calculate_checksum_7bit(data[:end - 1]):
        return data[:end]
    if end < len(data) and calculate_checksum_7bit(data[:end]) == 0:
        return data[:end + 1]  # the checksum itself is 0x00
    return data[:end]


def _fixed_length(data: bytes) -> int:
    """The length of a bare command whose checksum or argument bytes can be 0x00, so the
    padding cannot tell where it ends (T-114 #1); 0 for any other command."""
    if len(data) < 2:
        return 0
    if data[0] == Opcode.STORAGE_READ:
        # 9D 7F: erase (vendor's 8 bytes); 9D 02 / 04: 9
        return STORAGE_ERASE_CMD_LENGTH if data[1] == STORAGE_DELETE_SUBCOMMAND else STORAGE_CMD_LENGTH
    if data[0] in (manual.PULSE_REQUEST, manual.SPO2_REQUEST) and data[1] in (0x00, manual.SERIES_STOP_FLAG):
        return MANUAL_SERIES_CMD_LENGTH  # Manual series request / stop: A3 00 lo hi chk (PROTOCOL.md 3.14)
    return 0


def is_serial_path(path: str | None) -> bool:
    """True for a path that names a serial port rather than a HID node."""
    if not path:
        return False
    text = str(path)
    upper = text.upper()
    if upper.startswith("\\\\.\\"):
        upper = upper[4:]
    if upper.startswith("COM") and upper[3:].isdigit():
        return True
    if text.startswith("/dev/serial/"):  # /dev/serial/by-id/..., by-path/...
        return True
    base = os.path.basename(text)
    return base.startswith(("ttyUSB", "ttyACM", "cu.", "tty."))


def _read_text(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="ignore") as text_file:
            return text_file.read().strip()
    except OSError:
        return None


def _linux_candidates() -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    if not os.path.isdir(SYSFS_TTY_ROOT):
        return found
    wanted = {(f"{vendor:04X}", f"{product:04X}") for vendor, product in SERIAL_USB_IDS}
    for node in sorted(os.listdir(SYSFS_TTY_ROOT)):
        device_link = os.path.join(SYSFS_TTY_ROOT, node, "device")
        if not os.path.exists(device_link):
            continue
        current = os.path.realpath(device_link)
        for _ in range(SYSFS_MAX_PARENT_DEPTH):  # walk up from the interface to the USB device
            vid = _read_text(os.path.join(current, "idVendor"))
            pid = _read_text(os.path.join(current, "idProduct"))
            if vid and pid:
                if (vid.upper(), pid.upper()) in wanted:
                    found.append((os.path.join("/dev", node), vid.upper(), pid.upper()))
                break
            current = os.path.dirname(current)
    return found


def _windows_present_ports(winreg) -> set | None:
    """COM ports that exist right now (HARDWARE\\DEVICEMAP\\SERIALCOMM, the list SpO2.exe reads
    too), or None if it cannot be read. The USB Enum keys also remember unplugged devices."""
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM")
    except OSError:
        return None
    ports, i = set(), 0
    while True:
        try:
            _name, value, _type = winreg.EnumValue(key, i)
        except OSError:
            break
        ports.add(str(value).upper())
        i += 1
    return ports


def _windows_candidates(winreg=None) -> list[tuple[str, str, str]]:
    if winreg is None:
        import winreg  # noqa: F811  (Windows only)
    present = _windows_present_ports(winreg)
    found = []
    for vid, pid in SERIAL_USB_IDS:
        key_path = rf"SYSTEM\CurrentControlSet\Enum\USB\VID_{vid:04X}&PID_{pid:04X}"
        try:
            device_key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path)
        except OSError:
            continue
        i = 0
        while True:
            try:
                instance = winreg.EnumKey(device_key, i)
            except OSError:
                break
            i += 1
            try:
                parameters = winreg.OpenKey(device_key, instance + r"\Device Parameters")
                port, _ = winreg.QueryValueEx(parameters, "PortName")
            except OSError:
                continue
            if port and (present is None or str(port).upper() in present):
                found.append((str(port), f"{vid:04X}", f"{pid:04X}"))
    return found


def find_serial_candidates() -> list[tuple[str, str, str]]:
    """Serial ports whose USB ID is one SpO2 Assistant scans for: (port, vid_hex, pid_hex).

    Linux reads sysfs and Windows the registry. On macOS nothing is listed; pass the port
    with `--device /dev/cu.…` instead. A port listed on Windows may belong to a device that
    is not plugged in right now; opening it then fails with a clear error.
    """
    try:
        if sys.platform.startswith("linux"):
            return _linux_candidates()
        if sys.platform == "win32":
            return _windows_candidates()
    except Exception:
        pass
    return []


def find_model_frame(data: bytes) -> str | None:
    """The model string of the first valid `0xF1` reply in `data`, or None.

    Valid means the PO-400's reply shape (PROTOCOL.md §3, `81 01`): `F1`, eight printable ASCII
    bytes, and a checksum equal to the sum of the nine bytes before it mod 128.
    """
    for i in range(len(data) - (MODEL_FRAME_LENGTH - 1)):
        frame = data[i:i + MODEL_FRAME_LENGTH]
        if (
            frame[0] != ResponseHeader.MODEL_DESCRIPTOR
            or frame[MODEL_FRAME_LENGTH - 1] != calculate_checksum_7bit(frame[:MODEL_FRAME_LENGTH - 1])
        ):
            continue
        if all(PRINTABLE_ASCII_MIN <= byte < SEVEN_BIT_MASK for byte in frame[1:MODEL_FRAME_LENGTH - 1]):
            return frame[1:MODEL_FRAME_LENGTH - 1].decode("ascii").strip()
    return None


def probe_model(backend, timeout: float = PROBE_TIMEOUT_SECONDS) -> str | None:
    """Asks a just-opened device for its model; None if it does not answer like an oximeter.

    Sends what `info` sends first (unlock, then `81 01`), so an oximeter sees nothing new. A
    foreign device on the same USB ID receives these 16 bytes once; there is no way to ask a
    serial device what it is without writing to it (SpO2 Assistant does the same).
    """
    backend.write_report(build_unlock_negotiate_handshake())
    backend.write_report(build_hid_command(Opcode.MODEL_QUERY, MODEL_QUERY_ARGS))
    data = b""
    start = time.time()
    while time.time() - start < timeout:
        report = backend.read_report(REPORT_SIZE)
        if report:
            data += report
            model = find_model_frame(data)
            if model is not None:
                # Drop anything else the probe stirred up, but never wait on a device that
                # keeps streaming (live mode left on).
                _drain(backend)
                return model
        else:
            time.sleep(PROBE_POLL_SLEEP)
    return None


def probe_cms50f37(backend, timeout: float = PROBE_TIMEOUT_SECONDS) -> tuple[bool, str | None]:
    """Protocol-B discovery (T-105): (answered, model). answered is True only for a device
    that answers like protocol B; model is its `A8` string, or None if it gave none.

    Run only after `probe_model` got no PO-x00 answer. Seven `80` bytes first complete any
    request the PO-x00 probe left half-read on a protocol-B device (its requests are 9 bytes).
    Then `A7`, `A2` (stop stream; kaivol/pulox's first command to its PO-250), `AD` (user count;
    its next one) and `A8` (model; SpO2 Assistant 2.x and OSCAR ask it), all read-only. A device
    counts as protocol B if it answers the hello with `0C 80`, every byte after the code with bit
    7 set (`split_frames(strict=True)`), so a foreign device's noise does not pass. `AD` is asked
    for the model-gate's sake (a CMS50I/H that never answers it must still be refused, T-110 #3)
    but not required: a device that answers the hello and sends an `A8` model is gated on that
    model regardless of `AD`. `AA` (the PO-400's `FLASH_CLEAR`) and `AE` (erase) are never sent.
    """
    backend.write_raw(HID_PADDING * PROTOCOL_B_FLUSH_PADDING_COUNT)
    _drain(backend)  # capped: a GPS or Arduino on the same chip never stops sending (T-114 #2)
    for opcode in (cms50f37.HELLO1, cms50f37.HELLO2, cms50f37.USER_COUNT, cms50f37.MODEL):
        backend.write_raw(cms50f37.build_command(opcode))
    data = b""
    start = time.time()
    while time.time() - start < timeout:
        report = backend.read_report(REPORT_SIZE)
        if report:
            data += report
            frames, _ = cms50f37.split_frames(data, strict=True)
            if sum(1 for frame in frames if frame.code == cms50f37.REPLY_MODEL) >= PROTOCOL_B_MODEL_FRAME_COUNT:
                break
        else:
            time.sleep(PROBE_POLL_SLEEP)
    frames, _ = cms50f37.split_frames(data, strict=True)
    codes = {frame.code for frame in frames}
    answered = cms50f37.REPLY_HELLO in codes
    return answered, (cms50f37.model_from_frames(frames) if answered else None)


DRAIN_READS = 16


def _drain(backend, reads: int = DRAIN_READS) -> None:
    """Reads and drops what is waiting, at most `reads` reports."""
    for _ in range(reads):
        if not backend.read_report(REPORT_SIZE):
            break


def read_report_blocking(self, max_bytes: int = REPORT_SIZE, timeout_seconds: float = 2.0) -> bytes | None:
    """`read_report` until a report comes or `timeout_seconds` pass; shared by every backend
    as their `read_report_blocking` method (T-114 #11)."""
    start = time.time()
    while time.time() - start < timeout_seconds:
        data = self.read_report(max_bytes)
        if data:
            return data
        time.sleep(PROBE_POLL_SLEEP)
    return None


def probe_any(backend) -> tuple[str | None, str | None]:
    """(model, protocol): the PO-x00 protocol first, then protocol B. protocol is "po400",
    "cms50f37" (protocol B; PO-250 or another non-CMS50* protocol-B unit unless
    `cms50f37.is_refused_model(model)`), or None if neither answered. The model can be None
    for a protocol-B device that gave no `A8` reply."""
    model = probe_model(backend)
    if model is not None:
        return model, "po400"
    answered, model = probe_cms50f37(backend)
    if answered:
        return model, "cms50f37"
    return None, None


def has_protocol_a_frame(data: bytes) -> bool:
    """True if `data` contains a valid 5-byte CMS50 Protocol A bit-7-synced frame
    (byte 0 has bit 7 set; bytes 1..4 have bit 7 clear; CMS50_COMPATIBILITY.md §1)."""
    if len(data) < PROTOCOL_A_FRAME_LENGTH:
        return False
    for i in range(len(data) - PROTOCOL_A_FRAME_LENGTH + 1):
        frame = data[i:i + PROTOCOL_A_FRAME_LENGTH]
        if (frame[0] & MSB_BIT) and all((byte & MSB_BIT) == 0 for byte in frame[1:]):
            return True
    return False


def probe_legacy_protocol_a(
    port_path: str,
    timeout: float = PROTOCOL_A_PROBE_TIMEOUT_SECONDS,
) -> tuple[bool, str]:
    """Read-only diagnostic check for legacy CMS50 Protocol A at 19200 8O1 (P143).

    Opens `port_path` at 19200 8O1, sends the read-only Protocol A live/hello query
    (`F6 F6 F6`), and checks whether any 5-byte bit-7-synced frame arrives before `timeout`.
    Returns `(detected, diagnostic_message)`. Never sends erase or write commands.
    """
    port = open_port(port_path, baud_rate=PROTOCOL_A_BAUD_RATE, odd_parity=True)
    try:
        port.write(PROTOCOL_A_LIVE_QUERY)
        received = b""
        start = time.time()
        while time.time() - start < timeout:
            chunk = port.read(READ_CHUNK_SIZE)
            if chunk:
                received += chunk
                if has_protocol_a_frame(received):
                    return (
                        True,
                        f"{port_path} answered at {PROTOCOL_A_BAUD_RATE} 8O1 "
                        "(legacy CMS50 Protocol A, not supported by fiedle400; "
                        "see docs/CMS50_COMPATIBILITY.md)",
                    )
            else:
                time.sleep(PROBE_POLL_SLEEP)
        return (
            False,
            f"{port_path} did not answer at {PROTOCOL_A_BAUD_RATE} 8O1 (legacy CMS50 Protocol A)",
        )
    finally:
        port.close()


def probe_cp210x_port(
    port_path: str,
    timeout: float = PROBE_TIMEOUT_SECONDS,
) -> tuple[str | None, str | None, str]:
    """Read-only multi-protocol diagnostic probe for a CP210x (`10C4:EA60`) serial port (P143).

    Checks 115200 8N1 (Protocol C, then Protocol B) first, and if silent checks 19200 8O1
    (legacy CMS50 Protocol A). Returns `(protocol, model_string, diagnostic_message)` where
    `protocol` is `"po400"`, `"cms50f37"`, `"protocol_a"`, or `None`.
    """
    backend = SerialBackend(port_path)
    backend._open(port_path)
    try:
        model = probe_model(backend, timeout=timeout)
        if model is not None:
            return "po400", model, f"{port_path} answered Protocol C at {BAUD_RATE} 8N1 (model \"{model}\")"
        answered, model = probe_cms50f37(backend, timeout=timeout)
        if answered:
            label = f"model \"{model}\"" if model else "model not reported"
            return "cms50f37", model, f"{port_path} answered Protocol B at {BAUD_RATE} 8N1 ({label})"
    finally:
        backend.close()
    detected_a, message_a = probe_legacy_protocol_a(
        port_path,
        timeout=max(timeout, PROTOCOL_A_PROBE_TIMEOUT_SECONDS),
    )
    if detected_a:
        return "protocol_a", None, message_a
    return (
        None,
        None,
        f"{port_path} did not answer at {BAUD_RATE} 8N1 (Protocol C/B) or "
        f"{PROTOCOL_A_BAUD_RATE} 8O1 (Protocol A)",
    )


class _PosixPort:
    """A raw, non-blocking serial port via termios."""

    def __init__(self, path: str, baud_rate: int = BAUD_RATE, odd_parity: bool = False):
        import termios
        self._termios = termios
        if baud_rate == BAUD_RATE:
            speed = termios.B115200
        elif baud_rate == PROTOCOL_A_BAUD_RATE:
            speed = termios.B19200
        else:
            raise ValueError(f"unsupported serial baud rate: {baud_rate}")
        self.file_descriptor = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            attributes = termios.tcgetattr(self.file_descriptor)
            iflag, oflag, cflag, lflag, _ispeed, _ospeed, cc = attributes
            iflag &= ~(termios.IGNBRK | termios.BRKINT | termios.PARMRK | termios.ISTRIP
                       | termios.INLCR | termios.IGNCR | termios.ICRNL | termios.IXON
                       | termios.IXOFF | termios.IXANY)
            oflag &= ~termios.OPOST
            lflag &= ~(termios.ECHO | termios.ECHONL | termios.ICANON | termios.ISIG | termios.IEXTEN)
            cflag &= ~(termios.CSIZE | termios.PARENB | termios.PARODD | termios.CSTOPB)
            cflag |= termios.CS8 | termios.CREAD | termios.CLOCAL
            if odd_parity:
                cflag |= termios.PARENB | termios.PARODD
            if hasattr(termios, "CRTSCTS"):
                cflag &= ~termios.CRTSCTS
            cc = list(cc)
            cc[termios.VMIN] = 0
            cc[termios.VTIME] = 0
            termios.tcsetattr(self.file_descriptor, termios.TCSANOW, [iflag, oflag, cflag, lflag, speed, speed, cc])
            termios.tcflush(self.file_descriptor, termios.TCIOFLUSH)
            if hasattr(termios, "TIOCEXCL"):  # keep other programs (e.g. ModemManager) off the port
                import fcntl
                fcntl.ioctl(self.file_descriptor, termios.TIOCEXCL)
        except Exception:
            os.close(self.file_descriptor)
            raise

    def write(self, data: bytes) -> int:
        """Writes all of `data`. The fd is non-blocking, so a full output buffer means a short
        write or EAGAIN; retry for up to a second instead of silently dropping bytes."""
        view, deadline = memoryview(data), time.time() + POSIX_WRITE_TIMEOUT_SECONDS
        while view:
            try:
                written = os.write(self.file_descriptor, view)
            except BlockingIOError:
                written = 0
            view = view[written:]
            if view:
                if time.time() > deadline:
                    raise OSError(f"serial write timed out with {len(view)} of {len(data)} bytes unsent")
                time.sleep(POSIX_WRITE_RETRY_SLEEP)
        return len(data)

    def read(self, size: int) -> bytes:
        try:
            return os.read(self.file_descriptor, size)
        except BlockingIOError:
            return b""

    def close(self) -> None:
        os.close(self.file_descriptor)


class _WindowsPort:
    """A raw serial port via the Win32 COM API (ctypes). Reads return at once."""

    _kernel32: Any
    _get_last_error: Any
    handle: Any

    def __init__(self, path: str, baud_rate: int = BAUD_RATE, odd_parity: bool = False):
        if sys.platform != "win32":
            raise RuntimeError("_WindowsPort is only supported on Windows")
        if baud_rate not in (BAUD_RATE, PROTOCOL_A_BAUD_RATE):
            raise ValueError(f"unsupported serial baud rate: {baud_rate}")
        import ctypes
        from ctypes import wintypes
        self._ctypes = ctypes
        self._get_last_error = ctypes.get_last_error
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel32 = kernel32
        # Explicit argtypes: without them ctypes passes ints as 32-bit C ints, which truncates a
        # 64-bit HANDLE and overflows on GENERIC_READ (0x80000000).
        HANDLE, DWORD, VOIDP = wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p
        kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, DWORD, DWORD, VOIDP, DWORD, DWORD, HANDLE]
        kernel32.CreateFileW.restype = HANDLE
        kernel32.GetCommState.argtypes = [HANDLE, VOIDP]
        kernel32.SetCommState.argtypes = [HANDLE, VOIDP]
        kernel32.SetCommTimeouts.argtypes = [HANDLE, VOIDP]
        kernel32.PurgeComm.argtypes = [HANDLE, DWORD]
        kernel32.WriteFile.argtypes = [HANDLE, ctypes.c_char_p, DWORD, ctypes.POINTER(DWORD), VOIDP]
        kernel32.ReadFile.argtypes = [HANDLE, ctypes.c_char_p, DWORD, ctypes.POINTER(DWORD), VOIDP]
        kernel32.CloseHandle.argtypes = [HANDLE]
        name = path if path.startswith("\\\\.\\") else "\\\\.\\" + path
        handle = kernel32.CreateFileW(
            name,
            WIN32_GENERIC_READ | WIN32_GENERIC_WRITE,
            0,
            None,
            WIN32_OPEN_EXISTING,
            0,
            None,
        )
        if handle in (None, wintypes.HANDLE(-1).value):
            raise OSError(ctypes.get_last_error(), f"cannot open {path}")
        self.handle = handle

        class DCB(ctypes.Structure):
            _fields_ = [("DCBlength", wintypes.DWORD), ("BaudRate", wintypes.DWORD),
                        ("fBits", wintypes.DWORD), ("wReserved", wintypes.WORD),
                        ("XonLim", wintypes.WORD), ("XoffLim", wintypes.WORD),
                        ("ByteSize", ctypes.c_ubyte), ("Parity", ctypes.c_ubyte),
                        ("StopBits", ctypes.c_ubyte), ("XonChar", ctypes.c_char),
                        ("XoffChar", ctypes.c_char), ("ErrorChar", ctypes.c_char),
                        ("EofChar", ctypes.c_char), ("EvtChar", ctypes.c_char),
                        ("wReserved1", wintypes.WORD)]

        class COMMTIMEOUTS(ctypes.Structure):
            _fields_ = [("ReadIntervalTimeout", wintypes.DWORD),
                        ("ReadTotalTimeoutMultiplier", wintypes.DWORD),
                        ("ReadTotalTimeoutConstant", wintypes.DWORD),
                        ("WriteTotalTimeoutMultiplier", wintypes.DWORD),
                        ("WriteTotalTimeoutConstant", wintypes.DWORD)]

        dcb = DCB()
        dcb.DCBlength = ctypes.sizeof(DCB)
        if not kernel32.GetCommState(handle, ctypes.byref(dcb)):
            self.close()
            raise OSError(ctypes.get_last_error(), f"GetCommState failed on {path}")
        dcb.BaudRate = baud_rate
        dcb.ByteSize = 8
        dcb.Parity = WIN32_PARITY_ODD if odd_parity else WIN32_PARITY_NONE
        dcb.StopBits = 0
        # fBinary, DTR and RTS on (as a POSIX open leaves them), no flow control.
        dcb.fBits = WIN32_DCB_BINARY | WIN32_DCB_DTR_ENABLE | WIN32_DCB_RTS_ENABLE
        if odd_parity:
            dcb.fBits |= WIN32_DCB_PARITY_ENABLE
        if not kernel32.SetCommState(handle, ctypes.byref(dcb)):
            self.close()
            raise OSError(ctypes.get_last_error(), f"SetCommState failed on {path}")
        # MAXDWORD, 0, 0: ReadFile returns immediately with whatever has arrived.
        timeouts = COMMTIMEOUTS(WIN32_MAXDWORD, 0, 0, 0, WIN32_WRITE_TIMEOUT_MS)
        kernel32.SetCommTimeouts(handle, ctypes.byref(timeouts))
        kernel32.PurgeComm(handle, WIN32_PURGE_TXCLEAR | WIN32_PURGE_RXCLEAR)

    def write(self, data: bytes) -> int:
        from ctypes import wintypes
        written = wintypes.DWORD(0)
        if not self._kernel32.WriteFile(self.handle, bytes(data), len(data), self._ctypes.byref(written), None):
            raise OSError(self._get_last_error(), "WriteFile failed")
        if written.value != len(data):
            raise OSError(f"serial write timed out with {len(data) - written.value} of {len(data)} bytes unsent")
        return written.value

    def read(self, size: int) -> bytes:
        from ctypes import wintypes
        buffer = self._ctypes.create_string_buffer(size)
        got = wintypes.DWORD(0)
        if not self._kernel32.ReadFile(self.handle, buffer, size, self._ctypes.byref(got), None):
            raise OSError(self._get_last_error(), "ReadFile failed")
        return buffer.raw[:got.value]

    def close(self) -> None:
        if self.handle is not None:
            self._kernel32.CloseHandle(self.handle)
            self.handle = None


def open_port(path: str, baud_rate: int = BAUD_RATE, odd_parity: bool = False):
    """Opens a serial port for the backend. Tests replace this with a simulated port."""
    if sys.platform == "win32":
        return _WindowsPort(path, baud_rate=baud_rate, odd_parity=odd_parity)
    return _PosixPort(path, baud_rate=baud_rate, odd_parity=odd_parity)


def no_serial_device_message() -> str:
    return (
        "No supported oximeter found (PO-400 over HID, or a USB-serial Contec model). "
        "Ensure the USB cable is plugged in and the device is powered ON."
    )


class SerialBackend:
    """USB-serial backend with the HID backends' interface (connect/write_report/read_report).

    Writes send a report's command bytes without its padding (`unpad_report`). Reads cut the
    incoming byte stream at quiet gaps, so a reply starts a "report" the way it does on HID
    and the engine's parsers work unchanged.
    """

    def __init__(self, device_path: str | None = None):
        self.device_path = device_path
        self._port = None
        self._pending = b""
        self._usb_id: tuple[str, str] | None = None
        self.model_string: str | None = None  # from the probe
        self.protocol = "po400"  # or "cms50f37": protocol B, a PO-250 (PROTOCOL_B.md, T-105)

    def connect(self) -> str:
        """Opens the port. Every port is probed first (`probe_any`): without --device, only a
        candidate that answers like an oximeter is used; a chosen port that does not answer is
        used anyway, with a warning. A port that answers in protocol B is used as a PO-250
        (`self.protocol` "cms50f37", T-105) unless it names itself CMS50* (CMS50F v3.7, CMS50I,
        CMS50H): those are refused with a clear message. Protocol B has no checksum and its
        opcodes overlap the PO-400's by coincidence (its `AA` is the PO-400's `FLASH_CLEAR`), so
        the protocol is never guessed: it is whatever the probe got an answer in."""
        if self.device_path:
            self._open(self.device_path)
            model, found = probe_any(self)
            self.model_string, self.protocol = model, found or "po400"
            if found == "cms50f37" and cms50f37.is_refused_model(model):
                self.close()  # a refused port must not leak the handle (T-110 #6)
                self._refuse_cms50f37(self.device_path, model)
            if found is None:
                print(f"⚠️ {self.device_path} did not answer like an oximeter; continuing because you chose it.")
            return self.device_path

        candidates = find_serial_candidates()
        if not candidates:
            raise RuntimeError(no_serial_device_message())
        chosen, answered, skipped, refused = None, [], [], None
        for port, vid, pid in candidates:
            other = SerialBackend(port)
            try:
                other._open(port)
            except Exception as error:
                skipped.append(f"{port} ({vid}:{pid}): {error}")
                continue
            try:
                model, found = probe_any(other)
            except Exception as error:  # e.g. a write timeout: skip this port (T-114 #3)
                other.close()
                print(f"Probing {port} ({vid}:{pid})... failed ({error}), skipped")
                skipped.append(f"{port} ({vid}:{pid}): {error}")
                continue
            if found is None:
                other.close()
                print(f"Probing {port} ({vid}:{pid})... not an oximeter, skipped")
                skipped.append(f"{port} ({vid}:{pid}) did not answer like an oximeter")
                continue
            if found == "cms50f37" and cms50f37.is_refused_model(model):
                other.close()
                print(f"Probing {port} ({vid}:{pid})... found a {model} (protocol B, not supported), skipped")
                if refused is None:
                    refused = (port, model)
                continue
            answered.append(port)
            if chosen is None:
                chosen = (other, port, vid, pid, model, found)
            else:
                other.close()
        if chosen is None:
            if refused is not None:
                self._refuse_cms50f37(*refused)
            hint = ""
            if any((vid.upper(), pid.upper()) == CP210X_USB_ID for _, vid, pid in candidates):
                hint = (
                    " (CP210x 10C4:EA60 did not answer at 115200 8N1; if this is an older "
                    "legacy 19200 8O1 Protocol A device or an unconfirmed PO-300, see "
                    "docs/CMS50_COMPATIBILITY.md)"
                )
            raise RuntimeError("No oximeter answered on the serial port(s) found: " + "; ".join(skipped) + hint)
        other, port, vid, pid, model, found = chosen
        self._port, other._port = other._port, None
        self.device_path, self._usb_id, self.model_string, self.protocol = port, (vid, pid), model, found
        if len(answered) > 1:
            print(f"Oximeters answered on {', '.join(answered)}; using {port}. Pick another with --device.")
        return port

    @staticmethod
    def _refuse_cms50f37(port: str, model: str | None) -> None:
        raise RuntimeError(
            f"Found a {model} device at {port}. It speaks protocol B, which fiedle400 supports "
            "only for the PO-250; CMS50F v3.7, CMS50I and CMS50H devices are not supported "
            "(see docs/CMS50_COMPATIBILITY.md)."
        )

    def _open(self, path: str) -> None:
        try:
            self._port = open_port(path)
            self._pending = b""
        except PermissionError as error:
            raise PermissionError(
                f"Permission denied accessing '{path}'. On Linux, add your user to the "
                "'dialout' group via sudo ./fiedle400_setup-udev.sh (then log out and in again)."
            ) from error
        except Exception as error:
            raise RuntimeError(f"Failed to open serial port '{path}': {error}") from error

    def is_connected(self) -> bool:
        return self._port is not None

    def write_report(self, report_bytes: bytes) -> int:
        if self._port is None:
            raise RuntimeError("Device is not connected.")
        data = unpad_report(report_bytes)
        if data:
            self._port.write(data)
        return len(report_bytes)  # what the engine handed in, as a HID write reports

    def write_raw(self, data: bytes) -> int:
        """Writes `data` exactly as given (protocol B's 9-byte requests end in `80` padding that
        `write_report`'s `unpad_report` would cut off, since `0x80` is itself a protocol-C opcode)."""
        if self._port is None:
            raise RuntimeError("Device is not connected.")
        self._port.write(bytes(data))
        return len(data)

    def read_report(self, max_bytes: int = REPORT_SIZE) -> bytes | None:
        if self._port is None:
            raise RuntimeError("Device is not connected.")
        if not self._pending:
            self._pending = self._port.read(READ_CHUNK_SIZE)
            if not self._pending:
                return None
            # Keep reading until the line goes quiet or a full report has arrived.
            while len(self._pending) < max_bytes:
                time.sleep(QUIET_GAP_SECONDS)
                more = self._port.read(READ_CHUNK_SIZE)
                if not more:
                    break
                self._pending += more
        out, self._pending = self._pending[:max_bytes], self._pending[max_bytes:]
        return out

    read_report_blocking = read_report_blocking

    def get_descriptor_info(self) -> dict:
        vid, pid = self._usb_id or (None, None)
        if vid is None and self.device_path:
            for port, candidate_vid, candidate_pid in find_serial_candidates():
                if port == self.device_path:
                    vid, pid = candidate_vid, candidate_pid
                    break
        return {
            "manufacturer": None,
            "product": None,
            "serial_number": None,
            "release_number": None,
            "bus_path": None,
            "hid_id": None,
            "hid_name": None,
            "vid_hex": vid,
            "pid_hex": pid,
            "metadata_source": f"USB-serial port {self.device_path} ({BAUD_RATE} baud)",
        }

    def close(self):
        if self._port is not None:
            try:
                self._port.close()
            except Exception:
                pass
            self._port = None
