"""Mock-hardware tests for the USB-serial transport and model detection (T-101, T-104).

Nobody on the project owns a serial model, so the device here is the same FakeOximeter that
replays the PO-400's recorded replies (tests/hwsim.py). SpO2 Assistant sends the PO-400's
command frames over serial unchanged (PROTOCOL.md §5), which is what makes that a fair
stand-in. The fake port hands the replies over in small pieces with a quiet gap between
replies, so these tests also prove SerialBackend puts reports back together from a byte
stream. They cannot prove how a real PO-250/PO-300 answers (T-102).
"""

import collections
import contextlib
import io
import os
import shutil
import sys
import tempfile
import types
import unittest
from datetime import datetime
from unittest import mock

try:  # POSIX only; the Windows CI job skips the pty test
    import pty
    import termios
except ImportError:
    pty = termios = None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_hwsim_realtrace as rt  # noqa: E402
from hwsim import (  # noqa: E402
    COMMAND_ACK_FRAME,
    HID_HEADER_PREFIX,
    MANUAL_SYNC_OPCODE,
    PROTOCOL_B_COMMAND_LENGTH,
    PROTOCOL_B_REPLY_USER_COUNT,
    FakeOximeter,
    Trace,
    VirtualClock,
    make_fake_hid_module,
    protocol_b_frame,
    scrub_environment,
)

from fiedle400 import cli, device_helpers, protocol, serial_port  # noqa: E402
from fiedle400.engine import SerialDeviceEngine  # noqa: E402
from fiedle400.engine import cms50f37 as engine_b  # noqa: E402
from fiedle400.hid_driver import PulsoxHidDevice, _uevent_matches  # noqa: E402
from fiedle400.protocol import (  # noqa: E402
    Framing,
    Opcode,
    ResponseHeader,
    manual,
)
from fiedle400.protocol import cms50f37 as protocol_b  # noqa: E402
from fiedle400.protocol.commands import (  # noqa: E402
    UNLOCK_SUBFRAME_PADDING,
    build_session_page_command,
)


class FakeSerialPort:
    """A serial port wired to a FakeOximeter: writes go in, replies come out `chunk` bytes at a time.

    Replies are one continuous byte stream, cut wherever `chunk` falls, as a UART delivers
    them. A read returns nothing only once everything sent so far has been read.
    """

    def __init__(self, fake: FakeOximeter, chunk: int = 7):
        self.fake = fake
        self.chunk = chunk
        self.written = []
        self.closed = False
        self._stream = b""

    def write(self, data: bytes) -> int:
        self.written.append(bytes(data))
        self.fake.handle_output(data)
        return len(data)

    def read(self, size: int) -> bytes:
        while len(self._stream) < size:
            report = self.fake.poll()
            if report is None:
                break
            self._stream += bytes(report)
        k = min(size, self.chunk)
        output, self._stream = self._stream[:k], self._stream[k:]
        return output

    def close(self) -> None:
        self.closed = True


MODEL_REPLY = bytes.fromhex("f135304620202020203c") + bytes(54)  # the PO-400's real "50F" answer
# "EMU-300" (the serial emulator's placeholder model string, T-104/T-101): its checksum byte,
# 0x38 ('8'), is alphanumeric, unlike "50F"'s ('<', filtered out) -- it would leak into
# info.hardware_id if the model slice ever grew back to include the checksum byte.
EMU300_MODEL_REPLY = bytes.fromhex("f1454d552d3330302038") + bytes(54)


def probed_trace(model_reply: bytes = MODEL_REPLY) -> Trace:
    """The PO-400 trace plus one more unlock and `81 01` exchange: the connect probe asks once
    before the commands the trace recorded."""
    trace = Trace.from_json(rt.FIXTURE)
    trace.add(protocol.Commands.unlock_handshake(), [])
    trace.add(protocol.Commands.build_hid(Opcode.MODEL_QUERY, [0x01]), [model_reply])
    return trace


class SerialCase(unittest.TestCase):
    chunk = 7
    model_reply = MODEL_REPLY

    def setUp(self):
        self.fake = FakeOximeter(probed_trace(self.model_reply), strict=True)
        self.port = FakeSerialPort(self.fake, chunk=self.chunk)
        for patcher in (
            mock.patch.object(serial_port, "open_port", lambda path: self.port),
            mock.patch.object(serial_port, "find_serial_candidates",
                              lambda: [("/dev/ttyUSB0", "10C4", "EA60")]),
            mock.patch("fiedle400.engine.device.SIMULATED_DEVICE_ACTIVE", True),
            VirtualClock().patch(),
            mock.patch.object(serial_port, "time", VirtualClock()),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def connect(self) -> SerialDeviceEngine:
        device = PulsoxHidDevice(backend="serial")
        device.connect()
        self.addCleanup(device.close)
        return SerialDeviceEngine(device)

    def assert_fully_answered(self):
        self.assertEqual([report.hex()[:24] for report in self.fake.unmatched], [])
        self.assertEqual(self.fake.destructive, [])


class TestUnpadReport(unittest.TestCase):
    def test_framed_command_loses_its_0x80_padding(self):
        report = protocol.Commands.build_hid(Opcode.MODEL_QUERY, [0x01])
        self.assertEqual(len(report), Framing.REPORT_LENGTH)
        self.assertEqual(
            serial_port.unpad_report(report),
            bytes([Framing.HEADER_BYTE_0, Framing.HEADER_BYTE_1, Opcode.MODEL_QUERY, 0x01]),
        )

    def test_unlock_keeps_its_inner_0x80_bytes(self):
        output = serial_port.unpad_report(protocol.Commands.unlock_handshake())
        self.assertEqual(
            output[-3:],
            bytes([Framing.HEADER_BYTE_0, Framing.HEADER_BYTE_1, Opcode.STORAGE_NEGOTIATION]),
        )
        self.assertIn(bytes([Framing.PADDING_BYTE] * UNLOCK_SUBFRAME_PADDING), output)

    def test_bare_command_keeps_its_checksum(self):
        command = bytes.fromhex("9d7f7f7f7f000019")
        self.assertEqual(serial_port.unpad_report(command + bytes(Framing.REPORT_LENGTH - len(command))), command)

    def test_a_zero_checksum_is_kept(self):
        # 0x80 alone sums to 0 mod 128, so its checksum byte is 0x00 and must not be cut.
        self.assertEqual(
            serial_port.unpad_report(bytes([MANUAL_SYNC_OPCODE]) + bytes(Framing.REPORT_LENGTH - 1)),
            bytes([MANUAL_SYNC_OPCODE, 0x00]),
        )

    def test_serial_paths_are_recognised(self):
        for path in ("/dev/ttyUSB0", "/dev/ttyACM1", "COM3", "/dev/cu.SLAB_USBtoUART"):
            self.assertTrue(serial_port.is_serial_path(path), path)
        for path in (None, "/dev/hidraw0", "fake-hid-path", "COMPUTER"):
            self.assertFalse(serial_port.is_serial_path(path), path)


class TestDiscovery(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "builds a symlinked sysfs tree")
    def test_linux_finds_a_cp210x_tty_and_skips_others(self):
        temporary_directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, temporary_directory)
        tty_root = os.path.join(temporary_directory, "class", "tty")
        for node, vid, pid in (("ttyUSB0", "10c4", "ea60"), ("ttyUSB1", "0403", "6001")):
            usb = os.path.join(temporary_directory, "devices", node + "-usb")
            iface = os.path.join(usb, "1-1:1.0", node)
            os.makedirs(iface)
            for name, value in (("idVendor", vid), ("idProduct", pid)):
                with open(os.path.join(usb, name), "w") as file:
                    file.write(value + "\n")
            os.makedirs(os.path.join(tty_root, node))
            os.symlink(iface, os.path.join(tty_root, node, "device"))
        with mock.patch.object(serial_port, "SYSFS_TTY_ROOT", tty_root):
            self.assertEqual(serial_port._linux_candidates(), [("/dev/ttyUSB0", "10C4", "EA60")])

    def test_windows_reads_the_port_name_from_the_registry(self):
        tree = {r"SYSTEM\CurrentControlSet\Enum\USB\VID_0483&PID_5740": {"5&1a2b": "COM7"}}

        def open_key(root, path):
            if isinstance(root, dict):
                instance = path.split("\\")[0]
                if instance not in root:
                    raise OSError(path)
                return {"PortName": root[instance]}
            if path not in tree:
                raise OSError(path)
            return tree[path]

        def enum_key(key, i):
            names = list(key)
            if i >= len(names):
                raise OSError("no more")
            return names[i]

        winreg = types.SimpleNamespace(HKEY_LOCAL_MACHINE="HKLM", OpenKey=open_key, EnumKey=enum_key,
                                       QueryValueEx=lambda key, name: (key[name], 1))
        self.assertEqual(serial_port._windows_candidates(winreg), [("COM7", "0483", "5740")])

    def test_windows_skips_remembered_ports_that_are_not_present(self):
        """The USB Enum keys also keep devices unplugged long ago; SERIALCOMM lists what exists now."""
        tree = {r"SYSTEM\CurrentControlSet\Enum\USB\VID_10C4&PID_EA60": {"old": "COM4", "new": "COM9"}}
        present = [("\\Device\\Silabser0", "COM9", 1)]

        def open_key(root, path):
            if path == r"HARDWARE\DEVICEMAP\SERIALCOMM":
                return "SERIALCOMM"
            if isinstance(root, dict):
                return {"PortName": root[path.split("\\")[0]]}
            if path not in tree:
                raise OSError(path)
            return tree[path]

        def enum_key(key, i):
            if i >= len(key):
                raise OSError("no more")
            return list(key)[i]

        def enum_value(key, i):
            if i >= len(present):
                raise OSError("no more")
            return present[i]

        winreg = types.SimpleNamespace(HKEY_LOCAL_MACHINE="HKLM", OpenKey=open_key, EnumKey=enum_key,
                                       EnumValue=enum_value, QueryValueEx=lambda key, name: (key[name], 1))
        self.assertEqual(serial_port._windows_candidates(winreg), [("COM9", "10C4", "EA60")])

    def test_both_spo2_assistant_hid_ids_match(self):
        self.assertTrue(_uevent_matches("HID_ID=0003:000028E9:0000028A\n"))
        self.assertTrue(_uevent_matches("HID_ID=0003:00000483:00005751\n"))
        self.assertFalse(_uevent_matches("HID_ID=0003:0000046D:0000C52B\n"))


@unittest.skipUnless(pty is not None and hasattr(pty, "openpty"), "needs a pseudo-terminal")
class TestPosixPort(unittest.TestCase):
    """The real termios setup, against a pty instead of a USB serial adapter."""

    def test_raw_115200_and_bytes_pass_unchanged(self):
        master, slave = pty.openpty()
        path = os.ttyname(slave)
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        port = serial_port._PosixPort(path)
        self.addCleanup(port.close)
        attributes = termios.tcgetattr(port.file_descriptor)
        self.assertEqual(attributes[4], termios.B115200)
        self.assertEqual(attributes[3] & termios.ICANON, 0)
        self.assertEqual(attributes[3] & termios.ECHO, 0)
        self.assertEqual(port.read(Framing.REPORT_LENGTH), b"")  # non-blocking: nothing there yet
        frame = bytes([Framing.HEADER_BYTE_0, Framing.HEADER_BYTE_1, Opcode.UNLOCK_HANDSHAKE, Framing.PADDING_BYTE, 0x0D, 0x0A, 0x11])
        port.write(frame)
        self.assertEqual(os.read(master, Framing.REPORT_LENGTH), frame)
        os.write(master, COMMAND_ACK_FRAME + bytes([0x0D, 0x00]))
        got = b""
        for _ in range(100):
            got += port.read(Framing.REPORT_LENGTH)
            if len(got) >= 4:
                break
        self.assertEqual(got, COMMAND_ACK_FRAME + bytes([0x0D, 0x00]))


class TestReviewFixes(unittest.TestCase):
    """Defects found in the 0036 code review (2026-10-29), each pinned by a test."""

    def test_posix_write_retries_short_writes_and_eagain(self):
        port = serial_port._PosixPort.__new__(serial_port._PosixPort)
        port.file_descriptor = 99
        calls = []

        def fake_write(file_descriptor, view):
            calls.append(bytes(view))
            if len(calls) == 1:
                return 3                      # short write
            if len(calls) == 2:
                raise BlockingIOError()       # output buffer full
            return len(view)

        with mock.patch.object(serial_port.os, "write", fake_write), \
                mock.patch.object(serial_port, "time", VirtualClock()):
            self.assertEqual(port.write(b"0123456789"), 10)
        self.assertEqual(calls, [b"0123456789", b"3456789", b"3456789"])

    def test_probe_does_not_hang_on_a_device_that_keeps_streaming(self):
        backend = mock.MagicMock()
        backend.read_report.side_effect = [MODEL_REPLY] + [bytes([ResponseHeader.LIVE_STREAM, 0x01, 0x02])] * 1000
        with mock.patch.object(serial_port, "time", VirtualClock()):
            self.assertEqual(serial_port.probe_model(backend), "50F")
        self.assertLess(backend.read_report.call_count, 20)

    def test_hid_without_a_path_opens_the_ids_it_enumerated(self):
        from fiedle400 import hid_driver
        opened = []

        class Dev:
            def open(self, vid, pid):
                opened.append((vid, pid))

            def set_nonblocking(self, flag):
                pass

        def enumerate_(vid, pid):
            if (vid, pid) == (0x0483, 0x5751):
                return [{"vendor_id": vid, "product_id": pid}]  # no "path" key
            return []

        hid = types.SimpleNamespace(enumerate=enumerate_, device=Dev)
        with mock.patch.dict(sys.modules, {"hid": hid}):
            path = hid_driver.HidBackend().connect()
        self.assertEqual(opened, [(0x0483, 0x5751)])
        self.assertEqual(path, "hid:0483:5751")


class TestSerialFlows(SerialCase):
    def test_sessions_and_download_over_serial(self):
        engine = self.connect()
        sessions = engine.list_sessions()
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].record_count, 214)
        with contextlib.redirect_stdout(io.StringIO()):
            records = engine.download_session(sessions[0])
        self.assertEqual(len(records), 214)
        self.assert_fully_answered()

    def test_no_padding_reaches_the_line(self):
        engine = self.connect()
        engine.list_sessions()
        self.assertTrue(self.port.written)
        for data in self.port.written:
            self.assertLess(len(data), Framing.REPORT_LENGTH)
            if data[:2] == HID_HEADER_PREFIX:
                self.assertNotEqual(data[-1], Framing.PADDING_BYTE)

    def test_model_string_comes_from_the_device(self):
        engine = self.connect()
        info = engine.read_device_info()["device_info"]
        self.assertEqual(info.hardware_id, "50F")


class TestModelStringChecksumByteIsNotPartOfTheModel(SerialCase):
    """Found testing against the real serial emulator (T-102): the model slice used to be one
    byte too wide and included the checksum byte, invisible with "50F" (its checksum filters
    out as non-alphanumeric) but not with a model string whose checksum happens to be alnum."""
    model_reply = EMU300_MODEL_REPLY

    def test_model_string_comes_from_the_device(self):
        engine = self.connect()
        info = engine.read_device_info()["device_info"]
        self.assertEqual(info.hardware_id, "EMU-300")


class TestSerialFlowsByteByByte(TestSerialFlows):
    """The same flows when the port hands over one byte per read."""
    chunk = 1


def run_cli(argv, fake_module=None):
    output, error_output = io.StringIO(), io.StringIO()
    mods = {"hid": fake_module} if fake_module is not None else {}
    with mock.patch.dict(sys.modules, mods), mock.patch.dict(os.environ), \
            contextlib.redirect_stdout(output), contextlib.redirect_stderr(error_output):
        scrub_environment()
        try:
            cli.main(argv)
            exit_code = 0
        except SystemExit as error:
            exit_code = error.code or 0
    return exit_code, output.getvalue(), error_output.getvalue()


class TestCliOverSerial(SerialCase):
    def test_a_serial_device_path_picks_the_serial_backend(self):
        exit_code, output, error_output = run_cli(["sessions", "--device", "/dev/ttyUSB0"])
        self.assertEqual(exit_code, 0, output + error_output)
        self.assertIn("214", output)

    def test_falls_back_to_serial_when_no_hid_device_is_found(self):
        no_hid = make_fake_hid_module(FakeOximeter(rt.real_trace()), present=False)
        with mock.patch("fiedle400.hid_driver.resolve_default_backend", return_value="hid"):
            exit_code, output, error_output = run_cli(["sessions"], no_hid)
        self.assertEqual(exit_code, 0, output + error_output)
        self.assertIn("/dev/ttyUSB0", output)

    def test_info_names_the_model_transport_and_usb_id(self):
        exit_code, output, error_output = run_cli(["info", "--backend", "serial"])
        self.assertEqual(exit_code, 0, output + error_output)
        self.assertRegex(output, r"Detected Model\s*: Pulox PO-400  \(USB serial, 10C4:EA60\)")
        self.assertIn("USB serial (115200 baud)", output)

    def test_clear_is_refused_on_a_serial_device(self):
        exit_code, output, error_output = run_cli(["clear", "--backend", "serial", "--yes"])
        self.assertEqual(exit_code, 1)
        self.assertIn("only enabled for the PO-400", output)
        self.assertEqual(self.fake.destructive, [])
        # Only the connect probe went out (unlock, model query); no erase command.
        self.assertEqual(self.fake.opcodes_sent(), [Opcode.UNLOCK_HANDSHAKE, Opcode.MODEL_QUERY])

    def test_selftest_with_serial_path_uses_only_serial_backend(self):
        args = types.SimpleNamespace(device="/dev/ttyACM1", backend=None, verbose=0)
        buffer = io.StringIO()
        with mock.patch.object(cli, "_run_backend_checks", return_value=[("Connect", True, "/dev/ttyACM1")]) as run_checks, \
                mock.patch("fiedle400.hid_driver.find_pulsox_hid_devices") as find_hid, \
                contextlib.redirect_stdout(buffer):
            exit_code = cli.command_selftest(args)
        self.assertEqual(exit_code, 0)
        run_checks.assert_called_once_with("serial", "/dev/ttyACM1", verbose=0)
        find_hid.assert_not_called()
        self.assertIn("Running selftest on backend 'serial'", buffer.getvalue())


class ScriptedPort:
    """A serial port that answers every write with fixed bytes (or nothing)."""

    def __init__(self, reply: bytes = b""):
        self.reply = reply
        self.written = []
        self.closed = False
        self._output = b""

    def write(self, data: bytes) -> int:
        self.written.append(bytes(data))
        if data[-2:] == b"\x81\x01":  # the model query
            self._output += self.reply
        return len(data)

    def read(self, size: int) -> bytes:
        output, self._output = self._output[:size], self._output[size:]
        return output

    def close(self) -> None:
        self.closed = True


class Cms50f37Port:
    """A serial port that answers protocol B's discovery (PROTOCOL_B.md §1, T-105): `0C 80` to
    the hello (`A7`/`A2`), a `0x10` frame to the user count (`AD`) and two `0x02` frames to the
    model query (`A8`), every byte after the code with bit 7 set. Silent to the PO-x00 model
    query (`81 01`), as a protocol-B device is."""

    def __init__(self, model: str = "CMS50F"):
        self.model = model
        self.written = []
        self.closed = False
        self._output = b""

    def write(self, data: bytes) -> int:
        self.written.append(bytes(data))
        if len(data) == PROTOCOL_B_COMMAND_LENGTH and data[:2] == HID_HEADER_PREFIX:
            if data[2] in (protocol_b.HELLO1, protocol_b.HELLO2):
                self._output += bytes([protocol_b.REPLY_HELLO, Framing.MSB_BIT])
            elif data[2] == protocol_b.USER_COUNT:
                self._output += bytes([PROTOCOL_B_REPLY_USER_COUNT, Framing.MSB_BIT, Framing.MSB_BIT | 0x01])
            elif data[2] == protocol_b.MODEL:
                name = self.model.encode("ascii").ljust(12, b" ")
                self._output += (
                    bytes([protocol_b.REPLY_MODEL, Framing.MSB_BIT, Framing.MSB_BIT])
                    + bytes(byte | Framing.MSB_BIT for byte in name[:6])
                    + bytes([protocol_b.REPLY_MODEL, Framing.MSB_BIT, Framing.MSB_BIT | 0x01])
                    + bytes(byte | Framing.MSB_BIT for byte in name[6:])
                )
        return len(data)

    def read(self, size: int) -> bytes:
        output, self._output = self._output[:size], self._output[size:]
        return output

    def close(self) -> None:
        self.closed = True


class TestProbe(unittest.TestCase):
    """The connect probe (psytrap, 2026-10-29): a port is only used if it answers like an oximeter."""

    def setUp(self):
        self.clock = VirtualClock()
        patcher = mock.patch.object(serial_port, "time", self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def connect(self, ports, candidates, device=None):
        output = io.StringIO()
        with mock.patch.object(serial_port, "open_port", lambda path: ports[path]), \
                mock.patch.object(serial_port, "find_serial_candidates", lambda: candidates), \
                contextlib.redirect_stdout(output):
            backend = serial_port.SerialBackend(device)
            try:
                path = backend.connect()
            except RuntimeError as error:
                return None, backend, str(error) + output.getvalue()
        return path, backend, output.getvalue()

    def test_valid_model_frame(self):
        self.assertEqual(serial_port.find_model_frame(b"\x00" + MODEL_REPLY), "50F")
        bad = bytearray(MODEL_REPLY)
        bad[9] ^= 1
        self.assertIsNone(serial_port.find_model_frame(bytes(bad)))
        self.assertIsNone(serial_port.find_model_frame(bytes.fromhex("f1010203040506070809")))  # not ASCII

    def test_silent_garbage_and_bad_checksum_ports_are_skipped(self):
        bad = bytearray(MODEL_REPLY)
        bad[9] ^= 1
        ports = {"/dev/ttyUSB0": ScriptedPort(), "/dev/ttyUSB1": ScriptedPort(b"hello world\r\n" * 5),
                 "/dev/ttyUSB2": ScriptedPort(bytes(bad)), "/dev/ttyUSB3": ScriptedPort(MODEL_REPLY)}
        candidates = [(port_path, "10C4", "EA60") for port_path in sorted(ports)]
        path, backend, output = self.connect(ports, candidates)
        self.assertEqual(path, "/dev/ttyUSB3")
        self.assertEqual(backend.model_string, "50F")
        self.assertEqual(output.count("not an oximeter, skipped"), 3)
        for port_path in ("/dev/ttyUSB0", "/dev/ttyUSB1", "/dev/ttyUSB2"):
            self.assertTrue(ports[port_path].closed, port_path)
        self.assertFalse(ports["/dev/ttyUSB3"].closed)
        # What a foreign device received: the PO-x00 unlock and model query, then the
        # protocol-B discovery (flush, hello x2, user count, model query). Never AA or AE.
        self.assertEqual(
            [write[2] for write in ports["/dev/ttyUSB0"].written],
            [
                Opcode.UNLOCK_HANDSHAKE,
                Opcode.MODEL_QUERY,
                MANUAL_SYNC_OPCODE,
                protocol_b.HELLO1,
                protocol_b.HELLO2,
                protocol_b.USER_COUNT,
                protocol_b.MODEL,
            ],
        )

    def test_several_answering_ports_use_the_first_and_say_so(self):
        ports = {"/dev/ttyUSB0": ScriptedPort(MODEL_REPLY), "/dev/ttyACM0": ScriptedPort(MODEL_REPLY)}
        path, backend, output = self.connect(ports, [("/dev/ttyUSB0", "10C4", "EA60"), ("/dev/ttyACM0", "0483", "5740")])
        self.assertEqual(path, "/dev/ttyUSB0")
        self.assertIn("Pick another with --device", output)
        self.assertTrue(ports["/dev/ttyACM0"].closed)

    def test_no_answering_port_is_a_clear_error(self):
        ports = {"/dev/ttyUSB0": ScriptedPort()}
        path, backend, message = self.connect(ports, [("/dev/ttyUSB0", "10C4", "EA60")])
        self.assertIsNone(path)
        self.assertIn("No oximeter answered", message)
        self.assertIn("/dev/ttyUSB0 (10C4:EA60) did not answer like an oximeter", message)
        self.assertIn("CP210x 10C4:EA60 did not answer at 115200 8N1", message)
        self.assertIn("docs/CMS50_COMPATIBILITY.md", message)
        self.assertNotIn("probe_cp210x_port", message)

    def test_no_answering_non_cp210x_port_omits_cp210x_hint(self):
        ports = {"/dev/ttyACM0": ScriptedPort()}
        path, backend, message = self.connect(ports, [("/dev/ttyACM0", "0483", "5740")])
        self.assertIsNone(path)
        self.assertIn("No oximeter answered", message)
        self.assertNotIn("CP210x", message)

    def test_an_explicit_port_is_used_with_a_warning_if_silent(self):
        ports = {"/dev/ttyUSB5": ScriptedPort()}
        path, backend, output = self.connect(ports, [], device="/dev/ttyUSB5")
        self.assertEqual(path, "/dev/ttyUSB5")
        self.assertIn("continuing because you chose it", output)

    def test_explicit_device_speaking_protocol_b_is_refused_not_used(self):
        ports = {"/dev/ttyUSB0": Cms50f37Port("CMS50F")}
        path, backend, message = self.connect(ports, [], device="/dev/ttyUSB0")
        self.assertIsNone(path)
        self.assertIn("CMS50F", message)
        self.assertIn("protocol B", message)
        self.assertIn("only for the PO-250", message)
        self.assertEqual(backend.protocol, "cms50f37")

    def test_autoscan_with_only_a_protocol_b_candidate_is_refused_by_name(self):
        ports = {"/dev/ttyUSB0": Cms50f37Port("CMS50I")}
        path, backend, message = self.connect(ports, [("/dev/ttyUSB0", "10C4", "EA60")])
        self.assertIsNone(path)
        self.assertIn("CMS50I", message)
        self.assertIn("protocol B", message)
        self.assertTrue(ports["/dev/ttyUSB0"].closed)

    def test_autoscan_prefers_protocol_c_and_skips_protocol_b_candidate(self):
        ports = {"/dev/ttyUSB0": Cms50f37Port("CMS50F"), "/dev/ttyUSB1": ScriptedPort(MODEL_REPLY)}
        path, backend, output = self.connect(ports, [("/dev/ttyUSB0", "10C4", "EA60"),
                                             ("/dev/ttyUSB1", "10C4", "EA60")])
        self.assertEqual(path, "/dev/ttyUSB1")
        self.assertEqual(backend.protocol, "po400")
        self.assertIn("found a CMS50F (protocol B, not supported), skipped", output)
        self.assertTrue(ports["/dev/ttyUSB0"].closed)

    def test_probe_cms50f37_reads_the_model_and_leaves_po400_probe_unaffected(self):
        port = Cms50f37Port("CMS50H")
        backend = serial_port.SerialBackend("/dev/ttyUSB0")
        with mock.patch.object(serial_port, "open_port", lambda path: port):
            backend._open("/dev/ttyUSB0")
        self.assertIsNone(serial_port.probe_model(backend))  # a protocol-B device never answers C
        self.assertEqual(serial_port.probe_cms50f37(backend), (True, "CMS50H"))

    def test_generic_stm32_hid_id_that_does_not_answer_is_rejected(self):
        device = PulsoxHidDevice(backend="hid")
        backend = mock.MagicMock()
        backend.connect.return_value = "hid-path"
        backend.get_descriptor_info.return_value = {"vid_hex": "0483", "pid_hex": "5751"}
        backend.read_report.return_value = None
        device._backend = backend
        with self.assertRaises(RuntimeError) as context:
            device.connect()
        self.assertIn("did not answer like an oximeter", str(context.exception))
        backend.close.assert_called_once()

    def test_generic_stm32_hid_id_that_answers_is_kept(self):
        device = PulsoxHidDevice(backend="hid")
        backend = mock.MagicMock()
        backend.connect.return_value = "hid-path"
        backend.get_descriptor_info.return_value = {"vid_hex": "0483", "pid_hex": "5751"}
        backend.read_report.side_effect = [MODEL_REPLY, None]
        device._backend = backend
        self.assertEqual(device.connect(), "hid-path")
        backend.close.assert_not_called()

    def test_the_po400_hid_id_is_not_probed(self):
        device = PulsoxHidDevice(backend="hid")
        backend = mock.MagicMock()
        backend.connect.return_value = "hid-path"
        backend.get_descriptor_info.return_value = {"vid_hex": "28E9", "pid_hex": "028A"}
        device._backend = backend
        device.connect()
        backend.write_report.assert_not_called()


class TestUnknownModel(unittest.TestCase):
    def test_describe_model_and_is_known_model(self):
        self.assertEqual(protocol.describe_model("50F"), "Pulox PO-400")
        self.assertTrue(protocol.is_known_model("50F", "po400"))
        self.assertEqual(
            protocol.describe_model("50D(A)+", protocol="cms50f37"),
            'Pulox PO-250 (protocol B, model string "50D(A)+")',
        )
        self.assertTrue(protocol.is_known_model("50D(A)+", "cms50f37"))
        self.assertEqual(
            protocol.describe_model("50E(A)", protocol="cms50f37"),
            'Pulox PO-x00 (protocol B, model string "50E(A)")',
        )
        self.assertFalse(protocol.is_known_model("50E(A)", "cms50f37"))
        self.assertEqual(
            protocol.describe_model(None, protocol="cms50f37"),
            "Pulox PO-x00 (protocol B, model not reported)",
        )
        self.assertFalse(protocol.is_known_model(None, "cms50f37"))
        self.assertIn('"50D"', protocol.describe_model("50D"))
        self.assertFalse(protocol.is_known_model("50D", "po400"))
        self.assertIn("not reported", protocol.describe_model(None))
        self.assertFalse(protocol.is_known_model(None, "po400"))

    def test_unknown_model_asks_for_the_info_output(self):
        device = mock.MagicMock(backend_name="hid")
        device.get_descriptor_info.return_value = {"vid_hex": "0483", "pid_hex": "5751"}
        lines = device_helpers.model_lines(device, "50X")
        self.assertIn("0483:5751", lines[0])
        self.assertIn("fiedle400 info", lines[1])
        self.assertFalse(device_helpers.erase_supported(device))

    def test_po400_usb_id_keeps_erase(self):
        device = mock.MagicMock(backend_name="hidraw")
        device.get_descriptor_info.return_value = {"vid_hex": "28E9", "pid_hex": "028A"}
        self.assertTrue(device_helpers.erase_supported(device))
        self.assertEqual(device_helpers.model_lines(device, "50F"), ["Pulox PO-400  (USB HID, 28E9:028A)"])


class ProtocolAPort:
    """Simulated serial port answering legacy CMS50 Protocol A (`F6 F6 F6` at 19200 8O1)."""

    def __init__(self, reply: bytes = b""):
        self.reply = reply
        self.written = []
        self.closed = False
        self._output = b""

    def write(self, data: bytes) -> int:
        self.written.append(bytes(data))
        if data == serial_port.PROTOCOL_A_LIVE_QUERY:
            self._output += self.reply
        return len(data)

    def read(self, size: int) -> bytes:
        output, self._output = self._output[:size], self._output[size:]
        return output

    def close(self) -> None:
        self.closed = True


class TestCp210xDiagnosticProbe(unittest.TestCase):
    """Read-only CP210x multi-protocol diagnostic probe (115200 8N1 C/B -> 19200 8O1 A)."""

    def setUp(self):
        self.clock = VirtualClock()
        patcher = mock.patch.object(serial_port, "time", self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_has_protocol_a_frame_validation(self):
        self.assertTrue(serial_port.has_protocol_a_frame(b"\x81\x40\x3c\x62\x00"))
        self.assertTrue(serial_port.has_protocol_a_frame(b"\x00\x01\x80\x10\x20\x30\x40"))
        self.assertFalse(serial_port.has_protocol_a_frame(b"\x81\x40\x3c\x62"))
        self.assertFalse(serial_port.has_protocol_a_frame(b"hello world\r\n"))
        self.assertFalse(serial_port.has_protocol_a_frame(b"\x80" * 10))
        self.assertFalse(serial_port.has_protocol_a_frame(b"\x0c\x80\x10\x80\x81"))

    def test_probe_legacy_protocol_a_detects_19200_8o1_device(self):
        opened_settings = []
        protocol_a_port = ProtocolAPort(b"\x81\x40\x3c\x62\x00")

        def fake_open_port(path, baud_rate=serial_port.BAUD_RATE, odd_parity=False):
            opened_settings.append((path, baud_rate, odd_parity))
            return protocol_a_port

        with mock.patch.object(serial_port, "open_port", fake_open_port):
            detected, message = serial_port.probe_legacy_protocol_a("/dev/ttyUSB0")
        self.assertTrue(detected)
        self.assertIn("19200 8O1", message)
        self.assertIn("Protocol A", message)
        self.assertEqual(opened_settings, [("/dev/ttyUSB0", 19200, True)])
        self.assertEqual(protocol_a_port.written, [serial_port.PROTOCOL_A_LIVE_QUERY])
        self.assertTrue(protocol_a_port.closed)

    def test_probe_cp210x_port_distinguishes_c_b_a_and_silent(self):
        def run_probe(port_115200, port_19200=None):
            def fake_open_port(path, baud_rate=serial_port.BAUD_RATE, odd_parity=False):
                if baud_rate == serial_port.PROTOCOL_A_BAUD_RATE and odd_parity:
                    return port_19200 if port_19200 is not None else ProtocolAPort()
                return port_115200

            with mock.patch.object(serial_port, "open_port", fake_open_port):
                return serial_port.probe_cp210x_port("/dev/ttyUSB0")

        protocol_c, model_c, message_c = run_probe(ScriptedPort(MODEL_REPLY))
        self.assertEqual((protocol_c, model_c), ("po400", "50F"))
        self.assertIn("Protocol C", message_c)

        protocol_b, model_b, message_b = run_probe(Cms50f37Port("50D(A)+"))
        self.assertEqual((protocol_b, model_b), ("cms50f37", "50D(A)+"))
        self.assertIn("Protocol B", message_b)

        protocol_a, model_a, message_a = run_probe(ScriptedPort(), ProtocolAPort(b"\x81\x40\x3c\x62\x00"))
        self.assertEqual((protocol_a, model_a), ("protocol_a", None))
        self.assertIn("19200 8O1", message_a)

        protocol_none, model_none, message_none = run_probe(ScriptedPort(), ProtocolAPort())
        self.assertEqual((protocol_none, model_none), (None, None))
        self.assertIn("did not answer", message_none)


frame_b = protocol_b_frame


class ProtocolBDevice:
    """Answers protocol-B requests (by opcode) from `replies`; `asked` logs the opcodes."""

    def __init__(self, replies, stream=None):
        self.replies = replies
        self.stream = stream  # sent on every read once the queue is empty, if set
        self.asked = []
        self._queue = collections.deque()

    def write_raw(self, data):
        opcode = data[2]
        self.asked.append(opcode)
        for reply in self.replies.get(opcode, []):
            self._queue.append(reply)
        return len(data)

    def read_report(self, size=Framing.REPORT_LENGTH):
        if self._queue:
            return self._queue.popleft()
        return self.stream


HELLO = frame_b(protocol_b.REPLY_HELLO, [])


class TickingClock(VirtualClock):
    """A virtual clock that also moves 10 ms on every reading, like a busy loop's real time."""

    def time(self):
        self.now += 0.01
        return self.now


def b_engine(device):
    engine = engine_b.Cms50F37Engine(device)
    clock = TickingClock()
    engine._clock = clock.time
    engine._sleep = clock.sleep
    return engine


class Finding01ZeroChecksumPageRequest(unittest.TestCase):
    def test_a_9d_page_request_keeps_all_9_bytes(self):
        report = build_session_page_command(1, 1, 92, 1)
        self.assertEqual(report[8], 0x00)  # its checksum
        self.assertEqual(serial_port.unpad_report(report), report[:9])

    def test_a_manual_series_request_keeps_all_5_bytes(self):
        report = manual.series_request(manual.SPO2_REQUEST, 0x5D)  # A3 00 5D 00, checksum 0x00
        self.assertEqual(report[4], 0x00)
        self.assertEqual(serial_port.unpad_report(report), report[:5])

    def test_the_8_byte_erase_all_is_unchanged(self):
        command = bytes.fromhex("9d7f7f7f7f000019")
        self.assertEqual(serial_port.unpad_report(command + bytes(56)), command)


class Finding02ProtocolBProbeDrainIsCapped(unittest.TestCase):
    def test_a_port_that_streams_forever_does_not_hang_the_probe(self):
        backend = mock.MagicMock()
        backend.read_report.return_value = b"$GPGGA,123519,4807.038,N"
        with mock.patch.object(serial_port, "time", TickingClock()):
            answered, _ = serial_port.probe_cms50f37(backend)
        self.assertFalse(answered)
        self.assertLess(backend.read_report.call_count, 200)


class Finding03ProbeErrorDuringAutoscan(unittest.TestCase):
    def test_a_port_that_fails_while_probing_is_skipped_and_closed(self):
        closed = []

        class Port:
            def __init__(self, path):
                self.path = path

            def close(self):
                closed.append(self.path)

        def probe(backend):
            if backend.device_path == "/dev/ttyUSB0":
                raise OSError("serial write timed out")
            return "50F", "po400"

        candidates = [("/dev/ttyUSB0", "10C4", "EA60"), ("/dev/ttyUSB1", "10C4", "EA60")]
        with mock.patch.object(serial_port, "find_serial_candidates", lambda: candidates), \
                mock.patch.object(serial_port, "open_port", Port), \
                mock.patch.object(serial_port, "probe_any", probe), \
                mock.patch("builtins.print"):
            backend = serial_port.SerialBackend()
            self.assertEqual(backend.connect(), "/dev/ttyUSB1")
        self.assertEqual(closed, ["/dev/ttyUSB0"])


class Finding04ReplyWaitHasADeadline(unittest.TestCase):
    def test_a_line_that_keeps_streaming_other_frames_ends(self):
        data = frame_b(protocol_b.REPLY_DATA, [97, 60, 97, 60, 97, 60])
        device = ProtocolBDevice({}, stream=data)
        engine = b_engine(device)
        frames = engine._ask(protocol_b.SESSION_COUNT, protocol_b.REPLY_COUNT)
        self.assertFalse(any(frame.code == protocol_b.REPLY_COUNT for frame in frames))


class Finding05ModelWithoutItsFirstFrame(unittest.TestCase):
    def test_the_text_is_not_doubled(self):
        frames = [protocol_b.Frame(protocol_b.REPLY_MODEL, bytes([1]) + b"3.7   ")]
        self.assertEqual(protocol_b.model_from_frames(frames), "3.7")

    def test_both_frames_still_join(self):
        frames = [protocol_b.Frame(protocol_b.REPLY_MODEL, bytes([0]) + b"CMS50F"),
                  protocol_b.Frame(protocol_b.REPLY_MODEL, bytes([1]) + b"3.7   ")]
        self.assertEqual(protocol_b.model_from_frames(frames), "CMS50F3.7")


class Finding06SerialPaths(unittest.TestCase):
    def test_more_serial_names_are_recognised(self):
        for path in ("/dev/serial/by-id/usb-Silicon_Labs_CP2102-if00-port0", "/dev/tty.SLAB_USBtoUART",
                     "\\\\.\\COM10", "COM10"):
            self.assertTrue(serial_port.is_serial_path(path), path)

    def test_hid_nodes_are_not_serial(self):
        for path in ("/dev/hidraw3", "hid:28E9:028A", "/dev/usb/hiddev0"):
            self.assertFalse(serial_port.is_serial_path(path), path)


class Finding09ZeroRecordingsIsAnAnswer(unittest.TestCase):
    def test_no_retry_when_a3_says_zero(self):
        device = ProtocolBDevice({protocol_b.HELLO1: [HELLO], protocol_b.HELLO2: [HELLO],
                                  protocol_b.SESSION_COUNT: [frame_b(protocol_b.REPLY_COUNT, [0, 0])]})
        self.assertEqual(b_engine(device).list_sessions(), [])
        self.assertEqual(device.asked.count(protocol_b.SESSION_COUNT), 1)

    def test_a_missing_a3_reply_is_retried(self):
        device = ProtocolBDevice({protocol_b.HELLO1: [HELLO], protocol_b.HELLO2: [HELLO]})
        b_engine(device).list_sessions()
        self.assertEqual(device.asked.count(protocol_b.SESSION_COUNT), 2)


class Finding10DateAfterTime(unittest.TestCase):
    def test_a_date_frame_after_the_time_frame_is_used(self):
        time_frame = frame_b(protocol_b.REPLY_TIME, [0, 0, 3, 18, 48, 0])
        date_frame = frame_b(protocol_b.REPLY_DATE, [0, 0, 20, 14, 8, 3])
        device = ProtocolBDevice({
            protocol_b.HELLO1: [HELLO], protocol_b.HELLO2: [HELLO],
            protocol_b.SESSION_COUNT: [frame_b(protocol_b.REPLY_COUNT, [0, 1])],
            protocol_b.SESSION_LENGTH: [frame_b(protocol_b.REPLY_LENGTH, [0, 0, 6, 0, 0, 0])],
            protocol_b.SESSION_TIME: [time_frame, date_frame],
        })
        (session,) = b_engine(device).list_sessions()
        self.assertEqual(session.timestamp, datetime(2014, 8, 3, 3, 18, 48))


if __name__ == "__main__":
    unittest.main()
