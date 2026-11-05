"""T-114: the HID and serial transport review findings (numbers as in the ticket)."""

import collections
import os
import sys
import types
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hwsim import VirtualClock  # noqa: E402

from fiedle400 import hid_driver, serial_port  # noqa: E402
from fiedle400.engine import cms50f37 as engine_b  # noqa: E402
from fiedle400.protocol import cms50f37 as protocol_b  # noqa: E402
from fiedle400.protocol import manual  # noqa: E402
from fiedle400.protocol.commands import build_session_page_command  # noqa: E402


def frame_b(code, data):
    """A protocol-B reply frame: code, the high bits of the data, then the data with bit 7 set."""
    high = 0x80
    for index, byte in enumerate(data):
        if byte & 0x80:
            high |= 1 << index
    return bytes([code, high] + [0x80 | (byte & 0x7F) for byte in data])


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

    def read_report(self, size=64):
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


class Finding11OneBlockingRead(unittest.TestCase):
    def test_every_backend_shares_one_blocking_read(self):
        for backend in (serial_port.SerialBackend, hid_driver.LinuxHidrawBackend, hid_driver.HidBackend):
            self.assertIs(backend.read_report_blocking, serial_port.read_report_blocking, backend.__name__)


if __name__ == "__main__":
    unittest.main()
