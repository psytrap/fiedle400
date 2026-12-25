"""Serial Packet Detector for Pulsox PO-400 / CMS-60D stream reports."""

from datetime import datetime, timedelta

from ..protocol import (
    HEART_RATE_MAX,
    HEART_RATE_MIN_LIVE,
    SPO2_MAX,
    SPO2_MIN_LIVE,
    DecodedPacket,
    Decompression,
    DeviceInfo,
    Framing,
    Parsers,
    ResponseHeader,
    calculate_checksum_7bit,
    decode_ed_subframes,
    decode_status_flags,
    unmask_subframe_msb,
)
from ..protocol.decompression import STATUS_FLAG_PROBE_OUT
from .buffer import SerialByteStreamBuffer

COMMAND_ACK_SECOND_BYTE = 0x70
COMMAND_ACK_LENGTH = 2
SET_DEVICE_INFO_ACK_LENGTH = 3
PROFILE_INFO_DEVICE_ID_LENGTH = 10
PROFILE_INFO_DEVICE_ID_SUBINDEX = 0x03
RTC_RESPONSE_LENGTH = 8
SESSION_INDEX_LENGTH = 16
LIVE_STREAM_LENGTH = 6
DEVICE_INFO_LENGTH = 16

FLASH_SENTINEL_FILL = 0x7F
SERIES_NON_TRIVIAL_MIN_BYTES = 4

# Legacy single-sample offsets: SpO2 = byte[5] - 18, HR = byte[9] - 56.
LEGACY_SPO2_OFFSET = 18
LEGACY_SPO2_RAW_MIN = SPO2_MIN_LIVE + LEGACY_SPO2_OFFSET
LEGACY_SPO2_RAW_MAX = SPO2_MAX + LEGACY_SPO2_OFFSET
LEGACY_HEART_RATE_OFFSET = 56
LEGACY_HEART_RATE_RAW_MIN = HEART_RATE_MIN_LIVE + LEGACY_HEART_RATE_OFFSET
LEGACY_HEART_RATE_RAW_MAX = HEART_RATE_MAX + LEGACY_HEART_RATE_OFFSET

_DEVICE_INFO_HEADERS = (
    ResponseHeader.FIRMWARE_VERSION,
    ResponseHeader.USER_PROFILE,
    ResponseHeader.MODEL_DESCRIPTOR,
    ResponseHeader.COMMAND_ACK,
)
_SINGLE_BYTE_SYNC_HEADERS = (
    ResponseHeader.RTC_RESPONSE,
    ResponseHeader.SESSION_INDEX,
    ResponseHeader.FIRMWARE_VERSION,
    ResponseHeader.USER_PROFILE,
    ResponseHeader.MODEL_DESCRIPTOR,
    ResponseHeader.COMMAND_ACK,
    ResponseHeader.SERIAL_PROFILE,
    ResponseHeader.GEOMETRY,
)


class SerialPacketDetector:
    """Signature-based packet detector and stream decoder."""
    base_value: int | None = None
    pending_split: int | None = None
    last_block_type: bool | None = None
    # T-113 #4/#5: kept across calls (device.py calls once per report) until the next reset,
    # which device.py does before every page request.
    last_block_id: int | None = None
    last_sequence: int | None = None
    sample_index: int = 0  # samples of the current series so far: one per second (T-075)

    @classmethod
    def reset_decoder_state(cls) -> None:
        cls.base_value = None
        cls.pending_split = None
        cls.last_block_type = None
        cls.last_block_id = None
        cls.last_sequence = None
        cls.sample_index = 0

    @staticmethod
    def _decode_command_ack(chunk: bytes, base_timestamp: datetime) -> DecodedPacket:
        """Decodes a 2-byte COMMAND_ACK frame (0xF0 0x70)."""
        return DecodedPacket(
            packet_type="COMMAND_ACK",
            timestamp=base_timestamp,
            status_text="ack_success",
            raw_payload=bytes(chunk),
        )

    @staticmethod
    def _decode_set_device_info_ack(chunk: bytes, base_timestamp: datetime) -> DecodedPacket:
        """Decodes a 3-byte 0xFF Set Device Info ACK frame ([0xFF, status, chk])."""
        status = Parsers.parse_set_device_info_ack(chunk)
        if status is None:
            return DecodedPacket(
                packet_type="CORRUPT_FRAME",
                timestamp=base_timestamp,
                status_text="bad-checksum",
                raw_payload=bytes(chunk),
            )
        return DecodedPacket(
            packet_type="SET_DEVICE_INFO_ACK",
            timestamp=base_timestamp,
            status_flags=status,
            status_text="ack_success" if status == 0 else f"ack_error_{status}",
            raw_payload=bytes(chunk),
        )

    @staticmethod
    def _decode_device_id_profile(chunk: bytes, base_timestamp: datetime) -> DecodedPacket | None:
        """Decodes a 10-byte 0xFE 0x03 PROFILE_INFO Device ID response."""
        device_id = Parsers.parse_device_id(chunk)
        if not device_id:
            return None
        return DecodedPacket(
            packet_type="SERIAL_PROFILE",
            timestamp=base_timestamp,
            device_info=DeviceInfo(device_id=device_id, user_profile=device_id),
            raw_payload=bytes(chunk),
        )

    @staticmethod
    def _decode_rtc_response(chunk: bytes, base_timestamp: datetime) -> DecodedPacket:
        """Decodes an 8-byte clock reply (0xF2; last byte is checksum).

        Every recording shows the same bytes (PROTOCOL.md §3.3), so no time is decoded.
        """
        return DecodedPacket(
            packet_type="RTC_RESPONSE",
            timestamp=base_timestamp,
            status_text="ok",
            raw_payload=bytes(chunk),
        )

    @staticmethod
    def _decode_session_index(chunk: bytes, base_timestamp: datetime) -> list[DecodedPacket]:
        """Decodes a 16-byte Session Index Report (0xEC)."""
        sessions = Parsers.parse_session_index(chunk)
        return [
            DecodedPacket(
                packet_type="SESSION_INDEX",
                timestamp=session.timestamp or base_timestamp,
                session_info=session,
                status_text="ok",
                raw_payload=bytes(chunk),
            )
            for session in sessions
        ]

    @staticmethod
    def _decode_live_stream(chunk: bytes, base_timestamp: datetime) -> DecodedPacket:
        """Decodes a 6-byte live streaming sub-chunk (0xEB)."""
        ppg_wave = chunk[2]
        heart_rate = chunk[3]
        flags = chunk[4]
        spo2 = chunk[5]

        spo2_valid = SPO2_MIN_LIVE <= spo2 <= SPO2_MAX
        heart_rate_valid = HEART_RATE_MIN_LIVE <= heart_rate <= HEART_RATE_MAX
        status_text = decode_status_flags(flags)

        return DecodedPacket(
            packet_type="LIVE_STREAM",
            timestamp=base_timestamp,  # live frames come many per second; no time is decoded
            spo2=spo2 if spo2_valid else None,
            heart_rate=heart_rate if heart_rate_valid else None,
            ppg_wave=ppg_wave,
            status_flags=flags,
            status_text=status_text,
            raw_payload=bytes(chunk),
        )

    @staticmethod
    def _decode_device_info(chunk: bytes, base_timestamp: datetime) -> DecodedPacket | None:
        """Decodes a 16-byte Device Info Response (0x81 / 0xFE / 0xF1 / 0xF0 non-ACK)."""
        device_info = Parsers.parse_device_info(chunk)
        if not (device_info.firmware_version or device_info.serial_number):
            return None  # T-113 #1: consumed even when it holds nothing
        return DecodedPacket(
            packet_type="DEVICE_INFO",
            timestamp=base_timestamp,
            device_info=device_info,
            raw_payload=bytes(chunk),
        )

    @staticmethod
    def _decode_serial_profile(chunk: bytes, base_timestamp: datetime) -> DecodedPacket | None:
        """Decodes a 16-byte Serial Number / User Profile Response (0x8E)."""
        serial_number, user_profile = Parsers.parse_serial(chunk)
        if not (serial_number or user_profile):
            return None
        return DecodedPacket(
            packet_type="SERIAL_PROFILE",
            timestamp=base_timestamp,
            device_info=DeviceInfo(
                serial_number=serial_number,
                device_id=user_profile,
                user_profile=user_profile,
            ),
            raw_payload=bytes(chunk),
        )

    @staticmethod
    def _decode_geometry_info(chunk: bytes, base_timestamp: datetime) -> DecodedPacket | None:
        """Decodes a 16-byte Storage Architecture Geometry Response (0x9E)."""
        geometry = Parsers.parse_geometry(chunk)
        if not geometry:
            return None
        return DecodedPacket(
            packet_type="GEOMETRY_INFO",
            timestamp=base_timestamp,
            device_info=DeviceInfo(flash_geometry=geometry),
            raw_payload=bytes(chunk),
        )

    @staticmethod
    def _is_flash_sentinel(chunk: bytes, block_id: int, sequence: int) -> bool:
        """Returns True for an uninitialized flash sentinel (block_id=0, sequence=0, 0x7F fill)."""
        return (
            block_id == 0x00
            and sequence == 0x00
            and chunk[5] == FLASH_SENTINEL_FILL
            and chunk[9] == FLASH_SENTINEL_FILL
        )

    @staticmethod
    def _is_series_payload(unmasked: bytearray, has_active_series: bool) -> bool:
        """Returns True when an unmasked 0xED 0x04 payload carries delta-nibble time-series data."""
        # A time-series frame carries delta-nibble data, or ends with the 0xFF 0xFF
        # terminator that pads the short final frame of a reply. Byte 7 is the third MSB
        # mask (PROTOCOL.md 3.5), not a status field, so it must not decide this.
        # T-113 #2 (fixed with T-112's long-recording test): a frame that continues a
        # series whose base is already set is series data even when every delta is 0
        # (steady readings); the content check below used to send it down the
        # single-sample path, losing up to 42 samples.
        return (
            has_active_series
            or (
                len(unmasked) > 0
                and (unmasked[0] & Decompression.DYNAMIC_BASE_ESCAPE == Decompression.DYNAMIC_BASE_ESCAPE)
            )
            or (
                sum(
                    1
                    for byte in unmasked
                    if (byte & Framing.SEVEN_BIT_MASK) not in (0x00, Framing.SEVEN_BIT_MASK)
                )
                >= SERIES_NON_TRIVIAL_MIN_BYTES
            )
            or any(
                unmasked[i] == Decompression.EOF_TERMINATOR_BYTE
                and unmasked[i + 1] == Decompression.EOF_TERMINATOR_BYTE
                for i in range(len(unmasked) - 1)
            )
        )

    @classmethod
    def _decode_series_subframe(
        cls,
        chunk: bytes,
        base_timestamp: datetime,
        block_id: int,
        sequence: int,
        is_spo2_block: bool,
        sequence_gap: bool,
        expected_sequence: int | None,
    ) -> list[DecodedPacket]:
        """Decodes a delta-nibble time-series subframe, updating carried series state."""
        # The shared delta-nibble decoder (T-113 #13), with this detector's carried
        # base value. Out-of-range readings come back as None: the stream's
        # finger-out marker (SpO2 0x7F = 127, pulse 0xFF = 255).
        state = {"base_value": cls.base_value, "pending_split": cls.pending_split}
        values = decode_ed_subframes([chunk], is_spo2=is_spo2_block, state=state)
        cls.base_value, cls.pending_split = state["base_value"], state["pending_split"]

        packets: list[DecodedPacket] = []
        for value in values:
            packets.append(DecodedPacket(
                packet_type="STORED_BLOCK",
                timestamp=base_timestamp + timedelta(seconds=cls.sample_index),
                spo2=value if is_spo2_block else None,
                heart_rate=value if not is_spo2_block else None,
                ppg_wave=0,
                status_flags=0,
                status_text="ok" if value is not None else "probe-out",
                raw_payload=bytes(chunk),
                block_id=block_id,
                sequence=sequence,
                sequence_gap=sequence_gap,
                expected_sequence=expected_sequence,
                invalid_sample=value is None,
            ))
            cls.sample_index += 1
        return packets

    @classmethod
    def _decode_legacy_subframe(
        cls,
        chunk: bytes,
        base_timestamp: datetime,
        block_id: int,
        sequence: int,
        flags: int,
        sequence_gap: bool,
        expected_sequence: int | None,
    ) -> DecodedPacket:
        """Fallback decoder for single-sample header / legacy stored subframes."""
        status_text = decode_status_flags(flags)
        # Bit 4 (0x10) or low nibble 0x0F marks probe-out in legacy single-sample headers.
        is_probe_out = bool(flags & STATUS_FLAG_PROBE_OUT) or (
            flags & Decompression.NIBBLE_MASK == Decompression.NIBBLE_MASK
        )

        if sequence == 0:
            # Legacy single-sample offsets: SpO2 = byte[5] - 18 (valid 30..100 -> raw 48..118),
            # HR = byte[9] - 56 (valid 25..250 -> raw 81..306).
            spo2_value = (
                (chunk[5] - LEGACY_SPO2_OFFSET)
                if (LEGACY_SPO2_RAW_MIN <= chunk[5] <= LEGACY_SPO2_RAW_MAX and not is_probe_out)
                else None
            )
            heart_rate_value = (
                (chunk[9] - LEGACY_HEART_RATE_OFFSET)
                if (LEGACY_HEART_RATE_RAW_MIN <= chunk[9] <= LEGACY_HEART_RATE_RAW_MAX)
                else None
            )
            ppg_wave = 0
        else:
            spo2_value = None
            heart_rate_value = None
            # 12-bit PPG waveform sample packed across byte[8] (high 8 bits) and byte[9] high nibble.
            ppg_wave = (chunk[8] << Decompression.NIBBLE_SHIFT) | (chunk[9] >> Decompression.NIBBLE_SHIFT)

        spo2_valid = spo2_value is not None and SPO2_MIN_LIVE <= spo2_value <= SPO2_MAX
        heart_rate_valid = heart_rate_value is not None and HEART_RATE_MIN_LIVE <= heart_rate_value <= HEART_RATE_MAX

        packet = DecodedPacket(
            packet_type="STORED_BLOCK",
            timestamp=base_timestamp + timedelta(seconds=cls.sample_index),
            spo2=spo2_value if spo2_valid else None,
            heart_rate=heart_rate_value if heart_rate_valid else None,
            ppg_wave=ppg_wave,
            status_flags=flags,
            status_text=status_text,
            raw_payload=bytes(chunk),
            block_id=block_id,
            sequence=sequence,
            sequence_gap=sequence_gap,
            expected_sequence=expected_sequence,
        )
        cls.sample_index += 1
        return packet

    @classmethod
    def _decode_stored_subframe(cls, chunk: bytes, base_timestamp: datetime) -> list[DecodedPacket]:
        """Decodes one 30-byte 0xED 0x04 stored download subframe."""
        block_id = chunk[2]
        sequence = chunk[3] | (chunk[4] << Framing.SEVEN_BIT_SHIFT)  # 14 bits (PROTOCOL.md 3.5, T-113 #3)
        flags = chunk[7]  # legacy single-sample frames only; for series frames byte 7 is mask m2

        if cls._is_flash_sentinel(chunk, block_id, sequence):
            return [DecodedPacket(
                packet_type="FLASH_SENTINEL",
                timestamp=base_timestamp,
                status_flags=FLASH_SENTINEL_FILL,
                status_text="flash-sentinel",
                raw_payload=bytes(chunk),
                block_id=block_id,
                sequence=sequence,
            )]

        # Sequence gap validation (read-only until checksum passes)
        sequence_gap = False
        expected_sequence = None
        if cls.last_block_id == block_id and cls.last_sequence is not None:
            expected_next_sequence = cls.last_sequence + 1
            if sequence != expected_next_sequence:
                sequence_gap = True
                expected_sequence = expected_next_sequence

        # 7-bit MSB unmasking of bytes 8..28 using mask bytes 5..7
        unmasked = unmask_subframe_msb(chunk)

        is_spo2_block = block_id % 2 == 1
        same_block = cls.last_block_id == block_id and cls.last_block_type == is_spo2_block
        has_active_series = same_block and (cls.base_value is not None or cls.pending_split is not None)
        has_series_payload = cls._is_series_payload(unmasked, has_active_series)

        if (
            has_series_payload
            and calculate_checksum_7bit(chunk[:Decompression.ED_SUBFRAME_PAYLOAD_END])
            != chunk[Decompression.ED_SUBFRAME_PAYLOAD_END]
        ):
            # Every real stored frame ends with the 7-bit sum of its first 29 bytes
            # (PROTOCOL.md 3.5): a mismatch means bytes were corrupted, so none are trusted
            # and carried decoder state is left untouched.
            return [DecodedPacket(
                packet_type="CORRUPT_FRAME",
                timestamp=base_timestamp,
                status_text="bad-checksum",
                raw_payload=bytes(chunk),
                block_id=block_id,
                sequence=sequence,
                sequence_gap=sequence_gap,
                expected_sequence=expected_sequence,
            )]

        cls.last_block_id = block_id
        cls.last_sequence = sequence
        if not same_block:
            cls.base_value = None
            cls.pending_split = None
            cls.last_block_type = is_spo2_block
            cls.sample_index = 0

        if has_series_payload:
            return cls._decode_series_subframe(
                chunk, base_timestamp, block_id, sequence,
                is_spo2_block, sequence_gap, expected_sequence,
            )

        return [cls._decode_legacy_subframe(
            chunk, base_timestamp, block_id, sequence,
            flags, sequence_gap, expected_sequence,
        )]

    @staticmethod
    def _resync_buffer(stream_buffer: SerialByteStreamBuffer) -> None:
        """Scans forward past unrecognized bytes to the next candidate frame header."""
        buffer = stream_buffer._buffer
        next_sync_index = -1
        for index in range(1, len(buffer)):
            byte = buffer[index]
            if byte == ResponseHeader.STORED_DATA and (
                index + 1 >= len(buffer) or buffer[index + 1] == Decompression.ED_STORED_SUBTYPE
            ):
                next_sync_index = index
                break
            if byte == ResponseHeader.LIVE_STREAM:
                next_sync_index = index
                break
            if (
                byte == ResponseHeader.SET_DEVICE_INFO_ACK
                and index + SET_DEVICE_INFO_ACK_LENGTH <= len(buffer)
                and calculate_checksum_7bit(buffer[index:index + 2]) == buffer[index + 2]
            ):
                next_sync_index = index
                break
            if byte in _SINGLE_BYTE_SYNC_HEADERS:
                next_sync_index = index
                break

        stream_buffer.consume(next_sync_index if next_sync_index > 0 else 1)

    @classmethod
    def detect_and_decode_stream(
        cls,
        stream_buffer: SerialByteStreamBuffer,
        base_timestamp: datetime | None = None,
    ) -> list[DecodedPacket]:
        """Scans continuous stream buffer across HID report boundaries and returns complete DecodedPackets."""
        events: list[DecodedPacket] = []
        if base_timestamp is None:
            base_timestamp = datetime.now()

        buffer = stream_buffer._buffer

        while len(buffer) > 0:
            header = buffer[0]

            # 1. COMMAND_ACK (0xF0 0x70, 2 B)
            if (
                len(buffer) >= COMMAND_ACK_LENGTH
                and header == ResponseHeader.COMMAND_ACK
                and buffer[1] == COMMAND_ACK_SECOND_BYTE
            ):
                events.append(cls._decode_command_ack(stream_buffer.consume(COMMAND_ACK_LENGTH), base_timestamp))
                continue

            # 1b. SET_DEVICE_INFO_ACK (0xFF [status] [chk], 3 B)
            # Only consume when the 7-bit checksum matches so stray 0xFF noise/padding
            # bytes cannot swallow the start of a following 0xED stored subframe.
            if header == ResponseHeader.SET_DEVICE_INFO_ACK:
                if len(buffer) < SET_DEVICE_INFO_ACK_LENGTH:
                    break
                if Parsers.parse_set_device_info_ack(bytes(buffer[:SET_DEVICE_INFO_ACK_LENGTH])) is not None:
                    events.append(
                        cls._decode_set_device_info_ack(
                            stream_buffer.consume(SET_DEVICE_INFO_ACK_LENGTH),
                            base_timestamp,
                        )
                    )
                    continue

            # 1c. PROFILE_INFO Device ID (0xFE 0x03 [7B] [chk], 10 B)
            # Only consume when the 7-bit checksum and payload validate so corrupt/noise
            # 0xFE 0x03 bytes resync cleanly without swallowing the following frame.
            if header == ResponseHeader.USER_PROFILE:
                if len(buffer) < 2:
                    break
                if buffer[1] == PROFILE_INFO_DEVICE_ID_SUBINDEX:
                    if len(buffer) < PROFILE_INFO_DEVICE_ID_LENGTH:
                        break
                    candidate = bytes(buffer[:PROFILE_INFO_DEVICE_ID_LENGTH])
                    if Parsers.parse_device_id(candidate) is not None:
                        packet = cls._decode_device_id_profile(
                            stream_buffer.consume(PROFILE_INFO_DEVICE_ID_LENGTH),
                            base_timestamp,
                        )
                        if packet is not None:
                            events.append(packet)
                        continue
                    cls._resync_buffer(stream_buffer)
                    continue

            # 2. Clock reply (0xF2, 8 B)
            if header == ResponseHeader.RTC_RESPONSE:
                if len(buffer) < RTC_RESPONSE_LENGTH:
                    break
                events.append(cls._decode_rtc_response(stream_buffer.consume(RTC_RESPONSE_LENGTH), base_timestamp))
                continue

            # 3. Session Index Report (0xEC, 16 B)
            if header == ResponseHeader.SESSION_INDEX:
                if len(buffer) < SESSION_INDEX_LENGTH:
                    break
                events.extend(cls._decode_session_index(stream_buffer.consume(SESSION_INDEX_LENGTH), base_timestamp))
                continue

            # 4. Stored Download Sub-chunk (0xED 0x04, 30 B)
            if header == ResponseHeader.STORED_DATA:
                if len(buffer) < 2:
                    break
                if buffer[1] == Decompression.ED_STORED_SUBTYPE:
                    if len(buffer) < Decompression.ED_SUBFRAME_LENGTH:
                        break
                    events.extend(
                        cls._decode_stored_subframe(
                            stream_buffer.consume(Decompression.ED_SUBFRAME_LENGTH), base_timestamp
                        )
                    )
                    continue

            # 5. Live Streaming Sub-chunk (0xEB, 6 B)
            if header == ResponseHeader.LIVE_STREAM:
                if len(buffer) < LIVE_STREAM_LENGTH:
                    break
                events.append(cls._decode_live_stream(stream_buffer.consume(LIVE_STREAM_LENGTH), base_timestamp))
                continue

            # 6. Device Info Response (0x81 / 0xFE / 0xF1 / 0xF0 non-ACK, 16 B)
            if header in _DEVICE_INFO_HEADERS:
                if len(buffer) < DEVICE_INFO_LENGTH:
                    break
                packet = cls._decode_device_info(stream_buffer.consume(DEVICE_INFO_LENGTH), base_timestamp)
                if packet is not None:
                    events.append(packet)
                continue

            # 7. Serial Number / User Profile Response (0x8E, 16 B)
            if header == ResponseHeader.SERIAL_PROFILE:
                if len(buffer) < DEVICE_INFO_LENGTH:
                    break
                packet = cls._decode_serial_profile(stream_buffer.consume(DEVICE_INFO_LENGTH), base_timestamp)
                if packet is not None:
                    events.append(packet)
                continue

            # 8. Storage Architecture Geometry Response (0x9E, 16 B)
            if header == ResponseHeader.GEOMETRY:
                if len(buffer) < DEVICE_INFO_LENGTH:
                    break
                packet = cls._decode_geometry_info(stream_buffer.consume(DEVICE_INFO_LENGTH), base_timestamp)
                if packet is not None:
                    events.append(packet)
                continue

            cls._resync_buffer(stream_buffer)

        return events

    @staticmethod
    def detect_and_decode(report_bytes: bytes, base_timestamp: datetime | None = None) -> list[DecodedPacket]:
        """Decodes `report_bytes` on their own: a new buffer and a fresh decoder state."""
        SerialPacketDetector.reset_decoder_state()
        buffer = SerialByteStreamBuffer()
        buffer.write(report_bytes)
        return SerialPacketDetector.detect_and_decode_stream(buffer, base_timestamp)
