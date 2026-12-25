"""`clear` erases with SpO2 Assistant's own commands (T-037, PROTOCOL.md 3.13), checked against the
vendor capture. The simulator never erases anything: it records the attempt in
`FakeOximeter.destructive`, so the recording is still listed afterwards and `clear` reports that."""

import contextlib
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_hwsim_linux as base  # noqa: E402
import test_manual_mode as manual_base  # noqa: E402
from hwsim import (  # noqa: E402
    SESSION_INDEX_NEXT_SUBCOMMAND,
    VirtualClock,
    command_key,
    manual_header_frame,
    session_header,
    to_reports,
)

from fiedle400.engine.device import SerialDeviceEngine  # noqa: E402
from fiedle400.protocol import (  # noqa: E402
    SEVEN_BIT_MASK,
    Commands,
    Framing,
    Opcode,
    ResponseHeader,
    StorageSubcommand,
    calculate_checksum_7bit,
    manual,
)
from fiedle400.protocol.commands import (  # noqa: E402
    SERIES_PULSE,
    SERIES_SPO2,
    STORAGE_DELETE_SUBCOMMAND,
)
from fiedle400.protocol.parsers import PROFILE_INFO_DEVICE_ID_SUBINDEX  # noqa: E402

ERASE_STATUS_OK = 0x00
ERASE_STATUS_FAILED = 0x05
LEGACY_DESTRUCTIVE_CANDIDATES = {
    Opcode.FLASH_CLEAR, 0xAB, 0xAC, 0xAF, 0x91, 0x92, 0x93, 0x95, 0x96,
}


class TestBytes(unittest.TestCase):
    def test_delete_all_is_byte_for_byte_the_vendors(self):
        delete_prefix = bytes([Opcode.STORAGE_READ, STORAGE_DELETE_SUBCOMMAND])
        vendor = [sent for sent, _, _ in base.trace().groups if sent[:2] == delete_prefix]
        self.assertTrue(vendor)
        self.assertEqual({bytes(sent) for sent in vendor}, {Commands.delete_all()})
        self.assertEqual(Commands.delete_all()[:8].hex(" "), "9d 7f 7f 7f 7f 00 00 19")

    def test_delete_one_names_series_user_and_entry(self):
        expected_body = [Opcode.STORAGE_READ, STORAGE_DELETE_SUBCOMMAND, SERIES_PULSE, 1, 3, 0, 0]
        self.assertEqual(
            Commands.delete_entry(1, 3)[:8],
            bytes(expected_body + [calculate_checksum_7bit(expected_body)]),
        )
        self.assertEqual(
            Commands.delete_entry(1, 3, SERIES_SPO2)[:3],
            bytes([Opcode.STORAGE_READ, STORAGE_DELETE_SUBCOMMAND, SERIES_SPO2]),
        )

    def test_both_count_as_destructive_in_the_simulator(self):
        for command in (Commands.delete_all(), Commands.delete_entry(1, 1)):
            self.assertEqual(command_key(command), ("destructive", Opcode.STORAGE_READ))


class TestEraseReply(unittest.TestCase):
    def test_the_vendor_captures_erase_reply_reads_as_done(self):
        # bum400_raw.pcapng / bum400.pcapng: the device answers 9D 7F 7F 7F 7F with ED 7F 7F 7F 7F 00 69.
        from fiedle400.engine.device import SerialDeviceEngine
        reports = [bytes.fromhex("ef 00 00 00 00 00 00 6f ed 7f 7f 7f 7f 00 69") + bytes(49)]
        engine = SerialDeviceEngine.__new__(SerialDeviceEngine)
        engine.device = type("D", (), {"read_report": lambda self, size: reports.pop(0) if reports else b""})()
        with VirtualClock().patch():
            self.assertEqual(engine._erase_status(), 0)


class TestClear(base.FlowCase):
    def test_clear_all_lists_opens_the_transfer_then_deletes_all(self):
        ok = self.engine.clear_memory(0)
        self.assertEqual(self.fake.destructive, [Commands.delete_all()])
        keys = [command_key(report) for report in self.fake.sent]
        i = keys.index(("destructive", Opcode.STORAGE_READ))
        self.assertEqual(keys[i - 1], (Opcode.STORAGE_READ, StorageSubcommand.INIT))
        self.assertFalse(ok)  # the simulator did not erase, and clear noticed

    def _erase_reply_after_first_delete(self, status):
        frame = [ResponseHeader.STORED_DATA, STORAGE_DELETE_SUBCOMMAND, SERIES_PULSE, 1, 1, status]
        reply = _pad_report(bytes(frame + [calculate_checksum_7bit(frame)]))
        real_read = self.engine.device.read_report
        sent = []

        def read_report(size):
            if self.fake.destructive and not sent:
                sent.append(1)
                return reply
            return real_read(size)
        self.engine.device.read_report = read_report

    def test_clear_one_deletes_pulse_then_spo2_of_that_user_and_entry(self):
        self._erase_reply_after_first_delete(ERASE_STATUS_OK)
        self.engine.clear_memory(1)
        self.assertEqual(
            self.fake.destructive,
            [Commands.delete_entry(1, 1, SERIES_PULSE), Commands.delete_entry(1, 1, SERIES_SPO2)],
        )
        self.assertFalse(self.engine.single_erase_unsupported)

    def test_clear_one_stops_when_the_device_reports_a_failed_erase(self):
        self._erase_reply_after_first_delete(ERASE_STATUS_FAILED)
        self.engine.clear_memory(1)
        self.assertEqual(self.fake.destructive, [Commands.delete_entry(1, 1, SERIES_PULSE)])

    def test_clear_one_stops_and_says_so_when_the_device_does_not_answer(self):
        # T-074: a real PO-400 answers 9D 7F 02 with the generic F0 70 ack only and erases nothing.
        ok = self.engine.clear_memory(1)
        self.assertEqual(self.fake.destructive, [Commands.delete_entry(1, 1, SERIES_PULSE)])
        self.assertTrue(self.engine.single_erase_unsupported)
        self.assertFalse(ok)

    def test_nothing_is_sent_for_a_session_that_does_not_exist(self):
        self.engine.clear_memory(7)
        self.assertEqual(self.fake.destructive, [])

    def test_no_old_candidate_opcodes_are_sent(self):
        self.engine.clear_memory(0)
        self.assertFalse(LEGACY_DESTRUCTIVE_CANDIDATES & set(self.fake.opcodes_sent()))


class TestClearManual(manual_base.ManualFlow):
    """A Manual-mode recording is erased with `A1`, not `9D 7F` (PROTOCOL.md 3.14 G, T-072).

    Non-strict: `clear_memory` re-asks the header afterwards to verify, and the fixture only
    recorded one `0xA0` exchange; non-strict repeats that last recorded reply, as the device
    itself would for an unchanged recording."""

    def make_fake(self):
        return manual_base.FakeOximeter(manual_base.trace())

    def test_clear_sends_a1_00_then_a1_01_and_no_9d(self):
        ok = self.engine.clear_memory(1)
        self.assertEqual(self.fake.destructive, [manual.delete_step(0), manual.delete_step(1)])
        self.assertFalse(ok)  # the simulator did not erase, and clear noticed
        self.assertNotIn(Opcode.STORAGE_READ, self.fake.opcodes_sent())

    def test_clear_all_also_takes_the_manual_path(self):
        self.engine.clear_memory(0)
        self.assertEqual(self.fake.destructive, [manual.delete_step(0), manual.delete_step(1)])


class _StubDescriptorDevice:
    def __init__(self, descriptor, backend_name="hid", replies=None):
        self._descriptor = descriptor
        self.backend_name = backend_name
        self._replies = list(replies or [])
        self.written = []

    def get_descriptor_info(self):
        return dict(self._descriptor)

    def write_report(self, data):
        self.written.append(bytes(data))
        return len(data)

    def read_report(self, size=Framing.REPORT_LENGTH):
        return self._replies.pop(0) if self._replies else None

    def close(self):
        pass


class TestClearMemoryEngineGuard(unittest.TestCase):
    """P132 Blocker #1 defense-in-depth: SerialDeviceEngine.clear_memory() refuses non-PO-400 devices."""

    def test_refuses_non_po400_hid_device_without_writing(self):
        device = _StubDescriptorDevice({"vid_hex": "0483", "pid_hex": "5751"}, backend_name="hid")
        engine = SerialDeviceEngine(device)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            result = engine.clear_memory(0)
        self.assertFalse(result)
        self.assertEqual(device.written, [])
        self.assertIn("28E9:028A", output.getvalue())

    def test_refuses_unknown_vid_pid_without_writing(self):
        device = _StubDescriptorDevice({"vid_hex": None, "pid_hex": None}, backend_name="hidraw")
        engine = SerialDeviceEngine(device)
        with contextlib.redirect_stdout(io.StringIO()):
            result = engine.clear_memory(1)
        self.assertFalse(result)
        self.assertEqual(device.written, [])

    def test_refuses_serial_backend_even_with_po400_ids(self):
        device = _StubDescriptorDevice({"vid_hex": "28E9", "pid_hex": "028A"}, backend_name="serial")
        engine = SerialDeviceEngine(device)
        with contextlib.redirect_stdout(io.StringIO()):
            result = engine.clear_memory(0)
        self.assertFalse(result)
        self.assertEqual(device.written, [])


class _CommandResponderDevice:
    """Minimal PO-400 HID device double that maps outbound command keys to scripted replies."""

    def __init__(self, handler):
        self.backend_name = "hidraw"
        self._handler = handler
        self._inbox = []
        self.written = []
        self.keys = []

    def get_descriptor_info(self):
        return {"vid_hex": "28E9", "pid_hex": "028A"}

    def write_report(self, data):
        raw = bytes(data)
        self.written.append(raw)
        key = command_key(raw)
        self.keys.append(key)
        reply = self._handler(key, raw)
        if reply:
            self._inbox.extend(reply)
        return len(raw)

    def read_report(self, size=Framing.REPORT_LENGTH):
        return self._inbox.pop(0) if self._inbox else None

    def close(self):
        pass


def _pad_report(frame: bytes) -> bytes:
    return to_reports(frame)[0]


def _erase_all_reply(status: int) -> bytes:
    body = bytes([
        ResponseHeader.STORED_DATA,
        SEVEN_BIT_MASK,
        SEVEN_BIT_MASK,
        SEVEN_BIT_MASK,
        SEVEN_BIT_MASK,
        status,
    ])
    return _pad_report(body + bytes([calculate_checksum_7bit(body)]))


def _manual_delete_reply(step: int, status: int) -> bytes:
    body = bytes([manual.DELETE_REPLY, step, status])
    return _pad_report(body + bytes([calculate_checksum_7bit(body)]))


def _auto_session_report() -> bytes:
    return _pad_report(session_header(user=1, entry=1, start=(26, 9, 5, 14, 0, 0), samples=10, last=True))


def _manual_header_report() -> bytes:
    return _pad_report(manual_header_frame(start=(26, 10, 15, 19, 34, 16), samples=59))


def _rtc_reply_report() -> bytes:
    # Minimal valid 8-byte 0xF2 RTC response (PROTOCOL.md §3.3): 2026-09-05 12:00:07
    body = bytes([ResponseHeader.RTC_RESPONSE, 0, 0, 2, 7, 0, 12])
    return _pad_report(body + bytes([calculate_checksum_7bit(body)]))


class TestClearLivenessGuard(unittest.TestCase):
    """P147: clear_memory() must not treat a silent/powered-off device as erased."""

    def test_auto_silent_device_returns_false(self):
        erased_attempted = False

        def handle(key, raw):
            nonlocal erased_attempted
            if key == ("destructive", Opcode.STORAGE_READ):
                erased_attempted = True
                return []  # No ED 7F ACK (device went silent / powered off)
            if not erased_attempted and key == (Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_NEXT_SUBCOMMAND):
                return [_auto_session_report()]
            return []  # Post-erase list_sessions and liveness probes all silent

        device = _CommandResponderDevice(handle)
        engine = SerialDeviceEngine(device)
        with VirtualClock().patch():
            self.assertFalse(engine.clear_memory(0))
        self.assertIn((Opcode.READ_RTC,), device.keys)
        self.assertIn((Opcode.DEVICE_INFO, PROFILE_INFO_DEVICE_ID_SUBINDEX), device.keys)

    def test_auto_nonzero_erase_status_returns_false(self):
        erased_attempted = False

        def handle(key, raw):
            nonlocal erased_attempted
            if key == ("destructive", Opcode.STORAGE_READ):
                erased_attempted = True
                return [_erase_all_reply(ERASE_STATUS_FAILED)]
            if not erased_attempted and key == (Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_NEXT_SUBCOMMAND):
                return [_auto_session_report()]
            if key == (Opcode.READ_RTC,):
                return [_rtc_reply_report()]
            return []

        device = _CommandResponderDevice(handle)
        engine = SerialDeviceEngine(device)
        with VirtualClock().patch():
            self.assertFalse(engine.clear_memory(0))
        self.assertNotIn((Opcode.READ_RTC,), device.keys)

    def test_auto_explicit_zero_ack_succeeds_without_liveness_probe(self):
        erased = False

        def handle(key, raw):
            nonlocal erased
            if key == ("destructive", Opcode.STORAGE_READ):
                erased = True
                return [_erase_all_reply(ERASE_STATUS_OK)]
            if not erased and key == (Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_NEXT_SUBCOMMAND):
                return [_auto_session_report()]
            return []

        device = _CommandResponderDevice(handle)
        engine = SerialDeviceEngine(device)
        with VirtualClock().patch():
            self.assertTrue(engine.clear_memory(0))
        self.assertNotIn((Opcode.READ_RTC,), device.keys)
        self.assertNotIn((Opcode.DEVICE_INFO, PROFILE_INFO_DEVICE_ID_SUBINDEX), device.keys)

    def test_auto_missing_ack_with_live_device_returns_true(self):
        erased = False

        def handle(key, raw):
            nonlocal erased
            if key == ("destructive", Opcode.STORAGE_READ):
                erased = True
                return []  # Firmware/emulator omitted ED 7F
            if not erased and key == (Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_NEXT_SUBCOMMAND):
                return [_auto_session_report()]
            if key == (Opcode.READ_RTC,):
                return [_rtc_reply_report()]
            return []

        device = _CommandResponderDevice(handle)
        engine = SerialDeviceEngine(device)
        with VirtualClock().patch():
            self.assertTrue(engine.clear_memory(0))
        self.assertIn((Opcode.READ_RTC,), device.keys)

    def test_manual_silent_device_returns_false(self):
        erased_attempted = False

        def handle(key, raw):
            nonlocal erased_attempted
            if key == ("destructive", manual.DELETE_REQUEST):
                erased_attempted = True
                return []  # No D1 reply
            if not erased_attempted and key == (manual.HEADER_QUERY, 0x00):
                return [_manual_header_report()]
            return []  # Post-erase header and liveness probes all silent

        device = _CommandResponderDevice(handle)
        engine = SerialDeviceEngine(device)
        with VirtualClock().patch():
            self.assertFalse(engine.clear_memory(0))
        self.assertIn((Opcode.READ_RTC,), device.keys)
        self.assertIn((Opcode.DEVICE_INFO, PROFILE_INFO_DEVICE_ID_SUBINDEX), device.keys)

    def test_manual_explicit_zero_ack_succeeds_without_liveness_probe(self):
        erased = False

        def handle(key, raw):
            nonlocal erased
            if key == ("destructive", manual.DELETE_REQUEST):
                erased = True
                return [_manual_delete_reply(raw[1], ERASE_STATUS_OK)]
            if not erased and key == (manual.HEADER_QUERY, 0x00):
                return [_manual_header_report()]
            return []

        device = _CommandResponderDevice(handle)
        engine = SerialDeviceEngine(device)
        with VirtualClock().patch():
            self.assertTrue(engine.clear_memory(0))
        self.assertNotIn((Opcode.READ_RTC,), device.keys)
        self.assertNotIn((Opcode.DEVICE_INFO, PROFILE_INFO_DEVICE_ID_SUBINDEX), device.keys)

    def test_manual_nonzero_d1_status_returns_false(self):
        def handle(key, raw):
            if key == ("destructive", manual.DELETE_REQUEST):
                return [_manual_delete_reply(raw[1], 0x01)]
            if key == (manual.HEADER_QUERY, 0x00):
                return [_manual_header_report()]
            if key == (Opcode.READ_RTC,):
                return [_rtc_reply_report()]
            return []

        device = _CommandResponderDevice(handle)
        engine = SerialDeviceEngine(device)
        with VirtualClock().patch():
            self.assertFalse(engine.clear_memory(0))
        self.assertEqual(
            [key for key in device.keys if key == ("destructive", manual.DELETE_REQUEST)],
            [("destructive", manual.DELETE_REQUEST)],
        )

    def test_manual_missing_d1_with_live_device_returns_true(self):
        erased = False

        def handle(key, raw):
            nonlocal erased
            if key == ("destructive", manual.DELETE_REQUEST):
                erased = True
                return []  # Emulator omitted D1
            if not erased and key == (manual.HEADER_QUERY, 0x00):
                return [_manual_header_report()]
            if key == (Opcode.READ_RTC,):
                return [_rtc_reply_report()]
            return []

        device = _CommandResponderDevice(handle)
        engine = SerialDeviceEngine(device)
        with VirtualClock().patch():
            self.assertTrue(engine.clear_memory(0))
        self.assertIn((Opcode.READ_RTC,), device.keys)


if __name__ == "__main__":
    unittest.main()
