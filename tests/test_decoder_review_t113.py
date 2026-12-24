"""T-113: the frame-detector and protocol-decoder review findings (numbers as in the ticket).

#2 (steady readings) is tested by tests/test_engine_review_t112.py's long-recording download.
"""

import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwsim  # noqa: E402

from fiedle400.engine.buffer import SerialByteStreamBuffer  # noqa: E402
from fiedle400.engine.detector import SerialPacketDetector  # noqa: E402
from fiedle400.protocol import manual  # noqa: E402
from fiedle400.protocol.commands import build_storage_block_command  # noqa: E402
from fiedle400.protocol.decompression import decode_ed_subframes  # noqa: E402
from fiedle400.protocol.parsers import (  # noqa: E402
    parse_device_info,
    parse_ed_data_frames,
    parse_serial_response,
)

START = datetime(2026, 11, 5, 22, 0, 0)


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
        self.assertEqual(SerialPacketDetector.detect_and_decode(bytes([0x81] + [0] * 15)), [])

    def test_a_9e_chunk_does_not_swallow_the_next_frame(self):
        frames = series_frames([95] * 42)
        events = SerialPacketDetector.detect_and_decode(bytes([0x9E] + [0] * 15) + b"".join(frames))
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
        SerialPacketDetector.detect_and_decode_stream(buffer, START)
        buffer.write(frames[2])  # frame 1 lost
        events = SerialPacketDetector.detect_and_decode_stream(buffer, START)
        self.assertTrue(events[0].sequence_gap)
        self.assertEqual(events[0].expected_sequence, 1)

    def test_consecutive_frames_in_two_reads_are_no_gap(self):
        frames = series_frames([95] * 200)
        buffer = SerialByteStreamBuffer()
        buffer.write(frames[0])
        SerialPacketDetector.detect_and_decode_stream(buffer, START)
        buffer.write(frames[1])
        events = SerialPacketDetector.detect_and_decode_stream(buffer, START)
        self.assertFalse(any(event.sequence_gap for event in events))


class Finding05SampleTimestamps(DetectorTest):
    def test_one_second_per_sample_across_reads_and_other_events(self):
        frames = series_frames([95] * 84)
        buffer = SerialByteStreamBuffer()
        buffer.write(bytes([0xF0, 0x70]) + frames[0])
        first = stored(SerialPacketDetector.detect_and_decode_stream(buffer, START))
        buffer.write(frames[1])
        second = stored(SerialPacketDetector.detect_and_decode_stream(buffer, START))
        times = [event.timestamp for event in first + second]
        self.assertEqual(len(times), 38 + 42)  # the first frame starts with the 2-byte base escape
        self.assertEqual(times, [START + timedelta(seconds=index) for index in range(len(times))])


class Finding06And07ParserChecksum(unittest.TestCase):
    def test_a_bad_checksum_gives_no_samples(self):
        frame = series_frames([95] * 42)[0]
        broken = frame[:29] + bytes([(frame[29] + 1) & 0x7F])
        self.assertEqual(parse_ed_data_frames(broken, START), [])

    def test_a_bad_checksum_is_not_read_as_a_live_frame(self):
        # Bytes 3 and 5 (sequence 60, mask 95) used to come back as hr=60, spo2=95.
        frame = bytes([0xED, 0x04, 0x01, 60, 0, 95, 0, 0] + [0x11] * 21)
        broken = frame + bytes([(sum(frame) + 1) & 0x7F])
        self.assertEqual(parse_ed_data_frames(broken, START), [])

    def test_a_zero_checksum_byte_is_not_a_pass(self):
        frame = series_frames([95] * 42)[0]
        self.assertNotEqual(frame[29], 0)
        self.assertEqual(parse_ed_data_frames(frame[:29] + b"\x00", START), [])


class Finding08ParserSeriesAndState(unittest.TestCase):
    def test_odd_block_ids_are_spo2(self):
        frame = series_frames([95] * 42, series=3)[0]
        points = parse_ed_data_frames(frame, START)
        self.assertEqual({point.spo2 for point in points}, {95})

    def test_a_base_set_in_an_earlier_frame_carries_over(self):
        frames = series_frames([95] * 100)
        state = {}
        first = parse_ed_data_frames(frames[0], START, state=state)
        second = parse_ed_data_frames(frames[1], START, state=state)
        self.assertEqual({point.spo2 for point in first + second}, {95})
        self.assertEqual(len(first + second), 38 + 42)


class Finding09ModelReplyLength(unittest.TestCase):
    def test_the_checksum_is_not_part_of_the_name(self):
        reply = bytes([0xF1]) + b"50F     " + bytes([0x41]) + bytes(5)
        self.assertEqual(parse_serial_response(reply)[0], "50F")


class Finding10SerialZeroBytes(unittest.TestCase):
    def test_inner_zero_bytes_are_kept(self):
        with_zero = bytes([0xF0, 0, 1, 2, 3, 0x12, 0x00, 0x34, 0, 0, 0, 0, 0, 0, 0, 0])
        without = bytes([0xF0, 0, 1, 2, 3, 0x12, 0x34, 0, 0, 0, 0, 0, 0, 0, 0, 0])
        self.assertNotEqual(parse_device_info(with_zero).serial_number, parse_device_info(without).serial_number)
        self.assertEqual(parse_device_info(with_zero).serial_number, "120034")


class Finding11SevenBitCommand(unittest.TestCase):
    def test_checksum_and_ids_are_7_bit(self):
        command = build_storage_block_command(1, 93)
        self.assertEqual(command[8], sum(command[:8]) & 0x7F)
        self.assertTrue(all(byte < 0x80 for byte in command[1:9]))


class Finding12ManualResync(unittest.TestCase):
    def test_a_valid_subframe_inside_a_broken_span_is_kept(self):
        good = hwsim.manual_data_subframe(manual.SPO2_DATA, 5, [95] * 27)
        stream = bytes([manual.SPO2_DATA, 1, 2, 3]) + good  # a stray D3 four bytes before it
        frames, rest = manual.split_frames(stream)
        self.assertEqual(frames, [good])
        self.assertEqual(rest, b"")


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


if __name__ == "__main__":
    unittest.main()
