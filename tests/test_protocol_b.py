"""Mock tests for the PO-250 in protocol B (T-105): probe gate, engine, CLI.

The device here replays a real protocol-B download: SpO2 Assistant 2.x downloading a CMS50F with
firmware 3.7, captured in 2014 (tests/fixtures/cms50f37-download.trace.json, PROTOCOL_B.md §5.1).
The PO-250 speaks the same protocol (kaivol/pulox, CMS50_COMPATIBILITY.md §2, §4), but its
own `A8` model string is unknown, so the fake answers `A8` with a chosen string or not at all.
The capture stops before the download ends: 8,202 of the 20,904 announced samples.
"""

import contextlib
import csv
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hwsim import (  # noqa: E402
    HID_HEADER_PREFIX,
    PROTOCOL_B_COMMAND_LENGTH,
    PROTOCOL_B_ERASE_OPCODE,
    VirtualClock,
    scrub_environment,
)

from fiedle400 import cli, serial_engine, serial_port  # noqa: E402
from fiedle400.engine import Cms50F37Engine  # noqa: E402
from fiedle400.hid_driver import PulsoxHidDevice  # noqa: E402
from fiedle400.protocol import Framing, Opcode  # noqa: E402
from fiedle400.protocol import cms50f37 as protocol_b  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "cms50f37-download.trace.json")
ANNOUNCED, RECEIVED = 20904, 8202
START = datetime(2014, 8, 3, 3, 18, 48)
NEVER_SENT = {Opcode.FLASH_CLEAR, PROTOCOL_B_ERASE_OPCODE}  # the PO-400's FLASH_CLEAR, protocol B's erase
PROTOCOL_B_ZERO_BYTE = Framing.MSB_BIT  # 0x80: 0 with bit 7 set in protocol B framing
PROTOCOL_B_MODEL_CONTINUATION = Framing.MSB_BIT | 0x01  # 0x81: second 0x02 model frame index


def capture_replies() -> dict:
    """Opcode -> reply bytes from the capture's one-command exchanges (the last one wins)."""
    with open(FIXTURE, encoding="utf-8") as handle:
        exchanges = json.load(handle)["exchanges"]
    replies = {}
    for exchange in exchanges:
        if len(exchange["out"]) == 1:
            replies[bytes.fromhex(exchange["out"][0])[2]] = bytes.fromhex(exchange["in"])
    return replies


def model_reply(model: str) -> bytes:
    """Two `0x02` frames, as the capture's CMS50F sends them, every byte with bit 7 set."""
    name = model.encode("ascii").ljust(12, b" ")
    return (
        bytes([protocol_b.REPLY_MODEL, PROTOCOL_B_ZERO_BYTE, PROTOCOL_B_ZERO_BYTE])
        + bytes(byte | Framing.MSB_BIT for byte in name[:6])
        + bytes([protocol_b.REPLY_MODEL, PROTOCOL_B_ZERO_BYTE, PROTOCOL_B_MODEL_CONTINUATION])
        + bytes(byte | Framing.MSB_BIT for byte in name[6:12])
    )


class Po250Port:
    """A serial port that answers protocol B with the capture's replies.

    `model` is the `A8` answer (None: no answer). It never answers the PO-x00 probe, as a
    protocol-B device would not. Replies come out `chunk` bytes per read.
    """

    REPLIES = capture_replies()

    def __init__(self, model=None, chunk: int = 250):
        self.model = model
        self.chunk = chunk
        self.written = []
        self.closed = False
        self._output = b""
        self._partial = b""

    def opcodes(self):
        return [
            data[2]
            for data in self.written
            if len(data) == PROTOCOL_B_COMMAND_LENGTH and data[:2] == HID_HEADER_PREFIX
        ]

    def write(self, data: bytes) -> int:
        self.written.append(bytes(data))
        self._partial += bytes(data)
        while True:
            start = self._partial.find(HID_HEADER_PREFIX)
            if start < 0 or len(self._partial) - start < PROTOCOL_B_COMMAND_LENGTH:
                break
            command = self._partial[start:start + PROTOCOL_B_COMMAND_LENGTH]
            self._partial = self._partial[start + PROTOCOL_B_COMMAND_LENGTH:]
            opcode = command[2]
            if opcode == protocol_b.MODEL:
                if self.model is not None:
                    self._output += model_reply(self.model)
            elif opcode == protocol_b.SESSION_DATA and command[4] != PROTOCOL_B_ZERO_BYTE:
                pass  # only recording #1 exists
            else:
                self._output += self.REPLIES.get(opcode, b"")
        if len(self._partial) > Framing.REPORT_LENGTH:
            self._partial = self._partial[-(PROTOCOL_B_COMMAND_LENGTH - 1):]
        return len(data)

    def read(self, size: int) -> bytes:
        k = min(size, self.chunk)
        output, self._output = self._output[:k], self._output[k:]
        return output

    def close(self) -> None:
        self.closed = True


class Po250Case(unittest.TestCase):
    model = None

    def setUp(self):
        self.port = Po250Port(self.model)
        self.clock = VirtualClock()
        for patcher in (
            mock.patch.object(serial_port, "open_port", lambda path: self.port),
            mock.patch.object(serial_port, "find_serial_candidates", lambda: [("/dev/ttyUSB0", "10C4", "EA60")]),
            mock.patch.object(serial_port, "time", self.clock),
            mock.patch("fiedle400.engine.cms50f37.time", self.clock),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        self.assertFalse(NEVER_SENT & set(self.port.opcodes()), self.port.opcodes())

    def connect(self):
        device = PulsoxHidDevice(device_path="/dev/ttyUSB0")
        with contextlib.redirect_stdout(io.StringIO()):
            device.connect()
        self.addCleanup(device.close)
        return device


class TestDecoders(unittest.TestCase):
    def test_the_capture_replies_decode(self):
        replies = capture_replies()

        def frames(opcode):
            return protocol_b.split_frames(replies[opcode], strict=True)[0]

        self.assertEqual(protocol_b.session_count(frames(protocol_b.SESSION_COUNT)), (0, 1))
        self.assertEqual(protocol_b.session_length(frames(protocol_b.SESSION_LENGTH)), 2 * ANNOUNCED)
        self.assertEqual(protocol_b.session_start(frames(protocol_b.SESSION_TIME)).as_datetime(), START)
        data = frames(protocol_b.SESSION_DATA)
        self.assertEqual(sum(len(protocol_b.samples(frame)) for frame in data), RECEIVED)

    def test_the_capture_model_reply_names_a_cms50f(self):
        with open(FIXTURE, encoding="utf-8") as handle:
            first = json.load(handle)["exchanges"][0]
        frames = protocol_b.split_frames(bytes.fromhex(first["in"]), strict=True)[0]
        self.assertEqual(protocol_b.model_from_frames(frames), "CMS50F")
        self.assertTrue(protocol_b.is_refused_model("CMS50F"))

    def test_the_gate(self):
        for refused in ("CMS50F", "CMS50I", "cms50h", "CMS50D+"):
            self.assertTrue(protocol_b.is_refused_model(refused), refused)
        for po250 in (None, "", "PO-250", "SpO2"):
            self.assertFalse(protocol_b.is_refused_model(po250), po250)

    def test_strict_framing_drops_bytes_without_bit_7(self):
        self.assertEqual(protocol_b.split_frames(bytes([protocol_b.REPLY_HELLO, 0x00]), strict=True)[0], [])
        self.assertEqual(
            [frame.code for frame in protocol_b.split_frames(bytes([protocol_b.REPLY_HELLO, Framing.MSB_BIT]), strict=True)[0]],
            [protocol_b.REPLY_HELLO],
        )

    def test_invalid_samples_have_no_reading(self):
        frame = protocol_b.Frame(protocol_b.REPLY_DATA, bytes([97, 60, 0, 0, 127, protocol_b.INVALID_PULSE]))
        self.assertEqual(protocol_b.samples(frame), [(97, 60), (None, None), (None, None)])


class TestProbeGate(Po250Case):
    def test_a_protocol_b_device_without_a_model_string_is_a_po250(self):
        device = self.connect()
        self.assertEqual(device.protocol, "cms50f37")
        self.assertIsNone(device.model_string)
        self.assertIsInstance(serial_engine.make_engine(device), Cms50F37Engine)
        # The PO-x00 probe went first, then the protocol-B discovery: hello, user count, model.
        self.assertEqual(self.port.opcodes(), [protocol_b.HELLO1, protocol_b.HELLO2,
                                               protocol_b.USER_COUNT, protocol_b.MODEL])
        self.assertEqual(
            self.port.written[0][:3],
            bytes([Framing.HEADER_BYTE_0, Framing.HEADER_BYTE_1, Opcode.UNLOCK_HANDSHAKE]),
        )  # the PO-x00 unlock came first
        self.assertEqual(
            self.port.written[1],
            bytes([Framing.HEADER_BYTE_0, Framing.HEADER_BYTE_1, Opcode.MODEL_QUERY, 0x01]),
        )  # and its model query

    def test_a_device_that_names_itself_cms50_is_refused(self):
        self.port.model = "CMS50F"
        with self.assertRaises(RuntimeError) as context:
            self.connect()
        self.assertIn("CMS50F", str(context.exception))
        self.assertIn("only for the PO-250", str(context.exception))

    def test_the_autoscan_refuses_a_cms50_too(self):
        self.port.model = "CMS50I"
        device = PulsoxHidDevice(backend="serial")
        with contextlib.redirect_stdout(io.StringIO()) as output, self.assertRaises(RuntimeError):
            device.connect()
        self.assertIn("found a CMS50I (protocol B, not supported), skipped", output.getvalue())

    def test_noise_without_the_protocol_b_hello_is_not_an_oximeter(self):
        class Noise(Po250Port):
            def write(self, data):
                self.written.append(bytes(data))
                self._output += b"\x0c\x00\x10\x00\x01" * 4
                return len(data)
        self.port = Noise()
        device = PulsoxHidDevice(backend="serial")
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError) as context:
            device.connect()
        self.assertIn("No oximeter answered", str(context.exception))


class TestReplay(Po250Case):
    model = "PO-250"

    def test_sessions(self):
        engine = serial_engine.make_engine(self.connect())
        sessions = engine.list_sessions()
        self.assertEqual(len(sessions), 1)
        self.assertEqual((sessions[0].session_id, sessions[0].record_count, sessions[0].timestamp),
                         (1, ANNOUNCED, START))
        self.assertEqual(sessions[0].duration_text, "5h 48m 24s")

    def test_download_gets_what_the_capture_holds_and_warns_about_the_rest(self):
        engine = serial_engine.make_engine(self.connect())
        with contextlib.redirect_stdout(io.StringIO()) as output:
            records = engine.download_all_sessions()
        self.assertEqual(len(records), RECEIVED)
        self.assertEqual(records[0]["timestamp"], START.isoformat())
        self.assertEqual(records[-1]["sequence"], RECEIVED - 1)
        self.assertEqual(len(engine.download_warnings), 1)
        self.assertIn(f"{RECEIVED:,} of the {ANNOUNCED:,}", output.getvalue())
        self.assertEqual(self.port.opcodes()[-1], protocol_b.HELLO1)  # stops the stream at the end

    def test_a_timeout_cap_stops_early(self):
        engine = serial_engine.make_engine(self.connect())
        with contextlib.redirect_stdout(io.StringIO()):
            records = engine.download_all_sessions(timeout_override=60)
        self.assertEqual(len(records), 60)
        self.assertEqual(engine.download_warnings, [])

    def test_erase_and_clock_are_refused_and_send_nothing(self):
        engine = serial_engine.make_engine(self.connect())
        before = list(self.port.written)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(engine.clear_memory())
            self.assertFalse(engine.clear_memory(session_id=1))
            self.assertFalse(engine.set_rtc_time(datetime.now()))
        self.assertIsNone(engine.read_rtc_time())
        self.assertEqual(self.port.written, before)


def run_cli(argv):
    output, error_output = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ), contextlib.redirect_stdout(output), \
            contextlib.redirect_stderr(error_output), mock.patch("builtins.input", return_value="n"):
        scrub_environment()
        try:
            cli.main(argv)
            exit_code = 0
        except SystemExit as error:
            exit_code = error.code or 0
    return exit_code, output.getvalue() + error_output.getvalue()


class TestCli(Po250Case):
    def test_info_names_unreported_protocol_b_model_neutrally_as_untested(self):
        exit_code, output = run_cli(["info", "-d", "/dev/ttyUSB0"])
        self.assertEqual(exit_code, 0, output)
        self.assertIn("Pulox PO-x00 (protocol B, model not reported)", output)
        self.assertIn("has not been tested", output)

    def test_sessions(self):
        exit_code, output = run_cli(["sessions", "-d", "/dev/ttyUSB0"])
        self.assertEqual(exit_code, 0, output)
        self.assertIn("2014-08-03", output)

    def test_download_to_csv_matches_the_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "po250.csv")
            exit_code, output = run_cli(["download", "-d", "/dev/ttyUSB0", "-f", "csv", "-o", path])
            self.assertEqual(exit_code, 0, output)
            with open(path, newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), RECEIVED)
        self.assertIn("warning", output.lower())

    def test_clear_and_set_time_are_refused(self):
        exit_code, output = run_cli(["clear", "-d", "/dev/ttyUSB0", "--yes"])
        self.assertEqual(exit_code, 1, output)
        exit_code, output = run_cli(["set-time", "-d", "/dev/ttyUSB0"])
        self.assertEqual(exit_code, 1, output)
        self.assertIn("not supported for the PO-250", output)

    def test_removed_subcommands_are_rejected(self):
        for command in ("detect", "read-time"):
            exit_code, _ = run_cli([command, "-d", "/dev/ttyUSB0"])
            self.assertEqual(exit_code, 2, command)

    def test_selftest_passes_on_the_replay_without_a_model_string(self):
        """T-110 #2 and P131: serial selftest skips the Linux HID sysfs check, so it
        passes without mocking find_pulsox_hid_devices even when no HID PO-400 is attached."""
        with mock.patch("fiedle400.hid_driver.find_pulsox_hid_devices",
                        side_effect=AssertionError("HID sysfs check must not run for -b serial")):
            exit_code, output = run_cli(["selftest", "-d", "/dev/ttyUSB0", "-b", "serial"])
        self.assertEqual(exit_code, 0, output)
        self.assertIn("All checks passed", output)
        self.assertNotIn("❌", output)
        self.assertIn("Clock query skipped", output)


class TestRefusedExplicitDeviceIsClosed(Po250Case):
    model = "CMS50F"

    def test_a_refused_explicit_device_closes_the_port(self):
        """T-110 #6: refusing a CMS50* device opened with --device used to raise without
        closing the port, leaking the handle."""
        backend = serial_port.SerialBackend("/dev/ttyUSB0")
        with self.assertRaises(RuntimeError):
            backend.connect()
        self.assertTrue(self.port.closed)


class TestProbeAnswersHelloButNotUserCount(unittest.TestCase):
    """T-110 #3: a CMS50I/H that answers the hello but never answers `AD` (user count) must
    still be recognized as protocol B and refused by name, not silently handed to the PO-400
    engine."""

    class Port:
        def __init__(self, model):
            self.model = model
            self._out = b""

        def write_raw(self, data):
            opcode = data[2] if len(data) >= 3 else None
            if opcode in (protocol_b.HELLO1, protocol_b.HELLO2):
                self._out += bytes([protocol_b.REPLY_HELLO, PROTOCOL_B_ZERO_BYTE])
            elif opcode == protocol_b.MODEL and self.model is not None:
                self._out += model_reply(self.model)
            # USER_COUNT (AD) is deliberately never answered.
            return len(data)

        def read_report(self, max_bytes=Framing.REPORT_LENGTH):
            out, self._out = self._out[:max_bytes], self._out[max_bytes:]
            return out or None

    def test_answered_without_ad_is_still_protocol_b(self):
        answered, model = serial_port.probe_cms50f37(self.Port("CMS50I"))
        self.assertTrue(answered)
        self.assertEqual(model, "CMS50I")
        self.assertTrue(protocol_b.is_refused_model(model))


class TestEngineDetails(unittest.TestCase):
    """Engine-level checks for T-110 #1, #4, #5, #7, decoupled from the replay fixture so each
    one exercises its specific fix directly instead of depending on the capture's own bytes."""

    def _engine(self):
        device = mock.MagicMock()
        device.model_string = None
        return Cms50F37Engine(device), device

    def test_close_closes_the_device(self):
        """T-110 #1: `close()` used to do nothing, so the PO-250's serial port was never closed."""
        engine, device = self._engine()
        engine.close()
        device.close.assert_called_once()

    def test_ask_drains_stale_frames_before_sending_the_next_request(self):
        """T-110 #4: `_ask()` used to take the first frame with the wanted code without
        draining a reply still arriving from an earlier request."""
        engine, device = self._engine()
        order = []
        engine._drop_stale_frames = lambda debug=0: order.append("drop")
        original_send = engine._send

        def spy_send(*args, **kwargs):
            order.append("send")
            return original_send(*args, **kwargs)

        engine._send = spy_send
        device.read_report.return_value = None
        engine._ask(protocol_b.HELLO1, protocol_b.REPLY_HELLO)
        self.assertEqual(order, ["drop", "send"])

    def test_drop_stale_frames_reads_until_quiet_and_clears_the_incomplete_tail(self):
        engine, device = self._engine()
        hello_reply = bytes([protocol_b.REPLY_HELLO, PROTOCOL_B_ZERO_BYTE])
        device.read_report.side_effect = [hello_reply, hello_reply, None]
        engine._rest = bytes([protocol_b.REPLY_HELLO])  # an incomplete byte left over from an earlier read
        engine._drop_stale_frames()
        self.assertEqual(engine._rest, b"")
        self.assertEqual(device.read_report.call_count, 3)

    def test_the_user_index_from_a3_is_sent_in_a4_and_a5(self):
        """T-110 #5: `A4`/`A5` used to always send user 0, even when `A3` named a different
        user index."""
        engine, _ = self._engine()
        count_frame = protocol_b.Frame(protocol_b.REPLY_COUNT, bytes([2, 1]))  # user 2, 1 recording
        length_frame = protocol_b.Frame(protocol_b.REPLY_LENGTH, bytes(6))
        date_frame = protocol_b.Frame(protocol_b.REPLY_DATE, bytes(6))
        time_frame = protocol_b.Frame(protocol_b.REPLY_TIME, bytes(7))
        calls = []

        def fake_ask(opcode, want, session=0, user=0, count=1, debug=0):
            calls.append((opcode, session, user))
            if opcode == protocol_b.SESSION_COUNT:
                return [count_frame]
            if opcode == protocol_b.SESSION_LENGTH:
                return [length_frame]
            if opcode == protocol_b.SESSION_TIME:
                return [date_frame, time_frame]
            return []

        engine._ask = fake_ask
        sessions = engine._list_sessions_once()
        self.assertEqual(sessions[0].user_id, 3)  # user 2 shown as user 3 (1-based)
        self.assertIn((protocol_b.SESSION_LENGTH, 0, 2), calls)
        self.assertIn((protocol_b.SESSION_TIME, 0, 2), calls)

    def test_read_model_asks_a8_only_once_per_connection(self):
        """T-110 #7: a missing `A8` reply used to not be cached, so every `read_device_info()`
        waited the full reply timeout again."""
        engine, _ = self._engine()
        calls = []

        def fake_ask(opcode, want, session=0, user=0, count=1, debug=0):
            calls.append(opcode)
            return []  # no A8 reply, ever

        engine._ask = fake_ask
        self.assertIsNone(engine.read_model())
        self.assertIsNone(engine.read_model())
        self.assertIsNone(engine.read_model())
        self.assertEqual(calls.count(protocol_b.MODEL), 1)


class TestClocklessPo250(Po250Case):
    """PO-250 has no hardware RTC: A5 returns all-zero 0x07 + 0x12 frames."""

    model = "50D(A)+"

    def setUp(self):
        super().setUp()
        zero_start = bytes(
            [protocol_b.REPLY_DATE] + [PROTOCOL_B_ZERO_BYTE] * 7
            + [protocol_b.REPLY_TIME] + [PROTOCOL_B_ZERO_BYTE] * 7
        )
        zero_length = bytes([
            protocol_b.REPLY_LENGTH,
            PROTOCOL_B_ZERO_BYTE,
            PROTOCOL_B_ZERO_BYTE,
            PROTOCOL_B_ZERO_BYTE,
            Framing.MSB_BIT | (3 * protocol_b.BYTES_PER_SAMPLE),
            PROTOCOL_B_ZERO_BYTE,
            PROTOCOL_B_ZERO_BYTE,
            PROTOCOL_B_ZERO_BYTE,
        ])  # 6 bytes = 3 samples
        three_samples = bytes([
            protocol_b.REPLY_DATA,
            PROTOCOL_B_ZERO_BYTE,
            97 | Framing.MSB_BIT, 60 | Framing.MSB_BIT,
            96 | Framing.MSB_BIT, 61 | Framing.MSB_BIT,
            95 | Framing.MSB_BIT, 62 | Framing.MSB_BIT,
        ])
        original_replies = dict(self.port.REPLIES)
        original_replies[protocol_b.SESSION_TIME] = zero_start
        original_replies[protocol_b.SESSION_LENGTH] = zero_length
        original_replies[protocol_b.SESSION_DATA] = three_samples
        patcher = mock.patch.object(self.port, "REPLIES", original_replies)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_info_recognizes_confirmed_po250_model_string(self):
        exit_code, output = run_cli(["info", "-d", "/dev/ttyUSB0"])
        self.assertEqual(exit_code, 0, output)
        self.assertIn('Pulox PO-250 (protocol B, model string "50D(A)+")', output)
        self.assertNotIn("has not been tested", output)

    def test_sessions_prints_zero_clock_instead_of_na(self):
        exit_code, output = run_cli(["sessions", "-d", "/dev/ttyUSB0"])
        self.assertEqual(exit_code, 0, output)
        self.assertIn("00:00:00", output)
        self.assertNotIn("N/A", output)

    def test_download_emits_elapsed_timestamps_starting_at_zero(self):
        engine = serial_engine.make_engine(self.connect())
        with contextlib.redirect_stdout(io.StringIO()):
            records = engine.download_all_sessions()
        self.assertEqual([record["timestamp"] for record in records], ["00:00:00", "00:00:01", "00:00:02"])
        self.assertEqual([record["spo2"] for record in records], [97, 96, 95])
        self.assertEqual([record["heart_rate"] for record in records], [60, 61, 62])

    def test_cli_download_default_filename_uses_download_prefix(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch("fiedle400.config.get_device_id", return_value="user"):
            exit_code, output = run_cli(["download", "-d", "/dev/ttyUSB0", "--workdir", directory])
            self.assertEqual(exit_code, 0, output)
            files = os.listdir(directory)
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].startswith("user_download_"), files)
        self.assertTrue(files[0].endswith(".html"), files)

    def test_protocol_b_refuses_set_device_id(self):
        engine = serial_engine.make_engine(self.connect())
        with self.assertRaises(NotImplementedError):
            engine.set_device_id("Alice")


if __name__ == "__main__":
    unittest.main()
