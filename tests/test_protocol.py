import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwsim  # noqa: E402

from fiedle400.protocol import (  # noqa: E402
    Commands,
    Decompression,
    Framing,
    Opcode,
    Parsers,
    ResponseHeader,
    SessionInfo,
    StorageSubcommand,
    calculate_checksum_7bit,
    decode_ed_subframes,
    decode_usb_vid_pid,
    manual,
)
from fiedle400.protocol.commands import (  # noqa: E402
    SET_DEVICE_ID_SUBINDEX,
    build_storage_block_command,
)
from fiedle400.protocol.parsers import (  # noqa: E402
    PROFILE_INFO_DEVICE_ID_SUBINDEX,
    parse_device_info,
    parse_ed_data_frames,
    parse_serial_response,
)

REVIEW_START = datetime(2026, 11, 5, 22, 0, 0)


def _series_frames(values, series=1):
    return hwsim.ed_frames(series, hwsim.encode_series(values))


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
        ResponseHeader.STORED_DATA,
        Decompression.ED_STORED_SUBTYPE,
        block_id,
        sequence & Framing.SEVEN_BIT_MASK,
        (sequence >> Framing.SEVEN_BIT_SHIFT) & Framing.SEVEN_BIT_MASK,
    ] + masks + [byte & Framing.SEVEN_BIT_MASK for byte in payload_21]
    frame.append(calculate_checksum_7bit(frame))
    return bytes(frame)


class TestProtocol(unittest.TestCase):

    def test_commands_build_hid(self):
        test_opcode = 0xAF
        command = Commands.build_hid(test_opcode)
        self.assertEqual(len(command), Framing.REPORT_LENGTH)
        self.assertEqual(command[0], Framing.HEADER_BYTE_0)
        self.assertEqual(command[1], Framing.HEADER_BYTE_1)
        self.assertEqual(command[2], test_opcode)
        self.assertEqual(command[3], Framing.PADDING_BYTE)

    def test_commands_unlock_handshake(self):
        command = Commands.unlock_handshake()
        self.assertEqual(len(command), Framing.REPORT_LENGTH)
        self.assertEqual(command[0], Framing.HEADER_BYTE_0)
        self.assertEqual(command[1], Framing.HEADER_BYTE_1)
        self.assertEqual(command[2], Opcode.UNLOCK_HANDSHAKE)
        self.assertEqual(command[9], Framing.HEADER_BYTE_0)
        self.assertEqual(command[10], Framing.HEADER_BYTE_1)
        self.assertEqual(command[11], Opcode.STORAGE_NEGOTIATION)

    def test_parse_30byte_ed_subframes(self):
        # Sample 30-byte 0xED 0x04 SpO2 subframe with valid 7-bit checksum:
        # ed 04 01 00 00 03 00 00 76 71 10 00 ... chk=0x7D
        # 0x76, 0x71 with m0=0x03 unmask to 0xF6 0xF1 -> Base SpO2 = 97.
        # Byte 10: 0x10 -> Delta nibbles: 97-1 = 96%, 97-0 = 97%.
        raw = bytes([ResponseHeader.STORED_DATA, Decompression.ED_STORED_SUBTYPE, 0x01, 0x00, 0x00, 0x03, 0x00, 0x00, 0x76, 0x71, 0x10] + [0] * 18)
        checksum = calculate_checksum_7bit(raw[:Decompression.ED_SUBFRAME_PAYLOAD_END])
        raw_full = raw[:Decompression.ED_SUBFRAME_PAYLOAD_END] + bytes([checksum])

        points = Parsers.parse_ed_frames(raw_full)
        self.assertGreater(len(points), 0)
        self.assertEqual(points[0].spo2, 96)
        self.assertEqual(points[1].spo2, 97)

    def test_decode_usb_vid_pid(self):
        arch, source = decode_usb_vid_pid("28E9", "028A")
        self.assertIn("GigaDevice MCU HID Oximeter", arch)
        self.assertIn("SpO2.exe HID scan", source)

    def test_parsers_device_info(self):
        report_version = bytes([ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 2, 0, 7] + [0] * 59)
        info_version = Parsers.parse_device_info(report_version)
        self.assertEqual(info_version.firmware_version, "v2.0.7")

        report_zero = bytes([ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 0, 0, 0] + [0] * 59)
        info_zero = Parsers.parse_device_info(report_zero)
        self.assertIsNone(info_zero.firmware_version)

    def test_parsers_session_index(self):
        report = bytes([ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 1, 1, 1, 0, 120, 26, 9, 2, 8, 0, 0] + [0] * 51)
        sessions = Parsers.parse_session_index(report)
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].session_id, 1)
        self.assertEqual(sessions[0].user_id, 1)
        self.assertEqual(sessions[0].record_count, 120)

        zero_report = bytes([ResponseHeader.COMMAND_ACK, hwsim.COMMAND_ACK_STATUS, 0] + [0] * 61)
        zero_sessions = Parsers.parse_session_index(zero_report)
        self.assertEqual(len(zero_sessions), 0)

    def test_parsers_ec_session_index(self):
        # 0xEC report for Session #2: header count 204 = 204 samples, one per second (3m 24s; T-075)
        report_ec = bytes([ResponseHeader.SESSION_INDEX, 0x00, 0x01, 0x02, 26, 9, 4, 21, 46, 47, 76, 1, 0, 0, 117, 115, 101, 114, 0, 0, 0] + [0] * 43)
        sessions = Parsers.parse_session_index(report_ec)
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].session_id, 2)
        self.assertEqual(sessions[0].user_id, 1)
        self.assertEqual(sessions[0].stored_duration_seconds, 204)
        self.assertEqual(sessions[0].duration_text, "3m 24s")
        self.assertEqual(sessions[0].record_count, 204)
        self.assertEqual(sessions[0].raw_samples, 204)

    def test_parsers_ec_odd_sample_count_is_seconds_too(self):
        report_ec = bytes([ResponseHeader.SESSION_INDEX, 0x00, 0x01, 0x01, 26, 9, 4, 21, 46, 47, 115, 1, 0, 0] + [0] * 50)   # 243 samples
        (session,) = Parsers.parse_session_index(report_ec)
        self.assertEqual((session.raw_samples, session.record_count, session.stored_duration_seconds), (243, 243, 243))

    def test_commands_session_data(self):
        command = Commands.session_data(StorageSubcommand.READ_BLOCK, 0x01, 0x01)
        self.assertEqual(len(command), Framing.REPORT_LENGTH)
        self.assertEqual(command[0], Opcode.STORAGE_READ)
        self.assertEqual(command[1], StorageSubcommand.READ_BLOCK)
        self.assertEqual(command[2], 0x01)
        self.assertEqual(command[3], 0x01)
        self.assertEqual(command[4], 0x01)
        self.assertEqual(command[8], calculate_checksum_7bit(command[:8]))


    def test_commands_storage_helpers(self):
        command_init = Commands.storage_init()
        self.assertEqual(len(command_init), Framing.REPORT_LENGTH)
        self.assertEqual(command_init[0], Opcode.STORAGE_READ)
        self.assertEqual(command_init[1], StorageSubcommand.INIT)

        command_block = Commands.storage_block(1, 1)
        self.assertEqual(len(command_block), Framing.REPORT_LENGTH)
        self.assertEqual(command_block[0], Opcode.STORAGE_READ)
        self.assertEqual(command_block[1], StorageSubcommand.READ_BLOCK)
        self.assertEqual(command_block[2], 0x01)

        command_delete = Commands.delete_all()
        self.assertEqual(len(command_delete), Framing.REPORT_LENGTH)
        self.assertEqual(command_delete[0], Opcode.STORAGE_READ)
        self.assertEqual(command_delete[1], StorageSubcommand.DELETE)



    def test_parsers_eb_frames(self):
        report = bytes([ResponseHeader.LIVE_STREAM, 0x00, 0x04, 48, 64, 95] + [0] * 58)
        data_points = Parsers.parse_eb_frames(report)
        self.assertEqual(len(data_points), 1)
        self.assertEqual(data_points[0].spo2, 95)
        self.assertEqual(data_points[0].heart_rate, 48)
        self.assertEqual(data_points[0].ppg_wave, 4)
        self.assertEqual(data_points[0].status_flags, 64)

    def test_parsers_ed_frames(self):
        report = bytes([ResponseHeader.STORED_DATA, 0x00, 0x04, 48, 64, 95] + [0] * 58)
        data_points = Parsers.parse_ed_frames(report)
        self.assertEqual(len(data_points), 1)
        self.assertEqual(data_points[0].spo2, 95)
        self.assertEqual(data_points[0].heart_rate, 48)
        self.assertEqual(data_points[0].ppg_wave, 4)
        self.assertEqual(data_points[0].status_flags, 64)


    def test_commands_set_time(self):
        start_time = datetime(2026, 9, 3, 7, 41, 6)
        command = Commands.set_time(start_time)
        self.assertEqual(len(command), Framing.REPORT_LENGTH)
        self.assertEqual(command[0], Opcode.SET_RTC)
        self.assertEqual(command[1], 26)
        self.assertEqual(command[7], 0x54)

    def test_commands_read_time(self):
        command = Commands.read_time()
        self.assertEqual(len(command), Framing.REPORT_LENGTH)
        self.assertEqual(command[0], Opcode.READ_RTC)

    def test_parsers_serial(self):
        report_serial_number = bytes([ResponseHeader.MODEL_DESCRIPTOR, 0x35, 0x30, 0x46, 0x20, 0x20] + [0] * 58)
        serial_number, _ = Parsers.parse_serial(report_serial_number)
        self.assertEqual(serial_number, "50F")

    def test_parsers_geometry(self):
        report = bytes([ResponseHeader.GEOMETRY, hwsim.COMMAND_ACK_STATUS, 0x04, 0x84] + [0] * 60)
        geometry = Parsers.parse_geometry(report)
        self.assertEqual(geometry, "112 Bytes Sub-chunk Payload, 4 KB Address Block")


    def test_session_info_duration_text(self):
        first_session = SessionInfo(session_id=1, user_id=1, record_count=2564)
        self.assertEqual(first_session.duration_seconds, 2564)
        self.assertEqual(first_session.duration_text, "42m 44s")

        second_session = SessionInfo(session_id=2, user_id=1, record_count=13056)
        self.assertEqual(second_session.duration_text, "3h 37m 36s")

        third_session = SessionInfo(session_id=3, user_id=1, record_count=45)
        self.assertEqual(third_session.duration_text, "45s")

        empty_session = SessionInfo(session_id=0, user_id=1, record_count=0)
        self.assertEqual(empty_session.duration_text, "0s")

    def test_decode_ed_subframes_real_hardware_payload(self):
        first_subframe = bytes.fromhex("ed040100000300007672333322222333332333333333333322223222211e")
        terminator_subframe = bytes.fromhex("ed04010500707f7f000000007f7f7f7f7f7f7f7f7f7f7f7f7f7f7f7f7f54")
        samples = Parsers.decode_ed_subframes([first_subframe, terminator_subframe], is_spo2=True)
        # sf0 has 19 data bytes (each 2 samples = 38 samples) + sf_term has 4 data bytes (8 samples) = 46 samples
        self.assertEqual(len(samples), 46)
        # Verify plausible physiological SpO2 values
        self.assertTrue(all(94 <= sample <= 98 for sample in samples))


class TestSplitTerminatorAcrossSubframes(unittest.TestCase):
    """P132 Bug #4: 0xFF at byte 28 followed by 0xFF at byte 0 of next subframe must terminate."""

    def test_split_ff_ff_terminator_stops_decoding(self):
        # Frame 0: base 96 (0xF6 0xF0), 18 zero-delta bytes (36 samples of 96), then 0xFF at index 20
        payload_0 = bytes([0xF6, 0xF0]) + bytes([0x00] * 18) + bytes([Decompression.EOF_TERMINATOR_BYTE])
        # Frame 1: starts with 0xFF (completing 0xFF 0xFF terminator), followed by trailing data that must not decode
        payload_1 = bytes([Decompression.EOF_TERMINATOR_BYTE]) + bytes([0x00] * 20)
        subframe_0 = _pack_ed_subframe(1, 0, payload_0)
        subframe_1 = _pack_ed_subframe(1, 1, payload_1)

        state = {}
        samples = decode_ed_subframes([subframe_0, subframe_1], is_spo2=True, state=state)
        self.assertEqual(samples, [96] * 36)
        self.assertIsNone(state["pending_split"])


class Finding06And07ParserChecksum(unittest.TestCase):
    def test_a_bad_checksum_gives_no_samples(self):
        frame = _series_frames([95] * 42)[0]
        broken = (
            frame[:Decompression.ED_SUBFRAME_PAYLOAD_END]
            + bytes([(frame[Decompression.ED_SUBFRAME_PAYLOAD_END] + 1) & Framing.SEVEN_BIT_MASK])
        )
        self.assertEqual(parse_ed_data_frames(broken, REVIEW_START), [])

    def test_a_bad_checksum_is_not_read_as_a_live_frame(self):
        # Bytes 3 and 5 (sequence 60, mask 95) used to come back as hr=60, spo2=95.
        frame = bytes([ResponseHeader.STORED_DATA, Decompression.ED_STORED_SUBTYPE, 0x01, 60, 0, 95, 0, 0] + [0x11] * hwsim.ED_PAYLOAD_BYTES)
        broken = frame + bytes([(calculate_checksum_7bit(frame) + 1) & Framing.SEVEN_BIT_MASK])
        self.assertEqual(parse_ed_data_frames(broken, REVIEW_START), [])

    def test_a_zero_checksum_byte_is_not_a_pass(self):
        frame = _series_frames([95] * 42)[0]
        self.assertNotEqual(frame[Decompression.ED_SUBFRAME_PAYLOAD_END], 0)
        self.assertEqual(
            parse_ed_data_frames(frame[:Decompression.ED_SUBFRAME_PAYLOAD_END] + b"\x00", REVIEW_START),
            [],
        )


class Finding08ParserSeriesAndState(unittest.TestCase):
    def test_odd_block_ids_are_spo2(self):
        frame = _series_frames([95] * 42, series=3)[0]
        points = parse_ed_data_frames(frame, REVIEW_START)
        self.assertEqual({point.spo2 for point in points}, {95})

    def test_a_base_set_in_an_earlier_frame_carries_over(self):
        frames = _series_frames([95] * 100)
        state = {}
        first = parse_ed_data_frames(frames[0], REVIEW_START, state=state)
        second = parse_ed_data_frames(frames[1], REVIEW_START, state=state)
        self.assertEqual({point.spo2 for point in first + second}, {95})
        self.assertEqual(len(first + second), 38 + 42)


class Finding09ModelReplyLength(unittest.TestCase):
    def test_the_checksum_is_not_part_of_the_name(self):
        reply = bytes([ResponseHeader.MODEL_DESCRIPTOR]) + b"50F     " + bytes([0x41]) + bytes(5)
        self.assertEqual(parse_serial_response(reply)[0], "50F")


class Finding10SerialZeroBytes(unittest.TestCase):
    def test_inner_zero_bytes_are_kept(self):
        with_zero = bytes([ResponseHeader.COMMAND_ACK, 0, 1, 2, 3, 0x12, 0x00, 0x34, 0, 0, 0, 0, 0, 0, 0, 0])
        without = bytes([ResponseHeader.COMMAND_ACK, 0, 1, 2, 3, 0x12, 0x34, 0, 0, 0, 0, 0, 0, 0, 0, 0])
        self.assertNotEqual(parse_device_info(with_zero).serial_number, parse_device_info(without).serial_number)
        self.assertEqual(parse_device_info(with_zero).serial_number, "120034")


class Finding11SevenBitCommand(unittest.TestCase):
    def test_checksum_and_ids_are_7_bit(self):
        command = build_storage_block_command(1, 93)
        self.assertEqual(command[8], calculate_checksum_7bit(command[:8]))
        self.assertTrue(all(byte < Framing.MSB_BIT for byte in command[1:9]))


class Finding12ManualResync(unittest.TestCase):
    def test_a_valid_subframe_inside_a_broken_span_is_kept(self):
        good = hwsim.manual_data_subframe(manual.SPO2_DATA, 5, [95] * manual.SAMPLES_PER_SUBFRAME)
        stream = bytes([manual.SPO2_DATA, 1, 2, 3]) + good  # a stray D3 four bytes before it
        frames, rest = manual.split_frames(stream)
        self.assertEqual(frames, [good])
        self.assertEqual(rest, b"")


class TestDeviceIdProtocol(unittest.TestCase):
    def test_validate_device_id_accepts_allowed_chars_and_lengths(self):
        from fiedle400.protocol import validate_device_id

        for valid in ("a", "user", "A-1_2+3", "Dr 1", "1234567"):
            self.assertEqual(validate_device_id(valid), valid)

    def test_validate_device_id_rejects_empty_spaces_too_long_and_illegal_chars(self):
        from fiedle400.protocol import validate_device_id

        for invalid in ("", "   ", "12345678", "user!", "üser", "a/b", "a.b"):
            with self.assertRaises(ValueError) as caught:
                validate_device_id(invalid)
            self.assertIn("1–7 ASCII characters", str(caught.exception))

    def test_build_set_device_id_command_matches_verified_wire_bytes(self):
        from fiedle400.protocol import build_set_device_id_command

        report = build_set_device_id_command("user")
        self.assertEqual(len(report), Framing.REPORT_LENGTH)
        self.assertEqual(report[:10], bytes.fromhex("8f032020207573657231"))
        self.assertEqual(report[10:], bytes(Framing.REPORT_LENGTH - 10))
        self.assertEqual(Commands.set_device_id("user"), report)

        full_len = build_set_device_id_command("A-1_2+3")
        self.assertEqual(full_len[:9], bytes([Opcode.SET_DEVICE_INFO, SET_DEVICE_ID_SUBINDEX]) + b"A-1_2+3")
        self.assertEqual(full_len[9], calculate_checksum_7bit(full_len[:9]))

    def test_parse_device_id_response_and_ack(self):
        from fiedle400.protocol import (
            parse_device_id_response,
            parse_set_device_info_ack,
        )

        recorded = bytes.fromhex("fe032020207573657220")
        self.assertEqual(parse_device_id_response(recorded), "user")
        self.assertEqual(parse_serial_response(recorded + bytes(Framing.REPORT_LENGTH - len(recorded))), (None, "user"))

        seven_char = bytearray([ResponseHeader.USER_PROFILE, PROFILE_INFO_DEVICE_ID_SUBINDEX]) + bytearray(b"A-1_2+3")
        seven_char.append(calculate_checksum_7bit(seven_char))
        self.assertEqual(parse_device_id_response(bytes(seven_char)), "A-1_2+3")

        bad_checksum = bytearray(recorded)
        bad_checksum[9] ^= 0x01
        self.assertIsNone(parse_device_id_response(bytes(bad_checksum)))

        self.assertEqual(parse_set_device_info_ack(bytes.fromhex("ff007f")), 0)
        ack_err_body = [ResponseHeader.SET_DEVICE_INFO_ACK, 0x01]
        self.assertEqual(
            parse_set_device_info_ack(bytes(ack_err_body + [calculate_checksum_7bit(ack_err_body)])),
            1,
        )
        self.assertIsNone(parse_set_device_info_ack(bytes.fromhex("ff0000")))
        self.assertIsNone(parse_set_device_info_ack(bytes.fromhex("f070")))


if __name__ == "__main__":
    unittest.main()
