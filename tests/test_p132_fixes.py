"""Regression tests for P132 Passes 3 & 4 quick fixes (Blocker #1, Bugs #2-#5)."""

import contextlib
import io
import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwsim  # noqa: E402

from fiedle400.engine.buffer import SerialByteStreamBuffer  # noqa: E402
from fiedle400.engine.detector import SerialPacketDetector  # noqa: E402
from fiedle400.engine.device import SerialDeviceEngine  # noqa: E402
from fiedle400.protocol import SessionInfo  # noqa: E402
from fiedle400.protocol.decompression import decode_ed_subframes  # noqa: E402

START = datetime(2026, 12, 24, 12, 0, 0)


def _pack_ed_subframe(block_id: int, sequence: int, payload_21: bytes) -> bytes:
    """Packs a 21-byte unmasked payload into a valid 30-byte 0xED 0x04 subframe."""
    assert len(payload_21) == 21
    masks = [0, 0, 0]
    for index, byte in enumerate(payload_21):
        if byte & 0x80:
            masks[index // 7] |= 1 << (index % 7)
    frame = [0xED, 0x04, block_id, sequence & 0x7F, (sequence >> 7) & 0x7F] + masks + [
        byte & 0x7F for byte in payload_21
    ]
    frame.append(sum(frame) & 0x7F)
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

    def read_report(self, size=64):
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


class TestCorruptFrameLeavesDetectorStateUntouched(unittest.TestCase):
    """P132 Bug #2: bad-checksum 0xED 0x04 frames must not mutate carried detector state."""

    def setUp(self):
        SerialPacketDetector.reset_decoder_state()
        self.addCleanup(SerialPacketDetector.reset_decoder_state)

    def test_corrupt_frame_with_flipped_block_id_and_sequence_preserves_state(self):
        frames = hwsim.ed_frames(1, hwsim.encode_series([96] * 100))
        buffer = SerialByteStreamBuffer()

        # Frame 0 (valid) establishes block_id=1, sequence=0, base_value=96, sample_index=38
        buffer.write(frames[0])
        first_events = SerialPacketDetector.detect_and_decode_stream(buffer, START)
        self.assertEqual(len(first_events), 38)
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
        corrupt_events = SerialPacketDetector.detect_and_decode_stream(buffer, START)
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
        next_events = SerialPacketDetector.detect_and_decode_stream(buffer, START)
        self.assertEqual(len(next_events), 42)
        self.assertFalse(any(event.sequence_gap for event in next_events))
        self.assertEqual({event.spo2 for event in next_events}, {96})


class TestResyncStopsOnNonAckF0(unittest.TestCase):
    """P132 Bug #3: _resync_buffer must not skip non-ACK 0xF0 DEVICE_INFO frames."""

    def setUp(self):
        SerialPacketDetector.reset_decoder_state()
        self.addCleanup(SerialPacketDetector.reset_decoder_state)

    def test_junk_before_non_ack_f0_device_info_is_resynced(self):
        junk = bytes([0x12, 0x34, 0x56])
        device_info_frame = bytes([0xF0, 0xAD, 2, 1, 3] + [0] * 11)
        events = SerialPacketDetector.detect_and_decode(junk + device_info_frame, START)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].packet_type, "DEVICE_INFO")
        self.assertEqual(events[0].device_info.firmware_version, "v2.1.3")


class TestSplitTerminatorAcrossSubframes(unittest.TestCase):
    """P132 Bug #4: 0xFF at byte 28 followed by 0xFF at byte 0 of next subframe must terminate."""

    def test_split_ff_ff_terminator_stops_decoding(self):
        # Frame 0: base 96 (0xF6 0xF0), 18 zero-delta bytes (36 samples of 96), then 0xFF at index 20
        payload_0 = bytes([0xF6, 0xF0]) + bytes([0x00] * 18) + bytes([0xFF])
        # Frame 1: starts with 0xFF (completing 0xFF 0xFF terminator), followed by trailing data that must not decode
        payload_1 = bytes([0xFF]) + bytes([0x00] * 20)
        subframe_0 = _pack_ed_subframe(1, 0, payload_0)
        subframe_1 = _pack_ed_subframe(1, 1, payload_1)

        state = {}
        samples = decode_ed_subframes([subframe_0, subframe_1], is_spo2=True, state=state)
        self.assertEqual(samples, [96] * 36)
        self.assertIsNone(state["pending_split"])


class TestCorruptFramesAppendedToDownloadWarnings(unittest.TestCase):
    """P132 Bug #5: corrupt_frames warning must be appended to engine.download_warnings."""

    def test_corrupt_frame_warning_is_recorded_in_download_warnings(self):
        frames = hwsim.ed_frames(1, hwsim.encode_series([96] * 42))
        corrupt = bytearray(frames[0])
        corrupt[10] ^= 0x01  # break checksum
        corrupt_report = bytes(corrupt) + bytes(64 - len(corrupt))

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


if __name__ == "__main__":
    unittest.main()
