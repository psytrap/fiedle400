"""Simulated PO-400 hardware for tests: a command-checking fake device and a Linux hidraw stand-in.

Two pieces, usable separately:

* ``FakeOximeter`` answers host commands by *replaying recorded device bytes*. It
  never invents a reply: a command it has no recording for is logged in
  ``unmatched`` and gets no answer, so the code under test sees a timeout, as it
  would on a device that ignored the command. It also logs every report the host
  sent (``sent``) so tests can assert on the bytes the code *sends*, and refuses
  to model any destructive opcode (``destructive`` records an attempt).

* ``HidrawSim`` makes the real ``LinuxHidrawBackend`` run against a FakeOximeter:
  a fake ``/sys/class/hidraw`` + ``/dev`` tree for ``find_pulsox_hid_devices()``,
  and a ``SOCK_SEQPACKET`` socket (message boundaries like a hidraw node, EAGAIN
  when empty) behind the file descriptor ``os.open`` returns. Replies are queued
  synchronously inside ``os.write``, so runs are deterministic. ``VirtualClock``
  replaces the engine's ``time`` so its 250 ms quiet periods cost nothing.

Where the recordings come from (``Trace``):

* ``Trace.from_pcap()`` -- the reference capture in ``analysis/``. It was made
  with the vendor tool, so it covers only the commands that tool sent: one
  session header, page 0 of the SpO2 and pulse series of session 1, the RTC, the
  user name and the live stream.
* ``Trace.from_json()`` -- a recording of the CLI's own traffic made on a real
  device with ``tests/capture_tools/record_exchange.py`` (read-only commands).
  ``tests/fixtures/cli-exchange.trace.json`` is such a recording (18 exchanges, a
  214-sample session); with it every command the CLI sends has a recorded answer.

``FakeOximeter(strict=True)`` makes "the last recording repeats" stop: a command asked
more often than it was recorded is logged as unmatched and gets no answer. Use it with a
complete recording, so a request the device never answered on the wire cannot be answered
with another request's data.

Commands are matched on their meaning, not their framing: a leading ``7D 81``
channel prefix, trailing padding (``0x80`` from the CLI, ``0x00`` from the vendor
tool) and checksum bytes are ignored, because the real device accepts both
dialects. Host checksums are *not* validated -- the device's behaviour there is
unverified and the CLI's ``9C 80 00`` reset does not carry the checksum the spec
lists, yet works on hardware.
"""

import collections
import errno
import json
import os
import random
import shutil
import socket
import tempfile
from collections.abc import Callable
from unittest import mock

from fiedle400.protocol import (
    Decompression,
    Framing,
    Opcode,
    ResponseHeader,
    Series,
    StorageSubcommand,
    calculate_checksum_7bit,
    cms50f37,
    manual,
)


def scrub_environment():
    """Remove the developer's FIEDLE400_*/PO400_* settings for one test.

    Use inside a `mock.patch.dict(os.environ, {})` (or `addCleanup` of one) so
    they are restored afterwards. Without it a developer who exports
    FIEDLE400_DEBUG=1 gets failures that CI never sees.
    """
    for key in [k for k in os.environ if k.startswith(("FIEDLE400_", "PO400_"))]:
        del os.environ[key]


REPORT_LENGTH = Framing.REPORT_LENGTH
HID_HEADER_PREFIX = bytes([Framing.HEADER_BYTE_0, Framing.HEADER_BYTE_1])
HID_REPORT_ID_ZERO = 0x00
HID_REPORT_WITH_ID_LENGTH = Framing.REPORT_LENGTH + 1
USB_ENDPOINT_OUT = 0x01
USB_ENDPOINT_IN = 0x81

COMMAND_ACK_STATUS = 0x70
COMMAND_ACK_FRAME = bytes([ResponseHeader.COMMAND_ACK, COMMAND_ACK_STATUS])
SESSION_INDEX_RESET_SUBCOMMAND = 0x80
SESSION_INDEX_NEXT_SUBCOMMAND = 0x01
SESSION_HEADER_LAST_FLAG = 0x40
ED_PAYLOAD_BYTES = Decompression.ED_SUBFRAME_MASK_BITS * 3  # 21 unmasked payload bytes per 30-byte 0xED subframe

MANUAL_SYNC_OPCODE = 0x80
SECTOR_QUERY_OPCODE = 0x94
SECTOR_QUERY_SAFE_ARG = 0x14

PROTOCOL_B_COMMAND_LENGTH = 9
PROTOCOL_B_ERASE_OPCODE = 0xAE
PROTOCOL_B_REPLY_USER_COUNT = 0x10
PROTOCOL_B_NO_SPO2 = Framing.SEVEN_BIT_MASK

# Opcodes that might change stored data. The vendor's real deletes are 0x9D with mode 0x7F
# (handled in command_key; PROTOCOL.md 3.13, T-037) for Auto-mode recordings, and 0xA1 for the
# Manual-mode one (PROTOCOL.md 3.14 G, T-072); `clear` sends both. 0xAA, 0x91..0x96 and the old
# clear's 0xAB/0xAC stay here as untested candidates. The simulator models none of them: an
# attempt is recorded in FakeOximeter.destructive and gets no reply. 0x94 is also the
# read-only sector query (`94 14`), so it only counts as destructive in any other form.
DESTRUCTIVE_OPCODES = frozenset([
    0x91, 0x92, 0x93, 0x95, 0x96,
    Opcode.FLASH_CLEAR, 0xAB, 0xAC,
    manual.DELETE_REQUEST,
])

# How many bytes after the opcode identify a command (checksum bytes excluded).
# Anything else is "unknown" and is never answered.
_KEY_ARGS = {
    MANUAL_SYNC_OPCODE: 0,
    Opcode.MODEL_QUERY: 0,
    Opcode.READ_RTC: 0,
    Opcode.SET_RTC: 0,
    SECTOR_QUERY_OPCODE: 0,                        # the next byte is only a checksum / clock value
    Opcode.DEVICE_INFO: 1,
    0x90: 1,
    Opcode.DATA_STREAM_QUERY: 1,
    Opcode.SESSION_INDEX_QUERY: 1,                 # sub-index / control byte
    Opcode.HARDWARE_INFO: 0,
    cms50f37.SESSION_TIME: 1,
    cms50f37.SESSION_DATA: 0,                      # device info, session select / download
    Opcode.SET_DEVICE_INFO: 2,
    Opcode.GEOMETRY_QUERY: 2,
    ResponseHeader.GEOMETRY_ALT: 2,
    manual.HEADER_QUERY: 1,
    manual.PULSE_REQUEST: 3,
    manual.SPO2_REQUEST: 3,                        # Manual mode: header, pulse / SpO2 series (mode, offset)
}


def command_key(report: bytes) -> tuple | None:
    """Reduce an outbound report to what the command *means*; None when unknown."""
    data = bytes(report)
    if len(data) > 2 and data[0] == Framing.HEADER_BYTE_0 and data[1] == Framing.HEADER_BYTE_1:
        data = data[2:]
    if not data:
        return None
    opcode = data[0]
    if opcode == Opcode.UNLOCK_HANDSHAKE:
        # 7D 81 A7 80 ... is the CLI's unlock; A7 00 / A7 01 is the Manual-mode block ack.
        return ("unlock",) if len(data) < 2 or data[1] == Framing.PADDING_BYTE else (opcode, data[1])
    if opcode in DESTRUCTIVE_OPCODES or (
        opcode == SECTOR_QUERY_OPCODE and len(data) > 1 and data[1] != SECTOR_QUERY_SAFE_ARG
    ):
        return ("destructive", opcode)
    if opcode == Opcode.STORAGE_READ:
        # Storage: init / ack carry only a mode (the vendor tool sends 8 bytes, the CLI 9);
        # a block read (mode 0x04) is identified by type, user, entry and the two offset bytes.
        # Mode 0x7F deletes recordings (PROTOCOL.md 3.13, T-037).
        if len(data) < 2:
            return None
        if data[1] == StorageSubcommand.DELETE:
            return ("destructive", opcode)
        return (opcode, data[1]) + (tuple(data[2:7]) if data[1] == StorageSubcommand.READ_BLOCK else ())
    if opcode not in _KEY_ARGS:
        return None
    size = _KEY_ARGS[opcode]
    return (opcode,) + tuple(data[1:1 + size])


class Trace:
    """Recorded exchanges: for each command key, the groups of reports the device sent back."""

    def __init__(self, source: str = ""):
        self.source = source
        self.groups: list[tuple[bytes, tuple | None, list[bytes]]] = []  # (raw out, key, [in reports])

    # -- building ---------------------------------------------------------
    def add(self, output: bytes, replies: list[bytes]) -> None:
        self.groups.append((bytes(output), command_key(output), [bytes(i) for i in replies]))

    @classmethod
    def from_pcap(cls, path: str) -> "Trace":
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "capture_tools"))
        from decode_pcap import parse_pcap_file  # noqa: E402
        trace = cls(source=os.path.basename(path))
        current: tuple[bytes, list[bytes]] | None = None
        for endpoint, payload in parse_pcap_file(path):
            if len(payload) != REPORT_LENGTH:
                continue  # USB setup / descriptor traffic, not HID reports
            if endpoint == USB_ENDPOINT_OUT:
                if current:
                    trace.add(*current)
                current = (payload, [])
            elif endpoint == USB_ENDPOINT_IN and current is not None:
                current[1].append(payload)
        if current:
            trace.add(*current)
        return trace

    @classmethod
    def from_json(cls, path: str) -> "Trace":
        with open(path, encoding="utf-8") as file:
            document = json.load(file)
        if document.get("format") != 1:
            raise ValueError(f"{path}: unsupported trace format {document.get('format')!r}")
        trace = cls(source=document.get("source", os.path.basename(path)))
        for group in document["exchanges"]:
            trace.add(bytes.fromhex(group["out"]), [bytes.fromhex(hex_text) for hex_text in group["in"]])
        return trace

    def to_json(self, path: str, note: str = "") -> None:
        document = {
            "format": 1,
            "source": self.source,
            "note": note,
            "exchanges": [{"out": sent.hex(), "in": [i.hex() for i in replies]} for sent, _, replies in self.groups],
        }
        with open(path, "w", encoding="utf-8") as file:
            json.dump(document, file, indent=1)
            file.write("\n")

    def with_header_samples(self, raw_samples: int) -> "Trace":
        """A copy whose 0xEC session headers announce ``raw_samples`` samples (to model a
        longer session than the recording holds; the data replies are unchanged)."""
        packed = bytes([
            raw_samples & Framing.SEVEN_BIT_MASK,
            (raw_samples >> Framing.SEVEN_BIT_SHIFT) & Framing.SEVEN_BIT_MASK,
            (raw_samples >> (Framing.SEVEN_BIT_SHIFT * 2)) & Framing.SEVEN_BIT_MASK,
            (raw_samples >> (Framing.SEVEN_BIT_SHIFT * 3)) & Framing.SEVEN_BIT_MASK,
        ])
        session_header_prefix = bytes([ResponseHeader.SESSION_INDEX])
        trace = Trace(source=self.source + f" (header: {raw_samples} raw samples)")
        for output, _, replies in self.groups:
            trace.add(output, [i[:10] + packed + i[14:] if i[:1] == session_header_prefix else i for i in replies])
        return trace

    # -- lookup -----------------------------------------------------------
    def responses(self, key: tuple) -> list[list[bytes]]:
        return [replies for _, k, replies in self.groups if k == key]

    def keys(self) -> list[tuple]:
        seen, output = set(), []
        for _, k, _ in self.groups:
            if k is not None and k not in seen:
                seen.add(k)
                output.append(k)
        return output


class FakeOximeter:
    """Protocol-aware fake: replays recorded replies, logs everything, invents nothing."""

    def __init__(self, trace: Trace, fault: Callable[[tuple, int, bytes], bytes | None] | None = None,
                 strict: bool = False):
        self.trace = trace
        self.strict = strict            # True: a command asked more often than it was recorded is unanswered
        self.fault = fault              # (key, index in reply, report) -> replacement report, or None to drop it
        self.sent: list[bytes] = []     # every report the host wrote, unmodified
        self.unmatched: list[bytes] = []
        self.destructive: list[bytes] = []
        self.unplugged = False
        self._seen = collections.Counter()
        self._inbox = collections.deque()

    def handle_output(self, report: bytes) -> None:
        report = bytes(report)
        self.sent.append(report)
        key = command_key(report)
        if key is not None and key[0] == "destructive":
            self.destructive.append(report)
            return
        groups = self.trace.responses(key) if key is not None else []
        if not groups:
            self.unmatched.append(report)
            return
        # The k-th time the same command is sent, answer with the k-th recording
        # (the last one repeats), so repeated queries behave as they did on the wire.
        if self.strict and self._seen[key] >= len(groups):
            self.unmatched.append(report)   # e.g. a page that was never recorded: do not invent it from the last one
            return
        group = groups[min(self._seen[key], len(groups) - 1)]
        self._seen[key] += 1
        for i, reply in enumerate(group):
            if self.fault is not None:
                reply = self.fault(key, i, reply)
                if reply is None:
                    continue
            self._inbox.append(reply)

    def poll(self) -> bytes | None:
        return self._inbox.popleft() if self._inbox else None

    def opcodes_sent(self) -> list[int]:
        output = []
        for report in self.sent:
            payload = report[2:] if report[:2] == HID_HEADER_PREFIX else report
            output.append(payload[0] if payload else -1)
        return output


class VirtualClock:
    """Stand-in for the ``time`` module: sleep() advances time instantly."""

    def __init__(self, start: float = 1_000_000.0):
        self.now = start

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(0.0, seconds)

    def patch(self):
        return mock.patch("fiedle400.engine.device.time", self)


UEVENT = (
    "DRIVER=hid-generic\n"
    "HID_ID=0003:000028E9:0000028A\n"
    "HID_NAME=Pulse Oximeter (simulated)\n"
    "HID_PHYS=usb-sim-1/input0\n"
    "HID_UNIQ=\n"
    "MODALIAS=hid:b0003g0001v000028E9p0000028A\n"
)


class HidrawSim:
    """Context manager: the real LinuxHidrawBackend talks to a FakeOximeter through a fake hidraw node."""

    NODE = "hidraw7"

    def __init__(self, fake: FakeOximeter, present: bool = True):
        self.fake = fake
        self.present = present
        self.open_flags: list[int] = []
        self.opened = 0
        self._temporary = None
        self._host = None
        self._device = None
        self._patches = []

    # -- paths ------------------------------------------------------------
    @property
    def device_path(self) -> str:
        return os.path.join(self._temporary, "dev", self.NODE)

    @property
    def sysfs_root(self) -> str:
        return os.path.join(self._temporary, "sys", "class", "hidraw")

    def _build_tree(self) -> None:
        usb = os.path.join(self._temporary, "sys", "devices", "pci0", "usb1", "1-1")
        hid_device = os.path.join(usb, "1-1:1.0", "0003:28E9:028A.0001")
        os.makedirs(hid_device)
        with open(os.path.join(hid_device, "uevent"), "w") as file:
            file.write(UEVENT)
        with open(os.path.join(usb, "manufacturer"), "w") as file:
            file.write("Contec Medical Systems (simulated)\n")
        with open(os.path.join(usb, "product"), "w") as file:
            file.write("Pulse Oximeter\n")
        node_directory = os.path.join(self.sysfs_root, self.NODE)
        os.makedirs(node_directory)
        os.symlink(hid_device, os.path.join(node_directory, "device"))
        os.makedirs(os.path.join(self._temporary, "dev"))
        with open(self.device_path, "w"):
            pass
        os.chmod(self.device_path, 0o666)

    # -- lifecycle --------------------------------------------------------
    def __enter__(self) -> "HidrawSim":
        from fiedle400 import hid_driver
        self._temporary = tempfile.mkdtemp(prefix="hidrawsim-")
        os.makedirs(self.sysfs_root, exist_ok=True)
        if self.present:
            self._build_tree()
        else:
            os.makedirs(os.path.join(self._temporary, "dev"))
        # SOCK_SEQPACKET keeps message boundaries and returns EAGAIN when empty,
        # which is what a non-blocking hidraw read does.
        self._host, self._device = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self._host.setblocking(False)
        # The device end does not block either: a reply larger than the socket buffer (a 12 h
        # Manual series is 533 reports) waits in _backlog and is fed as the host reads (T-117).
        self._device.setblocking(False)
        self._backlog = collections.deque()
        host_file_descriptor = self._host.fileno()
        real_open, real_read, real_write = os.open, os.read, os.write
        simulator = self

        def simulator_open(path, flags, *args, **kwargs):
            if os.fspath(path) == simulator.device_path:
                if simulator.fake.unplugged:
                    raise OSError(errno.ENODEV, "No such device", str(path))
                simulator.open_flags.append(flags)
                simulator.opened += 1
                return host_file_descriptor
            return real_open(path, flags, *args, **kwargs)

        def simulator_write(file_descriptor, data):
            if file_descriptor == host_file_descriptor:
                if simulator.fake.unplugged:
                    raise OSError(errno.ENODEV, "No such device")
                if len(data) != REPORT_LENGTH:
                    raise OSError(errno.EINVAL, f"hidraw sim expects {REPORT_LENGTH}-byte reports, got {len(data)}")
                simulator.fake.handle_output(data)
                while True:
                    report = simulator.fake.poll()
                    if report is None:
                        break
                    simulator._backlog.append(report)
                simulator._feed()
                return len(data)
            return real_write(file_descriptor, data)

        def simulator_read(file_descriptor, size):
            if file_descriptor == host_file_descriptor:
                if simulator.fake.unplugged:
                    raise OSError(errno.ENODEV, "No such device")
                simulator._feed()
            return real_read(file_descriptor, size)

        from fiedle400.engine import device as device_module
        self._patches = [
            mock.patch.object(hid_driver, "SYSFS_HIDRAW_ROOT", self.sysfs_root),
            mock.patch.object(hid_driver, "DEVICE_ROOT", os.path.join(self._temporary, "dev")),
            mock.patch.object(os, "open", simulator_open),
            mock.patch.object(os, "write", simulator_write),
            mock.patch.object(os, "read", simulator_read),
            # T-088: FakeOximeter/this socketpair aren't safe for a second thread to read from
            # concurrently -- tell SerialDeviceEngine not to start its background reader thread
            # even when a test drives real CLI code that asks for one.
            mock.patch.object(device_module, "SIMULATED_DEVICE_ACTIVE", True),
        ]
        for patcher in self._patches:
            patcher.start()
        return self

    def __exit__(self, *error) -> None:
        for patcher in reversed(self._patches):
            patcher.stop()
        for endpoint_socket in (self._host, self._device):
            try:
                endpoint_socket.close()
            except OSError:
                pass
        shutil.rmtree(self._temporary, ignore_errors=True)

    def _feed(self) -> None:
        """Moves waiting reports into the socket until it is full."""
        while self._backlog:
            try:
                self._device.send(self._backlog[0])
            except BlockingIOError:
                return
            self._backlog.popleft()

    # -- events -----------------------------------------------------------
    def unplug(self) -> None:
        """Cable pulled: the node disappears and any open handle starts failing with ENODEV."""
        self.fake.unplugged = True
        shutil.rmtree(os.path.join(self.sysfs_root, self.NODE), ignore_errors=True)
        try:
            os.unlink(self.device_path)
        except OSError:
            pass


# --------------------------------------------------------------------------
# A fake `hid` module, for HidBackend (Windows and macOS's real code path)
# --------------------------------------------------------------------------
#
# HidBackend never touches a kernel node directly -- it only ever calls plain
# Python methods on whatever `import hid` gives it: `hid.enumerate(vid, pid)`,
# then either `hid.Device(...)` (the ctypes-wrapper shape, apmorton/pyhidapi,
# PyPI package `hid`) or `hid.device()` + `.open_path()` (the cython shape,
# trezor/cython-hidapi, PyPI package `hidapi` -- what build-release.yml
# installs and what the shipped binary actually uses). Faking it needs no
# kernel/file-descriptor emulation at all, unlike HidrawSim above: it is
# exactly the same FakeOximeter behind a different, much thinner adapter.


class FakeHidDevice:
    """Stands in for a connected `hid.Device` / `hid.device` instance.

    Both object shapes converge on the same four calls once connected:
    write(bytes) -> int, read(n) -> bytes-like, close(), and a `nonblocking`
    attribute/method HidBackend sets but this fake does not need to act on
    (FakeOximeter.poll() never blocks).
    """

    def __init__(self, fake: FakeOximeter):
        self._fake = fake

    # cython-style (`hid.device()` then connect): both accepted, both no-ops
    # beyond recording that *a* path was used -- FakeOximeter does not care.
    def open_path(self, path) -> None:
        pass

    def open(self, vid: int, pid: int) -> None:
        pass

    def set_nonblocking(self, flag) -> None:
        pass

    def write(self, payload: bytes) -> int:
        payload = bytes(payload)
        # HidBackend.write_report prepends a 0x00 HID report-ID byte to every
        # unnumbered 64-byte report (PROTOCOL.md's reports carry no report ID
        # of their own). On real Windows/macOS hidapi that byte is consumed by
        # the HID transport before the data reaches the device's own report
        # buffer -- the firmware never sees it -- so it is stripped here too.
        # Getting the prepend condition wrong anywhere is not silently
        # tolerated: a mis-framed report fails command_key() and surfaces as
        # an entry in FakeOximeter.unmatched, exactly as an unanswered command
        # would.
        if len(payload) == HID_REPORT_WITH_ID_LENGTH and payload[0] == HID_REPORT_ID_ZERO:
            payload = payload[1:]
        self._fake.handle_output(payload)
        return len(payload)

    def read(self, max_bytes: int = Framing.REPORT_LENGTH):
        report = self._fake.poll()
        return bytes(report) if report else b""

    def close(self) -> None:
        pass


def make_fake_hid_module(fake: FakeOximeter, style: str = "cython", present: bool = True):
    """A `types.SimpleNamespace` standing in for the whole `hid` module.

    style:
      "cython" -- exposes `hid.device` (what PyPI `hidapi` provides; the shape
                  CI and the shipped binary actually use).
      "ctypes" -- exposes `hid.Device` (what PyPI `hid` provides).
    present: False makes `enumerate()` return [], as it would with no device
             attached or the wrong VID/PID -- HidBackend should then raise
             "no device found", not crash.

    Use with `unittest.mock.patch.dict(sys.modules, {"hid": make_fake_hid_module(...)})`,
    the same pattern tests/test_hid_driver.py already uses for its one-off mocks.
    """
    import types

    def _enumerate(vid: int, pid: int):
        if not present:
            return []
        return [{
            "path": b"fake-hid-path",
            "vendor_id": vid,
            "product_id": pid,
            "product_string": "Pulse Oximeter",
            "manufacturer_string": "",
        }]

    module = types.SimpleNamespace(enumerate=_enumerate)
    if style == "ctypes":
        module.Device = lambda *args, **kwargs: FakeHidDevice(fake)
    elif style == "cython":
        module.device = lambda: FakeHidDevice(fake)
    else:
        raise ValueError(f"unknown style: {style!r}")
    return module


# --- Long recordings (T-112) -------------------------------------------------------------------
#
# The recorded traces hold one 214 s recording, so nothing above can show what happens to a
# night-long download: offsets past 16383 (the 14 bits of the 9D 04 offset), dozens of replies
# per series, many recordings in the index. ``SyntheticOximeter`` answers the Auto-mode storage
# commands from generated data instead. The data is a cheap integer formula of (recording,
# second) that the Arduino emulator computes the same way (hardware/serial-emulator/emulator.h,
# `long_spo2` / `long_pulse`), so both can be checked against ``long_recording_values``.
#
# What is modelled on real behaviour (PROTOCOL.md 3.2, 3.5, tests/fixtures/probe.trace.json, and
# P118 2026-12-24 Session #2 capture): a 9D 04 read from offset k returns the series from sample k;
# offset == stored samples returns one frame of FF filler; the 7-bit third offset byte (bits
# 14..20) is confirmed on a real PO-400 (offsets 16384..20175). On the real PO-400, offset 0
# returned all 20,175 samples in a single reply; LONG_REPLY_SAMPLES = 600 is intentionally kept
# smaller in SyntheticOximeter to force multi-window requests past 16,383.

LONG_REPLY_SAMPLES = 600

# (user, entry, start, samples), psytrap 2026-11-05: "two 12 hour consecutive recordings,
# additionally 20 small sessions, all Auto mode". The second 12 h recording starts the second the
# first ends. The small ones sit on frame and reply edges: 1 and 2 samples, 26..28 (one byte
# pair per 2 samples, 21-byte frames), 59..61, 599..601 (LONG_REPLY_SAMPLES), 3599..3601, 2 h.
LONG_SESSIONS = (
    (1, 1, (26, 10, 30, 20, 0, 0), 43200),
    (1, 2, (26, 10, 31, 8, 0, 0), 43200),
    (1, 3, (26, 11, 1, 7, 5, 0), 1),
    (1, 4, (26, 11, 1, 13, 40, 12), 2),
    (1, 5, (26, 11, 1, 22, 15, 30), 7),
    (1, 6, (26, 11, 2, 7, 5, 0), 26),
    (1, 7, (26, 11, 2, 13, 40, 12), 27),
    (1, 8, (26, 11, 2, 22, 15, 30), 28),
    (1, 9, (26, 11, 3, 7, 5, 0), 59),
    (1, 10, (26, 11, 3, 13, 40, 12), 60),
    (1, 11, (26, 11, 3, 22, 15, 30), 61),
    (1, 12, (26, 11, 4, 7, 5, 0), 300),
    (1, 13, (26, 11, 4, 13, 40, 12), 599),
    (1, 14, (26, 11, 4, 22, 15, 30), 600),
    (1, 15, (26, 11, 5, 7, 5, 0), 601),
    (1, 16, (26, 11, 5, 13, 40, 12), 1200),
    (1, 17, (26, 11, 5, 22, 15, 30), 1800),
    (1, 18, (26, 11, 6, 7, 5, 0), 2700),
    (1, 19, (26, 11, 6, 13, 40, 12), 3599),
    (1, 20, (26, 11, 6, 22, 15, 30), 3600),
    (1, 21, (26, 11, 7, 7, 5, 0), 3601),
    (1, 22, (26, 11, 7, 13, 40, 12), 7200),
)


def _triangle(step: int, top: int) -> int:
    """0, 1, ..., top, top - 1, ..., 1, 0, 1, ...: values that move by one step at a time."""
    step %= 2 * top
    return step if step <= top else 2 * top - step


def long_spo2(recording: int, second: int) -> int:
    """SpO2 of recording `recording` (0-based) at `second`: 93..98 in steps of 1 every 41 s, with
    a 60 s dip of 7 points every 40 minutes. The steady stretches give whole frames of zero
    deltas. Neighbouring values differ by at most 7, so every pair fits one base (deltas 0..14)."""
    value = 93 + _triangle(second // 41 + recording * 3, 5)
    if (second + recording * 700) % 2400 < 60:
        value -= 7
    return value


def long_pulse(recording: int, second: int) -> int:
    """Pulse of recording `recording` (0-based) at `second`: 55..79 bpm in steps of 1 every 29 s."""
    return 55 + _triangle(second // 29 + recording * 5, 24)


def long_recording_values(recording: int):
    """(spo2 list, pulse list) of one LONG_SESSIONS recording."""
    samples = LONG_SESSIONS[recording][3]
    return ([long_spo2(recording, second) for second in range(samples)],
            [long_pulse(recording, second) for second in range(samples)])


def encode_series(values: list[int]) -> bytes:
    """The reassembled (8-bit) payload of one 9D 04 reply: base escapes `F_ F_`, two delta nibbles
    per byte (base minus value, 0..14), `F` filler after an odd last value, the FF FF terminator,
    then FF padding to whole 21-byte frames (PROTOCOL.md 3.5, the inverse of the detector)."""
    payload, base = bytearray(), None
    for index in range(0, len(values), 2):
        pair = values[index:index + 2]
        if max(pair) - min(pair) > 14:
            raise ValueError(f"values {pair} cannot share one base (deltas are 0..14)")
        if base is None or max(pair) > base or base - min(pair) > 14:
            base = max(pair)
            payload += bytes([
                Decompression.DYNAMIC_BASE_ESCAPE | (base >> Decompression.NIBBLE_SHIFT),
                Decompression.DYNAMIC_BASE_ESCAPE | (base & Decompression.NIBBLE_MASK),
            ])
        low = (base - pair[1]) if len(pair) == 2 else Decompression.NIBBLE_MASK
        payload.append(((base - pair[0]) << Decompression.NIBBLE_SHIFT) | low)
    payload += bytes([Decompression.EOF_TERMINATOR_BYTE, Decompression.EOF_TERMINATOR_BYTE])
    payload += bytes([Decompression.EOF_TERMINATOR_BYTE]) * (-len(payload) % ED_PAYLOAD_BYTES)
    return bytes(payload)


def ed_frames(series: int, payload: bytes) -> list[bytes]:
    """Cuts a reassembled payload into 30-byte `ED 04` frames: 7-bit data, MSB masks m0..m2,
    sequence from 0, 7-bit checksum."""
    out = []
    for sequence, start in enumerate(range(0, len(payload), ED_PAYLOAD_BYTES)):
        chunk = payload[start:start + ED_PAYLOAD_BYTES]
        masks = [0, 0, 0]
        for position, byte in enumerate(chunk):
            if byte & Framing.MSB_BIT:
                masks[position // Decompression.ED_SUBFRAME_MASK_BITS] |= 1 << (
                    position % Decompression.ED_SUBFRAME_MASK_BITS
                )
        frame = [
            ResponseHeader.STORED_DATA,
            Decompression.ED_STORED_SUBTYPE,
            series,
            sequence & Framing.SEVEN_BIT_MASK,
            (sequence >> Framing.SEVEN_BIT_SHIFT) & Framing.SEVEN_BIT_MASK,
        ] + masks + [b & Framing.SEVEN_BIT_MASK for b in chunk]
        frame.append(calculate_checksum_7bit(frame))
        out.append(bytes(frame))
    return out


def session_header(user: int, entry: int, start, samples: int, last: bool) -> bytes:
    """A 0xEC index entry as the reference capture shows it (PROTOCOL.md 3.2); byte 1 bit 6
    marks the last entry."""
    packed = [
        samples & Framing.SEVEN_BIT_MASK,
        (samples >> Framing.SEVEN_BIT_SHIFT) & Framing.SEVEN_BIT_MASK,
        (samples >> (Framing.SEVEN_BIT_SHIFT * 2)) & Framing.SEVEN_BIT_MASK,
        (samples >> (Framing.SEVEN_BIT_SHIFT * 3)) & Framing.SEVEN_BIT_MASK,
    ]
    frame = [
        ResponseHeader.SESSION_INDEX,
        SESSION_HEADER_LAST_FLAG if last else 0x00,
        user,
        entry,
    ] + list(start) + packed + list(b"user") + [0, 0]
    frame.append(calculate_checksum_7bit(frame))
    return bytes(frame)


def to_reports(stream: bytes) -> list[bytes]:
    """64-byte reports, frames running across report boundaries, the last one zero padded."""
    reports = [stream[start:start + REPORT_LENGTH] for start in range(0, len(stream), REPORT_LENGTH)]
    return [report + bytes(REPORT_LENGTH - len(report)) for report in reports]


class HidFramer:
    """Synthetic worst-case parser stress framer for 64-byte HID reports (T-117).

    Real PO-400 hidraw captures (cli-exchange, probe, P118 po400-long) pack 0xED frames tightly
    from byte 0 across 64-byte boundaries with zero inter-packet gaps and 0x00 trailing pad
    (matching ``to_reports()``). This framer instead prepends 0..63 0xFF fill bytes, inserts random
    fill runs of 1..``max_gap`` bytes between some packets (possibly crossing report boundaries),
    and pads the final report with 0xFF to stress-test the stream detector in
    ``test_preflight_long.py``. Packets are never split by fill. Seeded, so a failure
    repeats."""

    FILL = Decompression.EOF_TERMINATOR_BYTE

    def __init__(self, seed: int = 117, gap_chance: float = 0.25, max_gap: int = 80):
        self.random = random.Random(seed)
        self.gap_chance = gap_chance
        self.max_gap = max_gap
        self.lead_offsets: list[int] = []   # fill bytes before the first packet, per reply
        self.shared_reports = 0             # reports holding the start of two or more packets

    def reports(self, packets: list[bytes]) -> list[bytes]:
        lead = self.random.randint(0, REPORT_LENGTH - 1)
        self.lead_offsets.append(lead)
        stream, starts = bytearray([self.FILL] * lead), []
        for index, packet in enumerate(packets):
            starts.append(len(stream))
            stream += packet
            if index < len(packets) - 1 and self.random.random() < self.gap_chance:
                stream += bytes([self.FILL] * self.random.randint(1, self.max_gap))
        stream += bytes([self.FILL] * (-len(stream) % REPORT_LENGTH))
        per_report = collections.Counter(start // REPORT_LENGTH for start in starts)
        self.shared_reports += sum(1 for count in per_report.values() if count >= 2)
        return [bytes(stream[start:start + REPORT_LENGTH]) for start in range(0, len(stream), REPORT_LENGTH)]


class _SyntheticDevice:
    """What the synthetic devices share: an inbox of reports, the engine-level interface
    (`write_report` / `read_report`) and the FakeOximeter one (`handle_output` / `poll`), so
    the same device also sits behind HidrawSim and FakeHidDevice (T-117).

    Without a framer a reply's packets are packed from offset 0 and the last report is zero
    padded (`pad`); with a HidFramer they are packed as the real HID side can."""

    def __init__(self, framer: HidFramer | None = None):
        self.framer = framer
        self.sent: list[bytes] = []
        self.unmatched: list[bytes] = []     # FakeOximeter's interface; nothing is logged here
        self.destructive: list[bytes] = []
        self.unplugged = False
        self._inbox = collections.deque()

    def _emit(self, packets: list[bytes], pad=None) -> None:
        if self.framer is not None:
            self._inbox.extend(self.framer.reports(packets))
        elif pad is not None:
            self._inbox.extend(pad(packets))
        else:
            self._inbox.extend(to_reports(b"".join(packets)))

    def handle_output(self, report: bytes) -> None:
        self.write_report(report)

    def read_report(self, size: int = REPORT_LENGTH) -> bytes | None:
        return self._inbox.popleft() if self._inbox else None

    poll = read_report

    def close(self) -> None:
        pass


class SyntheticOximeter(_SyntheticDevice):
    """An engine-level device (`write_report` / `read_report`) holding LONG_SESSIONS.

    Answers the session index (9C 80, 9C 01) and the series reads (9D 04) from generated data;
    everything else gets no reply. Sends nothing on its own. `sent` logs every report written."""

    def __init__(self, sessions=LONG_SESSIONS, reply_samples: int = LONG_REPLY_SAMPLES,
                 framer: HidFramer | None = None):
        super().__init__(framer)
        self.sessions = sessions
        self.reply_samples = reply_samples
        self.offsets_read: list[tuple[int, int, int]] = []  # (entry, series, offset)
        self._slot = 0

    def write_report(self, report: bytes) -> int:
        report = bytes(report)
        self.sent.append(report)
        data = report[2:] if report[:2] == HID_HEADER_PREFIX else report
        if data[:2] == bytes([Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_RESET_SUBCOMMAND]):
            self._slot = 0
            self._emit([COMMAND_ACK_FRAME])
        elif data[:2] == bytes([Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_NEXT_SUBCOMMAND]):
            if self._slot < len(self.sessions):
                user, entry, start, samples = self.sessions[self._slot]
                self._slot += 1
                header = session_header(user, entry, start, samples, last=self._slot == len(self.sessions))
                self._emit([header])
        elif data[:2] == bytes([Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK]):
            self._answer_series_read(data)
        return len(report)

    def _answer_series_read(self, data: bytes) -> None:
        series, user, entry = data[2], data[3], data[4]
        offset = (
            data[5]
            | (data[6] << Framing.SEVEN_BIT_SHIFT)
            | (data[7] << (Framing.SEVEN_BIT_SHIFT * 2))
        )
        recording = next((index for index, session in enumerate(self.sessions)
                          if session[0] == user and session[1] == entry), None)
        if recording is None or series not in (Series.SPO2, Series.PULSE):
            return
        self.offsets_read.append((entry, series, offset))
        samples = self.sessions[recording][3]
        if offset > samples:
            return  # past the end marker the device sends nothing
        value = long_spo2 if series == Series.SPO2 else long_pulse
        end = min(samples, offset + self.reply_samples)
        values = [value(recording, second) for second in range(offset, end)]
        self._emit(ed_frames(series, encode_series(values)))


# --- Long Manual-mode recording (psytrap, 2026-11-05) ------------------------------------------
# "Manual recording just one 12 hour recording with finger out for an hour towards the end."
# A device in Manual mode lists no Auto recordings, so this is a second synthetic device. The
# finger is out for 3600 s from MANUAL_FINGER_OUT on; it comes back at a subframe boundary,
# because a subframe cannot become valid again after an invalid sample (PROTOCOL.md 3.14 F; what
# a real device does in the subframe where the finger comes back is unknown). It goes out in the
# middle of one. The Arduino emulator has the same data (emulator.h, `manual_spo2`).

MANUAL_START = (26, 11, 8, 21, 0, 0)
MANUAL_SAMPLES = 43200                                      # 1600 subframes of 27
MANUAL_FINGER_BACK = 1541 * manual.SAMPLES_PER_SUBFRAME     # 41607: 26 min 33 s before the end
MANUAL_FINGER_OUT = MANUAL_FINGER_BACK - 3600               # 38007, inside subframe 1407


def manual_finger_out(second: int) -> bool:
    return MANUAL_FINGER_OUT <= second < MANUAL_FINGER_BACK


def manual_spo2(second: int) -> int | None:
    """92..98 in steps of 1 every 37 s; None while the finger is out."""
    return None if manual_finger_out(second) else 92 + _triangle(second // 37, 6)


def manual_pulse(second: int) -> int | None:
    """60..90 bpm in steps of 1 every 23 s; None while the finger is out."""
    return None if manual_finger_out(second) else 60 + _triangle(second // 23, 30)


def manual_records() -> list[tuple[int | None, int | None]]:
    """(spo2, heart_rate) per second, as a download should return them."""
    return [(manual_spo2(second), manual_pulse(second)) for second in range(MANUAL_SAMPLES)]


def manual_header_frame(start=MANUAL_START, samples: int = MANUAL_SAMPLES) -> bytes:
    """`D0 kind YY MM DD hh mm ss 00 00 n0 n1 n2 chk` (PROTOCOL.md 3.14 A)."""
    frame = [
        manual.HEADER,
        0x00,
        *start,
        0,
        0,
        samples & Framing.SEVEN_BIT_MASK,
        (samples >> Framing.SEVEN_BIT_SHIFT) & Framing.SEVEN_BIT_MASK,
        (samples >> (Framing.SEVEN_BIT_SHIFT * 2)) & Framing.SEVEN_BIT_MASK,
    ]
    return bytes(frame + [calculate_checksum_7bit(frame)])


def manual_data_subframe(opcode: int, sequence: int, values: list[int | None]) -> bytes:
    """One `D3` (SpO2) / `D2` (pulse) subframe of 27 values (None = invalid): first value, then
    sign/magnitude delta nibbles; an invalid value is the nibble F, and every nibble after it is
    F too (the inverse of manual.decode_subframe). Payload bytes 5..18 are 7-bit-safe on the wire
    with their bit 7 MSBs packed into bytes 3..4 (PROTOCOL.md §3.14 F)."""
    invalid_nibble = manual.DELTA_SIGN_BIT | manual.DELTA_INVALID_MAGNITUDE
    nibbles, previous = [], values[0]
    for value in values[1:]:
        if previous is None or value is None:
            nibbles.append(invalid_nibble)
            previous = None
            continue
        delta = value - previous
        if not -6 <= delta <= 7:
            raise ValueError(f"delta {delta} does not fit a nibble")
        nibbles.append(delta if delta >= 0 else manual.DELTA_SIGN_BIT | -delta)
        previous = value
    payload = [manual.NO_PULSE if values[0] is None else values[0]]
    delta_nibble_count = manual.SAMPLES_PER_SUBFRAME - 1
    payload += [
        (nibbles[i] << manual.DELTA_NIBBLE_SHIFT) | nibbles[i + 1]
        for i in range(0, delta_nibble_count, 2)
    ]
    msb_lo = 0
    msb_hi = 0
    for i in range(manual.SUBFRAME_MSB_GROUP_SIZE):
        if payload[i] & Framing.MSB_BIT:
            msb_lo |= 1 << i
        if payload[i + manual.SUBFRAME_MSB_GROUP_SIZE] & Framing.MSB_BIT:
            msb_hi |= 1 << i
    body = [
        opcode,
        sequence & Framing.SEVEN_BIT_MASK,
        (sequence >> Framing.SEVEN_BIT_SHIFT) & Framing.SEVEN_BIT_MASK,
        msb_lo,
        msb_hi,
    ] + [b & Framing.SEVEN_BIT_MASK for b in payload]
    return bytes(body + [calculate_checksum_7bit(body)])


def _three_per_report(subframes: list[bytes]) -> list[bytes]:
    """Manual subframes as the reference capture packs them: three per report, zero padded."""
    reports = []
    for index in range(0, len(subframes), 3):
        report = b"".join(subframes[index:index + 3])
        reports.append(report + bytes(REPORT_LENGTH - len(report)))
    return reports


class SyntheticManualOximeter(_SyntheticDevice):
    """An engine-level device in Manual mode holding the 12 h Manual recording.

    No Auto recordings (9C 01 gets no reply). Answers `A0` with the header, `A3`/`A2 00 lo hi`
    by sending the series from that subframe on, three subframes per report, `A3`/`A2 7F` by
    dropping what is not read yet, and `A7 01`/`A7 00` with `D8`. `requests` logs each series
    request as (opcode, start subframe)."""

    def __init__(self, framer: HidFramer | None = None):
        super().__init__(framer)
        self.requests: list[tuple[int, int]] = []

    def write_report(self, report: bytes) -> int:
        report = bytes(report)
        self.sent.append(report)
        data = report[2:] if report[:2] == HID_HEADER_PREFIX else report
        if data[:2] == bytes([Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_RESET_SUBCOMMAND]):
            self._emit([COMMAND_ACK_FRAME])
        elif data[:2] == bytes([manual.HEADER_QUERY, 0x00]):
            self._emit([manual_header_frame()])
        elif (
            data[0] in (manual.PULSE_REQUEST, manual.SPO2_REQUEST)
            and len(data) > 3
            and data[1] == manual.SERIES_STOP_FLAG
        ):
            self._inbox.clear()
        elif data[0] in (manual.PULSE_REQUEST, manual.SPO2_REQUEST) and len(data) > 3 and data[1] == 0x00:
            start = data[2] | (data[3] << Framing.SEVEN_BIT_SHIFT)
            self.requests.append((data[0], start))
            self._send_series(data[0], start)
        elif data[0] == manual.BLOCK_ACK_REQUEST and len(data) > 1 and data[1] in (0x00, 0x01):
            ack = [manual.BLOCK_ACK, data[1], 0x00]
            self._emit([bytes(ack + [calculate_checksum_7bit(ack)])])
        return len(report)

    def _send_series(self, opcode: int, start: int) -> None:
        reply = manual.SPO2_DATA if opcode == manual.SPO2_REQUEST else manual.PULSE_DATA
        value = manual_spo2 if opcode == manual.SPO2_REQUEST else manual_pulse
        per_subframe = manual.SAMPLES_PER_SUBFRAME
        count = -(-MANUAL_SAMPLES // per_subframe)
        subframes = [
            manual_data_subframe(
                reply,
                sequence,
                [value(second) for second in range(sequence * per_subframe, (sequence + 1) * per_subframe)],
            )
            for sequence in range(start, count)
        ]
        self._emit(subframes, pad=_three_per_report)


# --- Long recordings on a PO-250 (protocol B over USB serial, T-117) ---------------------------
# psytrap, 2026-11-05: "Do such big test with po-250 on HWsim without the frame chunking." The
# PO-250 is a USB-serial device: no 64-byte reports, just a byte stream, so the port hands out
# whatever has arrived, a random number of bytes per read, and now and then nothing (the line
# pauses). Same 22 recordings as LONG_SESSIONS, plus 10 minutes without a reading in the first
# 12 h one. What is assumed: a last data frame with fewer than 3 samples left is filled with
# samples without a reading (the PO-250's own behaviour there is unknown; fiedle400 cuts the
# download at the announced length), and the A8 model answer (unknown on a real PO-250; None
# sends no answer, which fiedle400 takes as a PO-250).

PO250_NO_READING = (0, 30000, 30600)   # (recording, first second, end): finger out for 10 min


def po250_sample(recording: int, second: int) -> tuple[int | None, int | None]:
    """(SpO2, pulse) of a PO-250 recording at `second`; (None, None) without a reading."""
    index, first, end = PO250_NO_READING
    if recording == index and first <= second < end:
        return None, None
    return long_spo2(recording, second), long_pulse(recording, second)


def protocol_b_frame(code: int, data: list[int]) -> bytes:
    """A protocol-B reply frame: code, the high bits of the data, then the data with bit 7 set."""
    high = Framing.MSB_BIT
    for index, byte in enumerate(data):
        if byte & Framing.MSB_BIT:
            high |= 1 << index
    return bytes([code, high] + [Framing.MSB_BIT | (byte & Framing.SEVEN_BIT_MASK) for byte in data])


class SyntheticPo250Port:
    """A serial port (`write` / `read` / `close`, what `serial_port.open_port` returns) with a
    PO-250 behind it holding `sessions` (LONG_SESSIONS).

    Answers the protocol-B requests fiedle400 sends: `A7`/`A2` hello (`A7` also stops a running
    stream), `AD` users, `A8` model, `A3` count, `A4` length, `A5` start, `A6` data. Ignores the
    PO-x00 probe, as a protocol-B device does. `asked` logs (opcode, session) per request;
    `destructive` logs any `AA`/`AE`. Each read returns 1..`max_read` bytes, or with
    `pause_chance` none at all; seeded."""

    def __init__(self, sessions=LONG_SESSIONS, model: str | None = None, seed: int = 250,
                 max_read: int = 256, pause_chance: float = 0.05):
        self.sessions = sessions
        self.model = model
        self.random = random.Random(seed)
        self.max_read = max_read
        self.pause_chance = pause_chance
        self.written: list[bytes] = []
        self.asked: list[tuple[int, int]] = []
        self.destructive: list[bytes] = []
        self.read_sizes = collections.Counter()
        self.closed = False
        self._output = bytearray()
        self._stream_start = None   # where an A6 stream begins in _output, while it runs
        self._partial = b""

    def write(self, data: bytes) -> int:
        self.written.append(bytes(data))
        self._partial += bytes(data)
        while True:
            start = self._partial.find(HID_HEADER_PREFIX)
            if start < 0 or len(self._partial) - start < PROTOCOL_B_COMMAND_LENGTH:
                break
            command = self._partial[start:start + PROTOCOL_B_COMMAND_LENGTH]
            self._partial = self._partial[start + PROTOCOL_B_COMMAND_LENGTH:]
            self._answer(command[2], command[4] & Framing.SEVEN_BIT_MASK, command)
        self._partial = self._partial[-(PROTOCOL_B_COMMAND_LENGTH - 1):]
        return len(data)

    def _answer(self, opcode: int, session: int, command: bytes) -> None:
        self.asked.append((opcode, session))
        if opcode in (Opcode.FLASH_CLEAR, PROTOCOL_B_ERASE_OPCODE):
            self.destructive.append(command)
            return
        if opcode == cms50f37.HELLO1 and self._stream_start is not None:
            del self._output[self._stream_start:]   # stop the stored-data stream
            self._stream_start = None
        out = b""
        if opcode in (cms50f37.HELLO1, cms50f37.HELLO2):
            out = protocol_b_frame(cms50f37.REPLY_HELLO, [])
        elif opcode == cms50f37.USER_COUNT:
            out = protocol_b_frame(PROTOCOL_B_REPLY_USER_COUNT, [1])
        elif opcode == cms50f37.MODEL and self.model is not None:
            name = self.model.encode("ascii").ljust(12, b" ")
            out = (
                protocol_b_frame(cms50f37.REPLY_MODEL, [0] + list(name[:6]))
                + protocol_b_frame(cms50f37.REPLY_MODEL, [1] + list(name[6:12]))
            )
        elif opcode == cms50f37.SESSION_COUNT:
            out = protocol_b_frame(cms50f37.REPLY_COUNT, [0, len(self.sessions)])
        elif opcode in (cms50f37.SESSION_LENGTH, cms50f37.SESSION_TIME, cms50f37.SESSION_DATA) and session < len(self.sessions):
            _, _, start, samples = self.sessions[session]
            if opcode == cms50f37.SESSION_LENGTH:
                length = samples * cms50f37.BYTES_PER_SAMPLE
                out = protocol_b_frame(
                    cms50f37.REPLY_LENGTH,
                    [0, 0] + [(length >> shift) & 0xFF for shift in (0, 8, 16, 24)],
                )
            elif opcode == cms50f37.SESSION_TIME:
                year, month, day, hour, minute, second = start
                out = (
                    protocol_b_frame(cms50f37.REPLY_DATE, [0, 0, 20, year, month, day])
                    + protocol_b_frame(cms50f37.REPLY_TIME, [0, 0, hour, minute, second, 0])
                )
            else:
                self._stream_start = len(self._output)
                out = self._stream(session, samples)
        self._output += out

    @staticmethod
    def _stream(recording: int, samples: int) -> bytes:
        stream = bytearray()
        for first in range(0, samples, 3):
            data = []
            for second in range(first, first + 3):
                spo2, pulse = po250_sample(recording, second) if second < samples else (None, None)
                data += [PROTOCOL_B_NO_SPO2, cms50f37.INVALID_PULSE] if spo2 is None else [spo2, pulse]
            stream += protocol_b_frame(cms50f37.REPLY_DATA, data)
        return bytes(stream)

    def read(self, size: int) -> bytes:
        if not self._output or self.random.random() < self.pause_chance:
            return b""
        count = self.random.randint(1, min(size, self.max_read))
        out = bytes(self._output[:count])
        del self._output[:count]
        if self._stream_start is not None:
            self._stream_start = max(0, self._stream_start - count)
        self.read_sizes[len(out)] += 1
        return out

    def opcodes(self) -> list[int]:
        return [opcode for opcode, _ in self.asked]

    def close(self) -> None:
        self.closed = True
