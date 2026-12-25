import contextlib
import io
import os
import queue
import sys
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwsim  # noqa: E402
from hwsim import VirtualClock  # noqa: E402

from fiedle400 import cli  # noqa: E402
from fiedle400.engine import device as engine_device  # noqa: E402
from fiedle400.protocol import (  # noqa: E402
    Commands,
    Decompression,
    Framing,
    Opcode,
    ResponseHeader,
    Series,
    SessionInfo,
    StorageSubcommand,
    calculate_checksum_7bit,
    decode_ed_subframes,
    manual,
)
from fiedle400.protocol.commands import (  # noqa: E402
    SET_DEVICE_ID_SUBINDEX,
    build_session_page_command,
)
from fiedle400.protocol.parsers import PROFILE_INFO_DEVICE_ID_SUBINDEX  # noqa: E402
from fiedle400.serial_engine import (  # noqa: E402
    SerialByteStreamBuffer,
    SerialDeviceEngine,
    SerialPacketDetector,
)

ED_STORED_PREFIX = [ResponseHeader.STORED_DATA, Decompression.ED_STORED_SUBTYPE]


def _pad64(*body: int) -> bytes:
    return bytes(body) + bytes(Framing.REPORT_LENGTH - len(body))


class _TickingClock(VirtualClock):
    """Virtual clock advancing 10 ms per time() read so mock-device polling loops finish instantly."""

    def time(self) -> float:
        self.now += 0.01
        return self.now


class TestSerialEngine(unittest.TestCase):

    def setUp(self):
        # The detector keeps its series state across calls (T-113 #4), as the engine resets it
        # before every page; each test here starts a new series.
        SerialPacketDetector.reset_decoder_state()
        clock_patch = _TickingClock().patch()
        clock_patch.start()
        self.addCleanup(clock_patch.stop)

    def test_byte_stream_buffer(self):
        buffer = SerialByteStreamBuffer(max_capacity=100)
        self.assertEqual(len(buffer), 0)

        buffer.write(b"\x01\x02\x03\x04")
        self.assertEqual(len(buffer), 4)
        self.assertEqual(buffer.peek(2), b"\x01\x02")

        chunk = buffer.consume(2)
        self.assertEqual(chunk, b"\x01\x02")
        self.assertEqual(len(buffer), 2)
        self.assertEqual(buffer.peek(2), b"\x03\x04")

        buffer.clear()
        self.assertEqual(len(buffer), 0)

    def test_packet_detector_ack(self):
        ack_report = _pad64(ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS)
        events = SerialPacketDetector.detect_and_decode(ack_report)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].packet_type, "COMMAND_ACK")
        self.assertEqual(events[0].status_text, "ack_success")

    def test_packet_detector_stored_block_header(self):
        # Block header sub-chunk (seq=0, block_id=1):
        # c[5]=0x73=115 → SpO2=115-18=97, c[9]=0x79=121 → HR=121-56=65, flags=0x00
        stored_report = _pad64(*ED_STORED_PREFIX, 0x01, 0x00, 0, 0x73, 0, 0x00, 0x00, 0x79)
        events = SerialPacketDetector.detect_and_decode(stored_report)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].packet_type, "STORED_BLOCK")
        self.assertEqual(events[0].spo2, 97)
        self.assertEqual(events[0].heart_rate, 65)
        self.assertEqual(events[0].status_flags, 0x00)

    def test_packet_detector_stored_block_ppg_sample(self):
        # PPG sample sub-chunk (seq=1, block_id=1): SpO2 and HR must be None
        ppg_report = _pad64(*ED_STORED_PREFIX, 0x01, 0x01, 0, 0x00, 0, 0x00, 0x11, 0x11)
        events = SerialPacketDetector.detect_and_decode(ppg_report)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].packet_type, "STORED_BLOCK")
        self.assertIsNone(events[0].spo2)
        self.assertIsNone(events[0].heart_rate)
        self.assertEqual(events[0].status_flags, 0x00)

    def test_packet_detector_flash_sentinel(self):
        # Flash sentinel: block_id=0, seq=0, all 0x7F bytes
        sentinel_report = _pad64(*ED_STORED_PREFIX, 0x00, 0x00, 0, *([Framing.SEVEN_BIT_MASK] * 5))
        events = SerialPacketDetector.detect_and_decode(sentinel_report)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].packet_type, "FLASH_SENTINEL")

    def test_packet_detector_block0_high_sequence_not_sentinel(self):
        # Sub-chunk in Block 0 with seq=0x42 (66) and valid payload must be STORED_BLOCK, not FLASH_SENTINEL
        block0_seq66_report = _pad64(*ED_STORED_PREFIX, 0x00, 0x42, 0, 0x00, 0, 0x5F, 0x11, 0x22)
        events = SerialPacketDetector.detect_and_decode(block0_seq66_report)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].packet_type, "STORED_BLOCK")
        self.assertEqual(events[0].block_id, 0)
        self.assertEqual(events[0].sequence, 0x42)

    def test_packet_detector_live_stream(self):
        live_report = _pad64(ResponseHeader.LIVE_STREAM, 0x00, 0x04, 64, 0x00, 96)
        events = SerialPacketDetector.detect_and_decode(live_report)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].packet_type, "LIVE_STREAM")
        self.assertEqual(events[0].spo2, 96)
        self.assertEqual(events[0].heart_rate, 64)
        self.assertEqual(events[0].ppg_wave, 4)
        self.assertEqual(events[0].status_flags, 0x00)

    def test_packet_detector_device_info(self):
        # 0x81 firmware version report: [0x81, 2, 0, 1] -> v2.0.1
        firmware_report = _pad64(ResponseHeader.FIRMWARE_VERSION, 2, 0, 1)
        events = SerialPacketDetector.detect_and_decode(firmware_report)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].packet_type, "DEVICE_INFO")
        self.assertEqual(events[0].device_info.firmware_version, "v2.0.1")

    def test_read_device_info_engine(self):
        from fiedle400.serial_engine import SerialDeviceEngine
        serial_profile = _pad64(ResponseHeader.SERIAL_PROFILE, 0x53, 0x4E, 0x31, 0x32, 0x33, 0x00)
        mock_device = MockHidDevice(responses=[
            _pad64(ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 0x01),  # unlock negotiation ACK
            _pad64(ResponseHeader.RTC_RESPONSE, 0, 0, 2, 7, 1, 12, 7, 0),        # RTC clock 2002-07-01 12:07:00
            _pad64(ResponseHeader.COMMAND_ACK, Opcode.HARDWARE_INFO, 2, 0, 0),   # AD info
            _pad64(ResponseHeader.FIRMWARE_VERSION, 2, 0, 0),                    # 0x81 firmware v2.0.0
            serial_profile,
            serial_profile,
            serial_profile,
            _pad64(ResponseHeader.GEOMETRY, 0x40, 0x04),                         # 0x9E geometry
        ])
        engine = SerialDeviceEngine(mock_device)
        result = engine.read_device_info()
        self.assertIn("device_info", result)
        self.assertEqual(result["active_user_id"], 1)
        self.assertEqual(result["rtc_time_text"], "not reported by the device")
        self.assertEqual(result["device_info"].firmware_version, "v2.0.0")

    def test_list_sessions_engine(self):
        from fiedle400.serial_engine import SerialDeviceEngine
        mock_device = MockHidDevice(responses=[
            _pad64(ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 0x01),  # unlock ACK
            None,
            _pad64(ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 0x00),  # reset index ACK
            None,
            _pad64(ResponseHeader.SESSION_INDEX, 0x00, 0x01, 0x01, 26, 9, 5, 14, 0, 0, 10, 0),  # session 1 (10s)
            _pad64(ResponseHeader.SESSION_INDEX, hwsim.SESSION_HEADER_LAST_FLAG, 0x01, 0x02, 26, 9, 5, 14, 10, 0, 5, 0),
        ])
        engine = SerialDeviceEngine(mock_device)
        sessions = engine.list_sessions()
        self.assertEqual(len(sessions), 2)
        self.assertEqual(sessions[0].session_id, 1)
        self.assertEqual(sessions[1].session_id, 2)

    def test_read_rtc_time_returns_the_raw_8_byte_reply(self):
        """The recorded 0xF2 reply is 8 bytes and never changes (PROTOCOL.md §3.3): no time is decoded."""
        from fiedle400.serial_engine import SerialDeviceEngine
        recorded = bytes.fromhex("f200000207000c07")
        mock_device = MockHidDevice(responses=[recorded + bytes(Framing.REPORT_LENGTH - len(recorded))])
        engine = SerialDeviceEngine(mock_device)
        self.assertEqual(engine.read_rtc_time(), recorded)

    def test_unlock_handshake_engine(self):
        from fiedle400.serial_engine import SerialDeviceEngine
        mock_device = MockHidDevice(responses=[
            _pad64(ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 0x02),
        ])
        engine = SerialDeviceEngine(mock_device)
        user_id = engine.unlock_handshake()
        self.assertEqual(user_id, 2)

    def test_clear_memory_engine_mock(self):
        from fiedle400.serial_engine import SerialDeviceEngine
        session_entry = _pad64(ResponseHeader.SESSION_INDEX, hwsim.SESSION_HEADER_LAST_FLAG, 0x01, 0x01, 26, 9, 5, 14, 0, 0, 10, 0)
        erase_done = _pad64(
            ResponseHeader.STORED_DATA,
            StorageSubcommand.DELETE,
            Framing.SEVEN_BIT_MASK,
            Framing.SEVEN_BIT_MASK,
            Framing.SEVEN_BIT_MASK,
            0x00,
            0x69,
        )
        mock_device = MockHidDevice(responses=[
            _pad64(ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 0x01),  # before: unlock ACK
            None,
            _pad64(ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 0x00),  # before: reset index ACK
            None,
            session_entry,                          # before: session #1 present
            None,                                   # storage_init flush
            erase_done,                             # delete_all reply (status=0)
            # after: re-list returns no sessions
        ])
        engine = SerialDeviceEngine(mock_device)
        result = engine.clear_memory(session_id=0)
        self.assertTrue(result)
        self.assertIn(Commands.delete_all(), mock_device.written)

    def test_boundary_straddling_subchunks(self):
        buffer = SerialByteStreamBuffer()
        # Part 1: Tail end of HID report contains first 3 bytes of 0xED 0x04 sub-chunk
        buffer.write(bytes([Framing.SEVEN_BIT_MASK, Framing.SEVEN_BIT_MASK, ResponseHeader.STORED_DATA]))
        events1 = SerialPacketDetector.detect_and_decode_stream(buffer)
        self.assertEqual(len(events1), 0)
        self.assertEqual(len(buffer), 1)  # Noise bytes 0x7F 0x7F consumed; 0xED retained!

        # Part 2: Head of next HID report completes the 30-byte 0xED 0x04 sub-chunk
        # block_id=1, seq=0 (block header): c[5]=0x73=115 → SpO2=97, c[9]=0x79=121 → HR=65
        buffer.write(bytes([Decompression.ED_STORED_SUBTYPE, 0x01, 0x00, 0, 0x73, 0, 0x00, 0x00, 0x79] + [0] * 20))
        events2 = SerialPacketDetector.detect_and_decode_stream(buffer)
        self.assertEqual(len(events2), 1)
        self.assertEqual(events2[0].packet_type, "STORED_BLOCK")
        self.assertEqual(events2[0].spo2, 97)
        self.assertEqual(events2[0].heart_rate, 65)


    def test_wait_for_10_eb_messages(self):
        from fiedle400.serial_engine import SerialDeviceEngine
        mock_device = MockHidDevice(responses=[
            _pad64(ResponseHeader.LIVE_STREAM, 0x00, 0x04, 64, 0x00, 96) for _ in range(15)
        ])
        engine = SerialDeviceEngine(mock_device)
        eb_count = engine.wait_for_eb_stream(target_count=10, max_timeout=2.0)
        self.assertEqual(eb_count, 10)

    def test_protocol_frame_lengths(self):
        buffer = SerialByteStreamBuffer()
        # 30-byte 0xED 0x04 stream unit (c[5]=108 -> 108-18=90 SpO2, c[9]=114 -> 114-56=58 HR)
        ed_frame = bytes([*ED_STORED_PREFIX, 0x01, 0, 0, 108, 0, 0x00, 0, 114] + [0] * 20)
        # 6-byte 0xEB frame
        eb_frame = bytes([ResponseHeader.LIVE_STREAM, 0x00, 0x04, 64, 0x00, 96])
        buffer.write(ed_frame + eb_frame)

        events = SerialPacketDetector.detect_and_decode_stream(buffer)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0].packet_type, "STORED_BLOCK")
        self.assertEqual(events[0].spo2, 90)
        self.assertEqual(events[1].packet_type, "LIVE_STREAM")
        self.assertEqual(events[1].spo2, 96)
        self.assertEqual(len(buffer), 0)

    def test_forward_resynchronization_scanner(self):
        buffer = SerialByteStreamBuffer()
        # Write 5 junk bytes followed by a valid 30-byte 0xED 0x04 stream unit
        junk = bytes([0x12, 0x34, 0x56, 0x78, 0x90])
        # seq=0, block_id=1: c[5]=118 -> SpO2=100%, c[9]=114 -> HR=58
        ed_frame = bytes([*ED_STORED_PREFIX, 0x01, 0, 0, 118, 0, 0x00, 0, 114] + [0] * 20)
        buffer.write(junk + ed_frame)

        events = SerialPacketDetector.detect_and_decode_stream(buffer)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].packet_type, "STORED_BLOCK")
        self.assertEqual(events[0].spo2, 100)
        self.assertEqual(len(buffer), 0)

    def test_download_session_terminates_on_flash_sentinel(self):
        """A FLASH_SENTINEL packet (block_id=0) must terminate the session download cleanly."""
        from fiedle400.protocol import SessionInfo
        from fiedle400.serial_engine import SerialDeviceEngine

        eb_frame     = _pad64(ResponseHeader.LIVE_STREAM, 0x00, 0x04, 64, 0x00, 96)
        unlock_ack   = _pad64(ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 0x01)
        init_ack     = _pad64(ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 0x01)
        # Valid block-header: block_id=1, seq=0, c[5]=0x73=97 SpO2, c[9]=0x79=65 HR
        valid_frame  = bytes([*ED_STORED_PREFIX, 0x01, 0x00, 0, 0x73, 0, 0x00, 0, 0x79] + [0] * 20)
        # Flash sentinel: block_id=0
        sentinel_frame = bytes([*ED_STORED_PREFIX, 0x00, 0x00, 0, *([Framing.SEVEN_BIT_MASK] * 5)] + [0] * 20)

        responses = [eb_frame] * 10 + [None, unlock_ack, None, init_ack, None, valid_frame, sentinel_frame]

        mock_device = MockHidDevice(responses=responses)
        engine   = SerialDeviceEngine(mock_device)

        # Request 5 records, but sentinel comes after 1 — download must stop at 1 record
        session_info = SessionInfo(session_id=1, user_id=1, record_count=5, stored_duration_seconds=5)
        records   = engine.download_session(session_info, debug=0)

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["spo2"], 97)
        self.assertEqual(records[0]["heart_rate"], 65)

    def test_download_session_preserves_probe_out_and_valid_blocks(self):
        """Probe-out records are preserved with status flags; session continues without dropping records."""
        from fiedle400.protocol import SessionInfo
        from fiedle400.serial_engine import SerialDeviceEngine

        eb_frame   = _pad64(ResponseHeader.LIVE_STREAM, 0x00, 0x04, 64, 0x00, 96)
        unlock_ack = _pad64(ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 0x01)
        init_ack   = _pad64(ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 0x01)

        # Block 1: block-header (seq=0) with probe-out flag (0x0F)
        # Block 2: block-header (seq=0) with valid SpO2=97, HR=65
        dummy_header = bytes([*ED_STORED_PREFIX, 0x01, 0x00, 0, 0x0F, 0, 0x0F, 0, 0x79] + [0] * 20)
        valid_header = bytes([*ED_STORED_PREFIX, 0x02, 0x00, 0, 0x73, 0, 0x00, 0, 0x79] + [0] * 20)

        responses = [eb_frame] * 10 + [None, unlock_ack, None, init_ack, None, dummy_header, None, valid_header]

        mock_device = MockHidDevice(responses=responses)
        engine   = SerialDeviceEngine(mock_device)

        session_info = SessionInfo(session_id=1, user_id=1, record_count=2, stored_duration_seconds=2)
        records   = engine.download_session(session_info, debug=0)

        self.assertEqual(len(records), 2)
        self.assertIsNone(records[0]["spo2"])
        self.assertEqual(records[1]["spo2"], 97)
        self.assertEqual(records[1]["heart_rate"], 65)

    def test_sequence_gap_detection(self):
        """Sequential sub-chunks (0, 1, 2) produce no gap; jumping to 5 flags sequence_gap=True."""
        chunk0 = bytes([*ED_STORED_PREFIX, 0x01, 0x00, 0, 0x00, 0, 0x00, 0x73, 0x79] + [0] * 20)
        chunk1 = bytes([*ED_STORED_PREFIX, 0x01, 0x01, 0, 0x00, 0, 0x00, 0x11, 0x11] + [0] * 20)
        chunk2 = bytes([*ED_STORED_PREFIX, 0x01, 0x02, 0, 0x00, 0, 0x00, 0x22, 0x22] + [0] * 20)
        chunk5 = bytes([*ED_STORED_PREFIX, 0x01, 0x05, 0, 0x00, 0, 0x00, 0x55, 0x55] + [0] * 20)

        buffer = SerialByteStreamBuffer()
        buffer.write(chunk0 + chunk1 + chunk2 + chunk5)

        events = SerialPacketDetector.detect_and_decode_stream(buffer)
        self.assertEqual(len(events), 4)

        self.assertFalse(events[0].sequence_gap)
        self.assertFalse(events[1].sequence_gap)
        self.assertFalse(events[2].sequence_gap)

        self.assertTrue(events[3].sequence_gap)
        self.assertEqual(events[3].expected_sequence, 3)
        self.assertEqual(events[3].sequence, 5)

    def test_download_session_multipage_and_no_ppg_wave(self):
        """Verify multi-page iteration across Page 0 and Page 1 and absence of ppg_wave in records."""
        from fiedle400.protocol import SessionInfo
        from fiedle400.serial_engine import SerialDeviceEngine

        eb_frame   = _pad64(ResponseHeader.LIVE_STREAM, 0x00, 0x04, 64, 0x00, 96)
        unlock_ack = _pad64(ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 0x01)
        init_ack   = _pad64(ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 0x01)

        # Page 0: SpO2 frame + Pulse frame
        page0_spo2_frame = bytes([*ED_STORED_PREFIX, 0x01, 0x00, 0, 0x73, 0, 0x00, 0, 0x79] + [0] * 20)
        # Page 1: SpO2 frame
        page1_spo2_frame = bytes([*ED_STORED_PREFIX, 0x01, 0x00, 0, 0x74, 0, 0x00, 0, 0x7A] + [0] * 20)

        responses = [eb_frame] * 10 + [None, unlock_ack, None, init_ack, None, page0_spo2_frame, None, page1_spo2_frame]
        mock_device = MockHidDevice(responses=responses)
        engine   = SerialDeviceEngine(mock_device)

        session_info = SessionInfo(session_id=1, user_id=1, record_count=2, stored_duration_seconds=2)
        records   = engine.download_session(session_info, debug=0)

        self.assertEqual(len(records), 2)
        for record in records:
            self.assertNotIn("ppg_wave", record)
        self.assertEqual(records[0]["spo2"], 97)
        self.assertEqual(records[1]["spo2"], 98)


class MockHidDevice:
    def __init__(self, responses=None):
        self.responses = responses or []
        self.written = []

    def write_report(self, data):
        self.written.append(data)

    def read_report(self, size=Framing.REPORT_LENGTH):
        if self.responses:
            return self.responses.pop(0)
        return None

    def close(self):
        pass


P132_START = datetime(2026, 12, 24, 12, 0, 0)
DETECTOR_START = datetime(2026, 11, 5, 22, 0, 0)


def _pack_ed_subframe(block_id: int, sequence: int, payload_21: bytes) -> bytes:
    """Packs a 21-byte unmasked payload into a valid 30-byte 0xED 0x04 subframe."""
    assert len(payload_21) == hwsim.ED_PAYLOAD_BYTES
    masks = [0, 0, 0]
    for index, byte in enumerate(payload_21):
        if byte & Framing.MSB_BIT:
            masks[index // Decompression.ED_SUBFRAME_MASK_BITS] |= 1 << (
                index % Decompression.ED_SUBFRAME_MASK_BITS
            )
    frame = [
        *ED_STORED_PREFIX,
        block_id,
        sequence & Framing.SEVEN_BIT_MASK,
        (sequence >> Framing.SEVEN_BIT_SHIFT) & Framing.SEVEN_BIT_MASK,
    ] + masks + [byte & Framing.SEVEN_BIT_MASK for byte in payload_21]
    frame.append(calculate_checksum_7bit(frame))
    return bytes(frame)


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


class TestCorruptFrameLeavesDetectorStateUntouched(unittest.TestCase):
    """P132 Bug #2: bad-checksum 0xED 0x04 frames must not mutate carried detector state."""

    def setUp(self):
        SerialPacketDetector.reset_decoder_state()
        self.addCleanup(SerialPacketDetector.reset_decoder_state)

    def test_corrupt_frame_with_flipped_block_id_and_sequence_preserves_state(self):
        # Non-constant readings so frame 1 is self-evidently a series payload even if block_id parity flips
        values = [96 + (index % 3) for index in range(100)]
        frames = hwsim.ed_frames(1, hwsim.encode_series(values))
        buffer = SerialByteStreamBuffer()

        # Frame 0 (valid) establishes block_id=1, sequence=0, base_value, sample_index
        buffer.write(frames[0])
        first_events = SerialPacketDetector.detect_and_decode_stream(buffer, P132_START)
        self.assertGreater(len(first_events), 0)
        self.assertEqual([event.spo2 for event in first_events], values[:len(first_events)])
        saved_state = (
            SerialPacketDetector.last_block_id,
            SerialPacketDetector.last_sequence,
            SerialPacketDetector.base_value,
            SerialPacketDetector.pending_split,
            SerialPacketDetector.last_block_type,
            SerialPacketDetector.sample_index,
        )

        # Corrupt copy of frame 1 with flipped block_id (1 -> 2) and sequence (1 -> 99) and stale checksum
        corrupt = bytearray(frames[1])
        corrupt[2] = 2
        corrupt[3] = 99
        buffer.write(bytes(corrupt))
        corrupt_events = SerialPacketDetector.detect_and_decode_stream(buffer, P132_START)
        self.assertEqual([event.packet_type for event in corrupt_events], ["CORRUPT_FRAME"])
        self.assertEqual(
            (
                SerialPacketDetector.last_block_id,
                SerialPacketDetector.last_sequence,
                SerialPacketDetector.base_value,
                SerialPacketDetector.pending_split,
                SerialPacketDetector.last_block_type,
                SerialPacketDetector.sample_index,
            ),
            saved_state,
        )

        # Valid frame 1 arrives next: no false sequence gap and carried base_value still applies
        buffer.write(frames[1])
        next_events = SerialPacketDetector.detect_and_decode_stream(buffer, P132_START)
        self.assertGreater(len(next_events), 0)
        self.assertFalse(any(event.sequence_gap for event in next_events))
        self.assertEqual(
            [event.spo2 for event in next_events],
            values[len(first_events):len(first_events) + len(next_events)],
        )


class TestBlockSwitchStateOrdering(unittest.TestCase):
    """P140: switching block_id/type without reset must not leak carried series state."""

    def setUp(self):
        SerialPacketDetector.reset_decoder_state()
        self.addCleanup(SerialPacketDetector.reset_decoder_state)

    def _seed_spo2_series_with_pending_split(self, buffer: SerialByteStreamBuffer) -> tuple:
        """Feeds one SpO2 series subframe (block_id=1, seq=0) leaving base_value and pending_split set."""
        payload = bytes([0xF6, 0xF0]) + bytes([0x00] * 18) + bytes([0xF5])
        buffer.write(_pack_ed_subframe(1, 0, payload))
        events = SerialPacketDetector.detect_and_decode_stream(buffer, P132_START)
        self.assertEqual(len(events), 36)
        self.assertEqual(SerialPacketDetector.base_value, 96)
        self.assertEqual(SerialPacketDetector.pending_split, 0x50)
        self.assertTrue(SerialPacketDetector.last_block_type)
        return (
            SerialPacketDetector.last_block_id,
            SerialPacketDetector.last_sequence,
            SerialPacketDetector.base_value,
            SerialPacketDetector.pending_split,
            SerialPacketDetector.last_block_type,
            SerialPacketDetector.sample_index,
        )

    def test_spo2_series_then_valid_pulse_legacy_frame_decodes_as_legacy(self):
        buffer = SerialByteStreamBuffer()
        self._seed_spo2_series_with_pending_split(buffer)

        # Valid legacy single-sample header on Pulse block (block_id=2, seq=0):
        # byte[5]=0x73 -> SpO2=97, byte[9]=0x79 -> HR=65, byte[29]=0x00 (not a 7-bit series checksum)
        legacy_pulse_frame = bytes([*ED_STORED_PREFIX, Series.PULSE, 0x00, 0x00, 0x73, 0x00, 0x00, 0x00, 0x79] + [0] * 20)
        buffer.write(legacy_pulse_frame)
        events = SerialPacketDetector.detect_and_decode_stream(buffer, P132_START)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].packet_type, "STORED_BLOCK")
        self.assertEqual(events[0].block_id, 2)
        self.assertEqual(events[0].spo2, 97)
        self.assertEqual(events[0].heart_rate, 65)
        self.assertEqual(events[0].timestamp, P132_START)
        self.assertFalse(SerialPacketDetector.last_block_type)
        self.assertIsNone(SerialPacketDetector.base_value)
        self.assertIsNone(SerialPacketDetector.pending_split)

    def test_spo2_series_then_corrupt_pulse_series_preserves_spo2_state(self):
        buffer = SerialByteStreamBuffer()
        saved_state = self._seed_spo2_series_with_pending_split(buffer)

        corrupt_pulse = bytearray(hwsim.ed_frames(2, hwsim.encode_series([72] * 42))[0])
        corrupt_pulse[-1] ^= 0x01
        buffer.write(bytes(corrupt_pulse))
        events = SerialPacketDetector.detect_and_decode_stream(buffer, P132_START)
        self.assertEqual([event.packet_type for event in events], ["CORRUPT_FRAME"])
        self.assertEqual(
            (
                SerialPacketDetector.last_block_id,
                SerialPacketDetector.last_sequence,
                SerialPacketDetector.base_value,
                SerialPacketDetector.pending_split,
                SerialPacketDetector.last_block_type,
                SerialPacketDetector.sample_index,
            ),
            saved_state,
        )

    def test_spo2_series_then_valid_pulse_series_resets_carried_state(self):
        buffer = SerialByteStreamBuffer()
        self._seed_spo2_series_with_pending_split(buffer)

        valid_pulse = hwsim.ed_frames(2, hwsim.encode_series([72] * 42))[0]
        buffer.write(valid_pulse)
        events = SerialPacketDetector.detect_and_decode_stream(buffer, P132_START)
        self.assertEqual(len(events), 38)
        self.assertEqual({event.packet_type for event in events}, {"STORED_BLOCK"})
        self.assertEqual({event.block_id for event in events}, {2})
        self.assertEqual({event.heart_rate for event in events}, {72})
        self.assertEqual({event.spo2 for event in events}, {None})
        self.assertEqual(events[0].timestamp, P132_START)
        self.assertFalse(SerialPacketDetector.last_block_type)
        self.assertEqual(SerialPacketDetector.base_value, 72)
        self.assertIsNone(SerialPacketDetector.pending_split)

    def test_same_parity_block_id_switch_resets_carried_state(self):
        buffer = SerialByteStreamBuffer()
        self._seed_spo2_series_with_pending_split(buffer)

        # Next session's SpO2 block (block_id=3, seq=0): same parity, different block_id
        next_session_spo2 = hwsim.ed_frames(3, hwsim.encode_series([92] * 42))[0]
        buffer.write(next_session_spo2)
        events = SerialPacketDetector.detect_and_decode_stream(buffer, P132_START)
        self.assertEqual(len(events), 38)
        self.assertFalse(any(event.sequence_gap for event in events))
        self.assertEqual({event.block_id for event in events}, {3})
        self.assertEqual({event.spo2 for event in events}, {92})
        self.assertEqual(events[0].timestamp, P132_START)
        self.assertEqual(SerialPacketDetector.base_value, 92)
        self.assertIsNone(SerialPacketDetector.pending_split)


class TestResyncStopsOnNonAckF0(unittest.TestCase):
    """P132 Bug #3: _resync_buffer must not skip non-ACK 0xF0 DEVICE_INFO frames."""

    def setUp(self):
        SerialPacketDetector.reset_decoder_state()
        self.addCleanup(SerialPacketDetector.reset_decoder_state)

    def test_junk_before_non_ack_f0_device_info_is_resynced(self):
        junk = bytes([0x12, 0x34, 0x56])
        device_info_frame = bytes([ResponseHeader.COMMAND_ACK, Opcode.HARDWARE_INFO, 2, 1, 3] + [0] * 11)
        events = SerialPacketDetector.detect_and_decode(junk + device_info_frame, P132_START)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].packet_type, "DEVICE_INFO")
        self.assertEqual(events[0].device_info.firmware_version, "v2.1.3")


class TestCorruptFramesAppendedToDownloadWarnings(unittest.TestCase):
    """P132 Bug #5: corrupt_frames warning must be appended to engine.download_warnings."""

    def test_corrupt_frame_warning_is_recorded_in_download_warnings(self):
        frames = hwsim.ed_frames(1, hwsim.encode_series([96] * 42))
        corrupt = bytearray(frames[0])
        corrupt[10] ^= 0x01  # break checksum
        corrupt_report = bytes(corrupt) + bytes(Framing.REPORT_LENGTH - len(corrupt))

        device = _StubDescriptorDevice(
            {"vid_hex": "28E9", "pid_hex": "028A"},
            backend_name="hidraw",
            replies=[None, None, corrupt_report],
        )
        with hwsim.VirtualClock().patch(), contextlib.redirect_stdout(io.StringIO()):
            engine = SerialDeviceEngine(device)
            engine.download_session(SessionInfo(session_id=1, user_id=1, record_count=42, stored_duration_seconds=42))
        self.assertTrue(
            any("failed their checksum" in warning for warning in engine.download_warnings),
            engine.download_warnings,
        )


def series_frames(values, series=1):
    return hwsim.ed_frames(series, hwsim.encode_series(values))


def stored(events):
    return [event for event in events if event.packet_type == "STORED_BLOCK"]


class DetectorTest(unittest.TestCase):
    def setUp(self):
        SerialPacketDetector.reset_decoder_state()
        self.addCleanup(SerialPacketDetector.reset_decoder_state)


class Finding01InfoChunkWithoutInfo(DetectorTest):
    def test_an_empty_firmware_chunk_does_not_raise(self):
        self.assertEqual(SerialPacketDetector.detect_and_decode(bytes([ResponseHeader.FIRMWARE_VERSION] + [0] * 15)), [])

    def test_a_9e_chunk_does_not_swallow_the_next_frame(self):
        frames = series_frames([95] * 42)
        events = SerialPacketDetector.detect_and_decode(bytes([ResponseHeader.GEOMETRY] + [0] * 15) + b"".join(frames))
        self.assertEqual(len(stored(events)), 42)


class Finding03SequenceHighByte(DetectorTest):
    def test_no_gap_when_the_sequence_passes_127(self):
        frames = series_frames([95 + (second // 50) % 3 for second in range(130 * 42)])
        self.assertGreater(len(frames), 129)
        events = SerialPacketDetector.detect_and_decode(b"".join(frames))
        self.assertFalse(any(event.sequence_gap for event in events))
        self.assertEqual(stored(events)[-1].sequence, len(frames) - 1)


class Finding04GapAcrossReports(DetectorTest):
    def test_a_frame_missing_between_two_reads_is_a_gap(self):
        frames = series_frames([95] * 200)
        buffer = SerialByteStreamBuffer()
        buffer.write(frames[0])
        SerialPacketDetector.detect_and_decode_stream(buffer, DETECTOR_START)
        buffer.write(frames[2])  # frame 1 lost
        events = SerialPacketDetector.detect_and_decode_stream(buffer, DETECTOR_START)
        self.assertTrue(events[0].sequence_gap)
        self.assertEqual(events[0].expected_sequence, 1)

    def test_consecutive_frames_in_two_reads_are_no_gap(self):
        frames = series_frames([95] * 200)
        buffer = SerialByteStreamBuffer()
        buffer.write(frames[0])
        SerialPacketDetector.detect_and_decode_stream(buffer, DETECTOR_START)
        buffer.write(frames[1])
        events = SerialPacketDetector.detect_and_decode_stream(buffer, DETECTOR_START)
        self.assertFalse(any(event.sequence_gap for event in events))


class Finding05SampleTimestamps(DetectorTest):
    def test_one_second_per_sample_across_reads_and_other_events(self):
        frames = series_frames([95] * 84)
        buffer = SerialByteStreamBuffer()
        buffer.write(hwsim.COMMAND_ACK_FRAME + frames[0])
        first = stored(SerialPacketDetector.detect_and_decode_stream(buffer, DETECTOR_START))
        buffer.write(frames[1])
        second = stored(SerialPacketDetector.detect_and_decode_stream(buffer, DETECTOR_START))
        times = [event.timestamp for event in first + second]
        self.assertEqual(len(times), 38 + 42)  # the first frame starts with the 2-byte base escape
        self.assertEqual(times, [DETECTOR_START + timedelta(seconds=index) for index in range(len(times))])


class Finding13OneDeltaDecoder(DetectorTest):
    def test_detector_and_shared_decoder_agree(self):
        values = [hwsim.long_spo2(0, second) for second in range(500)]
        frames = series_frames(values)
        state = {}
        shared = [value for frame in frames for value in decode_ed_subframes([frame], True, state)]
        detected = [event.spo2 for event in stored(SerialPacketDetector.detect_and_decode(b"".join(frames)))]
        self.assertEqual(detected, shared)
        self.assertEqual(shared, values)

    def test_detector_uses_the_shared_decoder(self):
        import inspect

        from fiedle400.engine import detector
        self.assertIn("decode_ed_subframes", inspect.getsource(detector))
        self.assertNotIn("high_nibble", inspect.getsource(detector))


class ScriptedDevice:
    """Answers reads from a list (`responses` marks it as a test double for the engine). Each
    read advances `clock` by `step` seconds when a VirtualClock is given."""

    def __init__(self, responses, clock=None, step=0.0):
        self.responses = list(responses)
        self.log = []  # ("write", bytes) / ("read", bytes or None)
        self.clock, self.step = clock, step

    def write_report(self, data):
        self.log.append(("write", bytes(data)))

    def read_report(self, size=Framing.REPORT_LENGTH):
        if self.clock is not None:
            self.clock.now += self.step
        report = self.responses.pop(0) if self.responses else None
        self.log.append(("read", report))
        return report

    def close(self):
        pass


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


def header_frame(sequence=0):
    # A single-sample stored frame as the older tests build it: SpO2 97, pulse 65.
    return bytes([*ED_STORED_PREFIX, 0x01, sequence, 0, 0x73, 0, 0x00, 0, 0x79] + [0] * 20)


def manual_subframe(opcode, sequence, base=97):
    body = [opcode, sequence & Framing.SEVEN_BIT_MASK, sequence >> Framing.SEVEN_BIT_SHIFT, 0, 0, base] + [0] * 13
    return bytes(body + [calculate_checksum_7bit(body)])


class LongRecordingDownload(unittest.TestCase):
    """psytrap, 2026-11-05: two consecutive 12 h Auto recordings plus 20 small Auto sessions, all
    downloaded in one go, every second compared with what the device holds."""

    def test_every_second_of_every_recording_arrives(self):
        device = hwsim.SyntheticOximeter()
        with hwsim.VirtualClock().patch(), quiet():
            engine = SerialDeviceEngine(device)
            sessions = engine.list_sessions()
            records = engine.download_all_sessions()
        self.assertEqual([(session.session_id, session.record_count) for session in sessions],
                         [(entry, samples) for _, entry, _, samples in hwsim.LONG_SESSIONS])
        self.assertEqual(len(records), sum(session[3] for session in hwsim.LONG_SESSIONS))
        for index, (_, entry, start, samples) in enumerate(hwsim.LONG_SESSIONS):
            spo2, pulse = hwsim.long_recording_values(index)
            got = [record for record in records if record["session_id"] == entry]
            self.assertEqual(len(got), samples, f"recording {entry}")
            wrong = next((second for second, record in enumerate(got)
                          if (record["spo2"], record["heart_rate"]) != (spo2[second], pulse[second])), None)
            self.assertIsNone(wrong, f"recording {entry}: first wrong second")  # no 43,200-item list diff
            first = datetime(2000 + start[0], *start[1:])
            self.assertEqual(got[0]["timestamp"], first.isoformat())
            self.assertEqual(got[-1]["timestamp"], (first + timedelta(seconds=samples - 1)).isoformat())

    def test_the_device_holds_two_12_hour_and_20_small_recordings(self):
        lengths = [session[3] for session in hwsim.LONG_SESSIONS]
        self.assertEqual(lengths[:2], [12 * 3600, 12 * 3600])
        self.assertEqual(len(lengths[2:]), 20)
        self.assertTrue(all(length <= 2 * 3600 for length in lengths[2:]))

    def test_the_two_12_hour_recordings_are_back_to_back(self):
        first, second = hwsim.LONG_SESSIONS[0], hwsim.LONG_SESSIONS[1]
        first_start = datetime(2000 + first[2][0], *first[2][1:])
        second_start = datetime(2000 + second[2][0], *second[2][1:])
        self.assertEqual(first[3], 12 * 3600)
        self.assertEqual(second[3], 12 * 3600)
        self.assertEqual(first_start + timedelta(seconds=first[3]), second_start)

    def test_offsets_past_16383_use_the_third_byte(self):
        device = hwsim.SyntheticOximeter()
        with hwsim.VirtualClock().patch(), quiet():
            SerialDeviceEngine(device).download_all_sessions()
        offsets = [offset for entry, series, offset in device.offsets_read if entry == 1 and series == 1]
        self.assertEqual(offsets, list(range(0, 43200, hwsim.LONG_REPLY_SAMPLES)))
        self.assertIn(16800, offsets)  # past 16383: needs the third offset byte

    def test_long_recordings_complete_without_untested_offset_warning(self):
        with hwsim.VirtualClock().patch(), quiet():
            engine = SerialDeviceEngine(hwsim.SyntheticOximeter())
            engine.download_all_sessions()
        self.assertEqual(engine.download_warnings, [])

    def test_single_reply_long_recording_matches_real_po400_framing(self):
        device = hwsim.SyntheticOximeter(
            sessions=((1, 2, (26, 12, 24, 4, 14, 13), 20175),),
            reply_samples=20175,
            framer=None,
        )
        with hwsim.VirtualClock().patch(), quiet():
            engine = SerialDeviceEngine(device)
            records = engine.download_all_sessions()
        self.assertEqual(len(records), 20175)
        self.assertEqual(device.offsets_read, [(2, 1, 0), (2, 2, 0)])
        self.assertEqual(engine.download_warnings, [])


class LongManualRecordingDownload(unittest.TestCase):
    """psytrap, 2026-11-05: one 12 h Manual-mode recording with the finger out for an hour
    towards the end; every second compared with what the device holds."""

    def download(self):
        device = hwsim.SyntheticManualOximeter()
        with hwsim.VirtualClock().patch(), quiet():
            engine = SerialDeviceEngine(device)
            sessions = engine.list_sessions()
            records = engine.download_all_sessions()
        return device, engine, sessions, records

    def test_the_recording_is_listed_as_one_12_hour_manual_session(self):
        _, _, sessions, _ = self.download()
        self.assertEqual(len(sessions), 1)
        self.assertTrue(sessions[0].manual)
        self.assertEqual(sessions[0].record_count, 12 * 3600)
        self.assertEqual(sessions[0].timestamp, datetime(2026, 11, 8, 21, 0, 0))

    def test_every_second_arrives(self):
        _, engine, _, records = self.download()
        expected = hwsim.manual_records()
        self.assertEqual(len(records), len(expected))
        got = [(record["spo2"], record["heart_rate"]) for record in records]
        wrong = next((second for second in range(len(expected)) if got[second] != expected[second]), None)
        self.assertIsNone(wrong, "first wrong second")
        self.assertEqual(records[0]["timestamp"], "2026-11-08T21:00:00")
        self.assertEqual(records[-1]["timestamp"], "2026-11-09T08:59:59")
        self.assertEqual(engine.download_warnings, [])

    def test_the_finger_is_out_for_one_hour_towards_the_end(self):
        _, _, _, records = self.download()
        missing = [second for second, record in enumerate(records) if record["spo2"] is None]
        self.assertEqual(missing, list(range(hwsim.MANUAL_FINGER_OUT, hwsim.MANUAL_FINGER_BACK)))
        self.assertEqual(len(missing), 3600)
        self.assertGreater(hwsim.MANUAL_FINGER_OUT, 10 * 3600)
        self.assertIsNotNone(records[-1]["spo2"])  # the finger is back for the last 26 minutes

    def test_both_series_are_read_in_one_request_each(self):
        device, _, _, _ = self.download()
        self.assertEqual(device.requests, [(manual.SPO2_REQUEST, 0), (manual.PULSE_REQUEST, 0)])  # 1600 subframes, no resume


class Finding01OffsetPast14Bits(unittest.TestCase):
    def test_third_offset_byte(self):
        command = build_session_page_command(1, 1, 16384 + 5, 1)
        self.assertEqual(list(command[5:8]), [5, 0, 1])
        self.assertEqual(command[8], calculate_checksum_7bit(command[:8]))

    def test_short_offsets_send_the_same_bytes_as_before(self):
        command = build_session_page_command(Series.PULSE, 3, 300, 1)
        expected_body = [
            Opcode.STORAGE_READ,
            StorageSubcommand.READ_BLOCK,
            Series.PULSE,
            0x01,
            0x03,
            300 & Framing.SEVEN_BIT_MASK,
            300 >> Framing.SEVEN_BIT_SHIFT,
            0x00,
        ]
        self.assertEqual(list(command[:9]), expected_body + [calculate_checksum_7bit(expected_body)])


class Finding02ManualFrameAcrossReads(unittest.TestCase):
    def test_subframe_split_over_two_reads_is_kept(self):
        frame = manual_subframe(manual.SPO2_DATA, 0)
        engine = SerialDeviceEngine(ScriptedDevice([frame[:9], frame[9:]]))
        got = engine._manual_frames(lambda frames: bool(frames), timeout=0.5)
        self.assertEqual(got, [frame])

    def test_split_frames_returns_the_cut_tail(self):
        frame = manual_subframe(manual.PULSE_DATA, 3)
        frames, rest = manual.split_frames(frame + frame[:5])
        self.assertEqual((frames, rest), ([frame], frame[:5]))


class Finding03LongPageReply(unittest.TestCase):
    def test_a_reply_longer_than_2_s_is_read_in_its_own_loop(self):
        clock = hwsim.VirtualClock()
        frames = [header_frame() for _ in range(40)]
        device = ScriptedDevice([None] * 4 + frames, clock=clock, step=0.1)  # 4 s of reply
        with clock.patch(), quiet():
            engine = SerialDeviceEngine(device)
            records = engine.download_session(SessionInfo(session_id=1, user_id=1, record_count=40,
                                                          stored_duration_seconds=40))
        self.assertEqual(len(records), 40)
        pulse_prefix = bytes([Opcode.STORAGE_READ, StorageSubcommand.READ_BLOCK, Series.PULSE])
        pulse_requests = [index for index, (kind, data) in enumerate(device.log)
                          if kind == "write" and data[:3] == pulse_prefix]
        last_frame_read = max(index for index, (kind, data) in enumerate(device.log) if kind == "read" and data)
        self.assertTrue(not pulse_requests or pulse_requests[0] > last_frame_read)


EB = _pad64(ResponseHeader.LIVE_STREAM, 0x00, 0x04, 64, 0x00, 96)


class Finding04And05StreamDrain(unittest.TestCase):
    def test_non_stream_reply_after_the_stream_is_kept(self):
        reply = hwsim.COMMAND_ACK_FRAME + bytes(Framing.REPORT_LENGTH - len(hwsim.COMMAND_ACK_FRAME))
        engine = SerialDeviceEngine(ScriptedDevice([EB] * 10 + [EB, reply]))
        engine.wait_for_eb_stream(target_count=10, max_timeout=2.0)
        self.assertEqual(engine.buffer.peek(2), hwsim.COMMAND_ACK_FRAME)

    def test_drain_waits_200_ms_for_late_stream_reports(self):
        device = ScriptedDevice([EB] * 10 + [None, None, None, EB])
        engine = SerialDeviceEngine(device)
        engine.wait_for_eb_stream(target_count=10, max_timeout=2.0)
        self.assertEqual(device.responses, [])  # the late report was drained, not left for later


class Finding06FlushClearsTheBuffer(unittest.TestCase):
    def test_partial_frame_is_dropped(self):
        engine = SerialDeviceEngine(ScriptedDevice([]))
        engine.buffer.write(bytes([*ED_STORED_PREFIX, 0x01]))
        engine._manual_carry = bytes([manual.SPO2_DATA, 0x00])
        engine._flush_before_command()
        self.assertEqual((len(engine.buffer), engine._manual_carry), (0, b""))


class FailingDevice:
    def read_report(self, size=Framing.REPORT_LENGTH):
        raise OSError(19, "No such device")

    def write_report(self, data):
        pass

    def close(self):
        pass


class Finding07UnplugIsAnError(unittest.TestCase):
    def test_reader_failure_is_raised(self):
        engine = SerialDeviceEngine(FailingDevice(), background_reader=True)
        engine._reader_thread.join(timeout=2)
        with self.assertRaises(engine_device.DeviceDisconnectedError):
            engine._dequeue_report()
        engine.close()

    def test_cli_reports_it_without_a_traceback_hint(self):
        def handler(args):
            raise engine_device.DeviceDisconnectedError("The device stopped answering (unplugged?): x")

        with patch("sys.stderr", new_callable=io.StringIO) as error_output:
            self.assertEqual(cli.run_guarded(handler, None), 1)
        self.assertIn("stopped answering", error_output.getvalue())
        self.assertNotIn("unexpected error", error_output.getvalue())


def recording(entry, timestamp, count):
    return SessionInfo(session_id=entry, user_id=1, record_count=count, stored_duration_seconds=count,
                       timestamp=timestamp)


class Finding08SingleEraseVerification(unittest.TestCase):
    def _clear(self, before, after, session_id=1):
        engine = SerialDeviceEngine(ScriptedDevice([]))
        with patch.object(engine, "list_sessions", return_value=after), \
                patch.object(engine, "_clear_auto_entry"), \
                patch.object(engine, "_clear_auto_all", return_value=0), quiet():
            return engine._clear_auto(session_id, before)

    def test_missing_start_times(self):
        before = [recording(1, None, 60), recording(2, None, 120)]
        self.assertTrue(self._clear(before, [recording(1, None, 120)]))

    def test_twin_with_the_same_start(self):
        start = datetime(2026, 11, 1, 22, 0, 0)
        before = [recording(1, start, 60), recording(2, start, 60)]
        self.assertTrue(self._clear(before, [recording(1, start, 60)]))

    def test_nothing_erased_is_a_failure(self):
        start = datetime(2026, 11, 1, 22, 0, 0)
        before = [recording(1, start, 60), recording(2, start, 60)]
        self.assertFalse(self._clear(before, list(before)))

    def test_erase_all_needs_an_empty_list(self):
        before = [recording(1, None, 60)]
        self.assertTrue(self._clear(before, [], session_id=0))
        self.assertFalse(self._clear(before, [recording(1, datetime(2026, 1, 1), 5)], session_id=0))


class Finding10LateReplyKeepsTheSerial(unittest.TestCase):
    def test_first_serial_reply_wins(self):
        def text_report(opcode, text):
            body = bytes([opcode]) + text.encode().ljust(15, b"\x00")
            return body + bytes(Framing.REPORT_LENGTH - len(body))

        responses = [None, None, None, None,  # handshake, clock, AD, 81
                     None,                    # nothing stale before 8E: the flush ends here
                     text_report(ResponseHeader.MODEL_DESCRIPTOR, "SN123456"),
                     text_report(ResponseHeader.MODEL_DESCRIPTOR, "LATE9999"),
                     None]
        engine = SerialDeviceEngine(ScriptedDevice(responses))
        with patch("fiedle400.engine.device.time.sleep"):
            info = engine.read_device_info()["device_info"]
        self.assertEqual(info.serial_number, "SN123456")

    def test_stale_reply_before_the_query_is_flushed(self):
        stale = bytes([ResponseHeader.MODEL_DESCRIPTOR]) + b"STALE000".ljust(15, b"\x00") + bytes(Framing.REPORT_LENGTH - 16)
        real = bytes([ResponseHeader.MODEL_DESCRIPTOR]) + b"SN123456".ljust(15, b"\x00") + bytes(Framing.REPORT_LENGTH - 16)
        engine = SerialDeviceEngine(ScriptedDevice([None, None, None, None, stale, None, real]))
        with patch("fiedle400.engine.device.time.sleep"):
            info = engine.read_device_info()["device_info"]
        self.assertEqual(info.serial_number, "SN123456")


class Finding11StaleRepeatsDoNotEndARound(unittest.TestCase):
    def test_stale_repeat_does_not_force_a_resume(self):
        clock = hwsim.VirtualClock()
        first, second = manual_subframe(manual.SPO2_DATA, 0), manual_subframe(manual.SPO2_DATA, 1)
        # Subframe 0, a pause that ends the round, then a stale repeat of 0 before subframe 1.
        device = ScriptedDevice([first, None, None, None, None, first, second], clock=clock, step=0.1)
        with clock.patch():
            engine = SerialDeviceEngine(device)
            values = engine._manual_series(manual.SPO2_REQUEST, manual.SPO2_DATA, 2 * manual.SAMPLES_PER_SUBFRAME)
        self.assertEqual(len(values), 54)
        stop_prefix = bytes([manual.SPO2_REQUEST, manual.SERIES_STOP_FLAG])
        resumes = [data for kind, data in device.log if kind == "write" and data[:2] == stop_prefix]
        self.assertEqual(resumes, [])


class Finding12BufferCapacity(unittest.TestCase):
    def test_oversized_write_is_capped_and_counted(self):
        buffer = SerialByteStreamBuffer(max_capacity=8)
        buffer.write(bytes(range(20)))
        self.assertEqual((len(buffer), buffer.dropped_bytes, buffer.peek(1)), (8, 12, bytes([12])))

    def test_overflow_during_a_download_is_a_warning(self):
        engine = SerialDeviceEngine(ScriptedDevice([None, None, header_frame()]))
        engine.buffer = SerialByteStreamBuffer(max_capacity=16)
        with quiet():
            engine.download_session(SessionInfo(session_id=1, user_id=1, record_count=1, stored_duration_seconds=1))
        self.assertTrue(any("overflowed" in warning for warning in engine.download_warnings))


class Finding13EveryCommandIsInTheDump(unittest.TestCase):
    def test_device_info_and_index_commands_are_traced(self):
        engine = SerialDeviceEngine(ScriptedDevice([]))
        engine.dump_file = io.StringIO()
        with patch("fiedle400.engine.device.time.sleep"):
            engine.read_device_info()
            engine._list_sessions_once()
            engine.read_rtc_time()
            engine.unlock_handshake()
        out_lines = [line for line in engine.dump_file.getvalue().splitlines() if "[OUT]" in line]
        self.assertGreaterEqual(len(out_lines), 11)


class TestSetDeviceIdEngine(unittest.TestCase):
    def _fe03_reply(self, text: str) -> bytes:
        frame = bytearray([ResponseHeader.USER_PROFILE, PROFILE_INFO_DEVICE_ID_SUBINDEX]) + bytearray(
            text.rjust(7, " ").encode("ascii")
        )
        frame.append(calculate_checksum_7bit(frame))
        return bytes(frame) + bytes(Framing.REPORT_LENGTH - len(frame))

    def test_detector_decodes_ff_ack_and_fe03_profile(self):
        ack_frame = bytes.fromhex("ff007f")
        events = SerialPacketDetector.detect_and_decode(ack_frame + bytes(Framing.REPORT_LENGTH - len(ack_frame)))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].packet_type, "SET_DEVICE_INFO_ACK")
        self.assertEqual(events[0].status_flags, 0)

        profile_events = SerialPacketDetector.detect_and_decode(self._fe03_reply("Alice"))
        self.assertEqual(len(profile_events), 1)
        self.assertEqual(profile_events[0].packet_type, "SERIAL_PROFILE")
        self.assertEqual(profile_events[0].device_info.device_id, "Alice")

    def test_set_device_id_writes_verifies_ack_and_rereads(self):
        ack_frame = bytes.fromhex("ff007f")
        ack = ack_frame + bytes(Framing.REPORT_LENGTH - len(ack_frame))
        reread = self._fe03_reply("Alice")
        # Replies: unlock flush (None), 0xFF ACK, read_device_id flush (None), 0xFE 03 reply
        device = ScriptedDevice([None, ack, None, reread])
        engine = SerialDeviceEngine(device)
        confirmed = engine.set_device_id("Alice")
        self.assertEqual(confirmed, "Alice")
        writes = [data for kind, data in device.log if kind == "write"]
        set_prefix = bytes([Opcode.SET_DEVICE_INFO, SET_DEVICE_ID_SUBINDEX])
        self.assertTrue(any(w[:2] == set_prefix for w in writes))
        set_write = next(w for w in writes if w[:2] == set_prefix)
        self.assertEqual(set_write[2:9], b"  Alice")
        self.assertEqual(set_write[9], calculate_checksum_7bit(set_write[:9]))

    def test_set_device_id_raises_on_nack_or_timeout(self):
        nack_body = [ResponseHeader.SET_DEVICE_INFO_ACK, 0x01]
        nack = _pad64(*nack_body, calculate_checksum_7bit(nack_body))
        engine_nack = SerialDeviceEngine(ScriptedDevice([None, nack]))
        with self.assertRaises(RuntimeError) as caught:
            engine_nack.set_device_id("Alice")
        self.assertIn("rejected", str(caught.exception))

        clock = hwsim.VirtualClock()
        engine_timeout = SerialDeviceEngine(ScriptedDevice([], clock=clock, step=0.2))
        with clock.patch(), self.assertRaises(RuntimeError) as caught_timeout:
            engine_timeout.set_device_id("Alice")
        self.assertIn("no 0xFF ACK", str(caught_timeout.exception))

    def test_set_device_id_raises_on_readback_mismatch(self):
        ack_frame = bytes.fromhex("ff007f")
        ack = ack_frame + bytes(Framing.REPORT_LENGTH - len(ack_frame))
        stale_reread = self._fe03_reply("user")
        device = ScriptedDevice([None, ack, None, stale_reread])
        engine = SerialDeviceEngine(device)
        with self.assertRaises(RuntimeError) as caught:
            engine.set_device_id("Alice")
        self.assertIn("read-back returned 'user' instead of 'Alice'", str(caught.exception))

    def test_corrupt_fe03_noise_resyncs_without_swallowing_following_frame(self):
        # Corrupt 0xFE 0x03 prefix (3 bytes of noise) followed immediately by a valid
        # 0xFF 0x00 0x7F ACK and a valid 0xFE 0x03 Device ID reply.
        corrupt_prefix = bytes([ResponseHeader.USER_PROFILE, PROFILE_INFO_DEVICE_ID_SUBINDEX, 0x00])
        valid_ack = bytes.fromhex("ff007f")
        valid_profile = self._fe03_reply("Bob")[:10]
        stream = corrupt_prefix + valid_ack + valid_profile
        events = SerialPacketDetector.detect_and_decode(stream)
        self.assertEqual([event.packet_type for event in events], ["SET_DEVICE_INFO_ACK", "SERIAL_PROFILE"])
        self.assertEqual(events[0].status_flags, 0)
        self.assertEqual(events[1].device_info.device_id, "Bob")


class TestBackgroundReaderFlushBarrier(unittest.TestCase):
    """P091: deterministic synchronization tests for `_flush_before_command()` with the
    background HID reader thread active."""

    def test_in_flight_stale_report_is_discarded_across_flush_barrier(self):
        stale_report = bytes([ResponseHeader.MODEL_DESCRIPTOR]) + b"STALE000".ljust(Framing.REPORT_LENGTH - 1, b"\x00")
        fresh_report = bytes([ResponseHeader.MODEL_DESCRIPTOR]) + b"FRESH001".ljust(Framing.REPORT_LENGTH - 1, b"\x00")
        read_started = threading.Event()
        release_stale = threading.Event()
        post_flush: queue.Queue[bytes] = queue.Queue()

        class BlockingFirstReadDevice:
            def __init__(self):
                self._first = True

            def read_report(self, size=Framing.REPORT_LENGTH):
                if self._first:
                    self._first = False
                    read_started.set()
                    release_stale.wait(timeout=2.0)
                    return stale_report
                try:
                    return post_flush.get_nowait()
                except queue.Empty:
                    return None

            def write_report(self, data):
                return len(data)

            def close(self):
                release_stale.set()

        engine = SerialDeviceEngine(BlockingFirstReadDevice(), background_reader=True)
        self.addCleanup(engine.close)
        self.assertTrue(engine._use_background_reader)
        self.assertTrue(read_started.wait(timeout=2.0))

        flush_done = threading.Event()

        def run_flush():
            engine._flush_before_command()
            flush_done.set()

        flush_thread = threading.Thread(target=run_flush)
        flush_thread.start()

        # Wait until _flush_before_command() has bumped _flush_gen and entered the barrier.
        deadline = time.monotonic() + 2.0
        while engine._flush_gen < 1 and time.monotonic() < deadline:
            time.sleep(0.001)
        self.assertEqual(engine._flush_gen, 1)
        self.assertFalse(flush_done.is_set())

        # Release the stale report that was already in flight before the flush started.
        release_stale.set()
        self.assertTrue(flush_done.wait(timeout=2.0))
        flush_thread.join(timeout=2.0)

        # Stale report must be discarded; only the fresh post-flush report may be delivered.
        self.assertIsNone(engine.read_raw_report())
        post_flush.put(fresh_report)
        self.assertEqual(engine.read_raw_report(timeout=1.0), fresh_report)

    def test_back_to_back_flush_and_reply_cycles_never_leak_stale_reports(self):
        class TaggedReplyDevice:
            def __init__(self):
                self._lock = threading.Lock()
                self._inbound: list[bytes] = []

            def inject_stale(self, report: bytes):
                with self._lock:
                    self._inbound.append(report)

            def write_report(self, data):
                tx_id = data[0]
                reply = _pad64(ResponseHeader.MODEL_DESCRIPTOR, tx_id)
                with self._lock:
                    self._inbound.append(reply)
                return len(data)

            def read_report(self, size=Framing.REPORT_LENGTH):
                with self._lock:
                    return self._inbound.pop(0) if self._inbound else None

            def close(self):
                pass

        device = TaggedReplyDevice()
        engine = SerialDeviceEngine(device, background_reader=True)
        self.addCleanup(engine.close)
        self.assertTrue(engine._use_background_reader)

        stale = _pad64(0xEE, 0xFF)
        for tx_id in range(1, 51):
            # Queue stale reports right before flushing.
            device.inject_stale(stale)
            device.inject_stale(stale)
            engine._flush_before_command()
            engine._write_report(_pad64(tx_id))
            reply = engine.read_raw_report(timeout=1.0)
            self.assertIsNotNone(reply, f"missing reply on tx {tx_id}")
            assert reply is not None
            self.assertEqual(
                reply[:2],
                bytes([ResponseHeader.MODEL_DESCRIPTOR, tx_id]),
                f"cross-transaction leak on tx {tx_id}",
            )

    def test_disconnect_during_flush_wakes_barrier_and_raises_on_next_dequeue(self):
        read_started = threading.Event()
        release_error = threading.Event()

        class DisconnectMidReadDevice:
            def read_report(self, size=Framing.REPORT_LENGTH):
                read_started.set()
                release_error.wait(timeout=2.0)
                raise OSError(19, "No such device")

            def write_report(self, data):
                return len(data)

            def close(self):
                release_error.set()

        engine = SerialDeviceEngine(DisconnectMidReadDevice(), background_reader=True)
        self.addCleanup(engine.close)
        self.assertTrue(read_started.wait(timeout=2.0))

        def trigger_disconnect():
            deadline = time.monotonic() + 2.0
            while engine._flush_gen < 1 and time.monotonic() < deadline:
                time.sleep(0.001)
            release_error.set()

        releaser = threading.Thread(target=trigger_disconnect)
        releaser.start()

        started = time.monotonic()
        engine._flush_before_command()
        elapsed = time.monotonic() - started
        releaser.join(timeout=2.0)

        self.assertLess(elapsed, engine_device.FLUSH_BARRIER_TIMEOUT)
        with self.assertRaises(engine_device.DeviceDisconnectedError):
            engine._dequeue_report()


if __name__ == "__main__":
    unittest.main()

