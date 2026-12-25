"""Inbound HID report decoders and Parsers factory class."""

from datetime import datetime

from .checksums import calculate_checksum_7bit, unpack_7bit_le_28bit
from .decompression import decode_ed_subframes
from .models import (
    HEART_RATE_MAX,
    HEART_RATE_MIN_LIVE,
    SPO2_MAX,
    SPO2_MIN_LIVE,
    DataPoint,
    Decompression,
    DeviceInfo,
    Framing,
    ResponseHeader,
    SessionInfo,
)

SERIAL_REPORT_MIN_LENGTH = 12
USER_PROFILE_EXTENDED_LENGTH = 15
PROFILE_INFO_DEVICE_ID_LENGTH = 10
PROFILE_INFO_DEVICE_ID_SUBINDEX = 0x03
SET_DEVICE_INFO_ACK_LENGTH = 3
GEOMETRY_REPORT_MIN_LENGTH = 4
DEVICE_INFO_MIN_LENGTH = 5
SESSION_INDEX_MIN_LENGTH = 4
EC_TIMESTAMP_MIN_LENGTH = 10
MULTI_SESSION_LONG_STRIDE = 8
MULTI_SESSION_SHORT_STRIDE = 6
MAX_USER_ID = 16
LIVE_SUBCHUNK_LENGTH = 6
YEAR_BASE = 2000
FALLBACK_YEAR = 2026

_GEOMETRY_HEADERS = (ResponseHeader.GEOMETRY, ResponseHeader.GEOMETRY_ALT)
_DEVICE_INFO_HEADERS = (
    ResponseHeader.COMMAND_ACK,
    ResponseHeader.FIRMWARE_VERSION,
    ResponseHeader.USER_PROFILE,
    ResponseHeader.MODEL_DESCRIPTOR,
)
_INDEX_TABLE_HEADERS = (ResponseHeader.COMMAND_ACK, Framing.HEADER_BYTE_0)
_DATA_FRAME_HEADERS = (ResponseHeader.STORED_DATA, ResponseHeader.LIVE_STREAM)


def parse_device_id_response(report_bytes: bytes) -> str | None:
    """Parses a 10-byte 0xFE 0x03 PROFILE_INFO reply into a stripped Device ID string.

    Wire layout: [0xFE, 0x03, b0..b6 (left-padded 0x20), chk] where chk = sum[:9] & 0x7F.
    """
    if (
        len(report_bytes) < PROFILE_INFO_DEVICE_ID_LENGTH
        or report_bytes[0] != ResponseHeader.USER_PROFILE
        or report_bytes[1] != PROFILE_INFO_DEVICE_ID_SUBINDEX
    ):
        return None
    if calculate_checksum_7bit(report_bytes[:9]) != report_bytes[9]:
        return None
    raw_text = report_bytes[2:9].decode("ascii", errors="ignore").strip()
    clean = "".join(char for char in raw_text if char.isalnum() or char in "-_+ ").strip()
    return clean or None


def parse_set_device_info_ack(report_bytes: bytes) -> int | None:
    """Parses a 3-byte 0xFF ACK frame ([0xFF, status, chk]) and returns status (0 = OK), or None."""
    if (
        len(report_bytes) < SET_DEVICE_INFO_ACK_LENGTH
        or report_bytes[0] != ResponseHeader.SET_DEVICE_INFO_ACK
    ):
        return None
    if calculate_checksum_7bit(report_bytes[:2]) != report_bytes[2]:
        return None
    return report_bytes[1]


def parse_serial_response(report_bytes: bytes) -> tuple[str | None, str | None]:
    """Parses 0xFE / 0xF1 device info input report to extract (serial_number, device_id)."""
    serial_number, device_id = None, None
    if len(report_bytes) >= PROFILE_INFO_DEVICE_ID_LENGTH and report_bytes[0] == ResponseHeader.USER_PROFILE:
        if report_bytes[1] == PROFILE_INFO_DEVICE_ID_SUBINDEX:
            return None, parse_device_id_response(report_bytes)
    if len(report_bytes) >= SERIAL_REPORT_MIN_LENGTH:
        if report_bytes[0] == ResponseHeader.MODEL_DESCRIPTOR:
            # Bytes 1..8 are the model string, byte 9 the checksum (T-113 #9; device.py reads [1:9] too).
            raw_text = report_bytes[1:9].decode("ascii", errors="ignore").strip()
            clean = "".join(char for char in raw_text if char.isalnum() or char in "-_")
            if clean:
                serial_number = clean
        elif report_bytes[0] == ResponseHeader.USER_PROFILE:
            raw_text = (
                report_bytes[5:USER_PROFILE_EXTENDED_LENGTH].decode("ascii", errors="ignore").strip()
                if len(report_bytes) >= USER_PROFILE_EXTENDED_LENGTH
                else report_bytes[1:SERIAL_REPORT_MIN_LENGTH].decode("ascii", errors="ignore").strip()
            )
            clean = "".join(char for char in raw_text if char.isalnum() or char in "-_+ ")
            if clean:
                device_id = clean.strip()
    return serial_number, device_id


def parse_storage_architecture_response(report_bytes: bytes) -> str | None:
    """Parses 0x9E / 0x9F Flash storage architecture report into payload and block size string."""
    if len(report_bytes) >= GEOMETRY_REPORT_MIN_LENGTH and report_bytes[0] in _GEOMETRY_HEADERS:   # not 0xF0: a bare ACK (f0 70) is no geometry
        chunk_size = report_bytes[1]
        block_factor = report_bytes[2]
        if chunk_size > 0:
            if block_factor > 0:
                return f"{chunk_size} Bytes Sub-chunk Payload, {block_factor} KB Address Block"
            return f"{chunk_size} Bytes Sub-chunk Payload"
    return None


def parse_device_info(report_bytes: bytes) -> DeviceInfo:
    """Parses device info reports (0xAD, 0x81, 0x8E, 0xF1) into structured DeviceInfo object."""
    info = DeviceInfo()
    if len(report_bytes) >= DEVICE_INFO_MIN_LENGTH and report_bytes[0] in _DEVICE_INFO_HEADERS:
        if report_bytes[0] == ResponseHeader.FIRMWARE_VERSION and len(report_bytes) >= 4:
            version_major = report_bytes[1]
            version_minor = report_bytes[2]
            version_patch = report_bytes[3]
            if version_major > 0 or version_minor > 0 or version_patch > 0:
                info.firmware_version = f"v{version_major}.{version_minor}.{version_patch}"
        elif report_bytes[0] == ResponseHeader.COMMAND_ACK:
            version_major = report_bytes[2]
            version_minor = report_bytes[3]
            version_patch = report_bytes[4]
            if version_major > 0 or version_minor > 0 or version_patch > 0:
                info.firmware_version = f"v{version_major}.{version_minor}.{version_patch}"
            else:
                info.firmware_version = None

        if len(report_bytes) >= SERIAL_REPORT_MIN_LENGTH:
            # T-113 #10: inner 0x00 bytes are part of the number; only the trailing padding goes.
            serial_bytes = bytes(report_bytes[5:SERIAL_REPORT_MIN_LENGTH]).rstrip(b"\x00")
            serial_text = "".join(f"{byte:02X}" for byte in serial_bytes)
            if serial_text:
                info.serial_number = serial_text
    return info


def _safe_session_datetime(
    year_offset: int,
    month_byte: int,
    day_byte: int,
    hour_byte: int,
    minute_byte: int = 0,
    second_byte: int = 0,
) -> datetime | None:
    """Clamps raw protocol date/time bytes into a valid datetime, or None on invalid calendar date."""
    year = YEAR_BASE + year_offset if year_offset < 100 else FALLBACK_YEAR
    month = max(1, min(12, month_byte))
    day = max(1, min(31, day_byte))
    hour = min(23, hour_byte)
    minute = min(59, minute_byte)
    second = min(59, second_byte)
    try:
        return datetime(year, month, day, hour, minute, second)
    except Exception:
        return None


def _parse_ec_session_report(report_bytes: bytes) -> list[SessionInfo]:
    """Parses one 0xEC segment metadata report into a single-item SessionInfo list (or empty)."""
    user_id = report_bytes[2] if len(report_bytes) > 2 else 1
    session_id = report_bytes[3] if len(report_bytes) > 3 else 1

    # Bytes 10..13: 28-Bit Packed Little-Endian Integer (7-Bit Chunks): the number of stored
    # samples, one per second (PROTOCOL.md 3.2, T-075).
    b0 = report_bytes[10] if len(report_bytes) > 10 else 0
    b1 = report_bytes[11] if len(report_bytes) > 11 else 0
    b2 = report_bytes[12] if len(report_bytes) > 12 else 0
    b3 = report_bytes[13] if len(report_bytes) > 13 else 0
    raw_samples = unpack_7bit_le_28bit(b0, b1, b2, b3)

    if session_id == 0 and raw_samples == 0:
        return []

    date_time = None
    if len(report_bytes) >= EC_TIMESTAMP_MIN_LENGTH and report_bytes[4] > 0:
        date_time = _safe_session_datetime(
            report_bytes[4], report_bytes[5], report_bytes[6],
            report_bytes[7], report_bytes[8], report_bytes[9],
        )

    return [SessionInfo(
        session_id=session_id if session_id > 0 else 1,
        user_id=user_id if user_id > 0 else 1,
        record_count=raw_samples,
        stored_duration_seconds=raw_samples,
        timestamp=date_time,
        raw_samples=raw_samples,
    )]


def _parse_multi_session_table(report_bytes: bytes) -> list[SessionInfo]:
    """Parses a 0xF0 / 0x7D multi-session index table report."""
    sessions: list[SessionInfo] = []
    total_sessions = report_bytes[2]
    if total_sessions == 0:
        return sessions

    offset = 3
    session_index = 1
    stride = (
        MULTI_SESSION_LONG_STRIDE
        if (len(report_bytes) - 3) >= (total_sessions * MULTI_SESSION_LONG_STRIDE)
        else MULTI_SESSION_SHORT_STRIDE
    )
    while offset + 4 <= len(report_bytes) and session_index <= max(1, total_sessions):
        user_id = report_bytes[offset]
        session_id = report_bytes[offset + 1] if report_bytes[offset + 1] > 0 else session_index
        record_count = (report_bytes[offset + 2] << 8) | report_bytes[offset + 3]

        date_time = None
        if offset + MULTI_SESSION_LONG_STRIDE <= len(report_bytes) and stride >= MULTI_SESSION_LONG_STRIDE:
            date_time = _safe_session_datetime(
                report_bytes[offset + 4],
                report_bytes[offset + 5],
                report_bytes[offset + 6],
                report_bytes[offset + 7],
            )

        if (user_id != 0 or session_id != 0 or record_count != 0) and record_count > 0:
            sessions.append(SessionInfo(
                session_id=session_id,
                user_id=user_id if user_id > 0 else 1,
                record_count=record_count,
                timestamp=date_time,
            ))
        offset += stride
        session_index += 1

    return sessions


def parse_session_index_table(report_bytes: bytes) -> list[SessionInfo]:
    """Parses a 0x9C / 0xA5 storage index report or 0xEC segment metadata report into SessionInfo objects."""
    if len(report_bytes) < SESSION_INDEX_MIN_LENGTH:
        return []
    if report_bytes[0] == ResponseHeader.SESSION_INDEX:
        return _parse_ec_session_report(report_bytes)
    if report_bytes[0] in _INDEX_TABLE_HEADERS:
        return _parse_multi_session_table(report_bytes)
    return []


def parse_user_id_descriptor(report_bytes: bytes) -> int:
    """Parses User ID from 0xA2 session negotiation or 0xA5 index report payload."""
    if len(report_bytes) >= 3 and report_bytes[0] in _INDEX_TABLE_HEADERS:
        user_id = report_bytes[2]
        return user_id if 0 <= user_id <= MAX_USER_ID else 1
    return 1


def parse_ed_data_frames(report_bytes: bytes, base_timestamp: datetime | None = None,
                         state: dict | None = None) -> list[DataPoint]:
    """Parses 0xED / 0xEB session streaming and storage sub-chunks extracted from Pulsox PO-400 / CMS-60D v2.

    Pass the same `state` dict for the frames of one series, so a base value set in an earlier
    frame carries over (T-113 #8)."""
    datapoints: list[DataPoint] = []
    if base_timestamp is None:
        base_timestamp = datetime.now()

    if len(report_bytes) < LIVE_SUBCHUNK_LENGTH:
        return datapoints

    # 1. Check for 30-byte 0xED 0x04 Subframe
    if (
        len(report_bytes) >= Decompression.ED_SUBFRAME_LENGTH
        and report_bytes[0] == ResponseHeader.STORED_DATA
        and report_bytes[1] == Decompression.ED_STORED_SUBTYPE
    ):
        # T-113 #6/#7: a frame that fails its checksum gives nothing (it used to fall through to
        # the live-frame fallback below), and a 0x00 checksum byte is no free pass.
        if (
            calculate_checksum_7bit(report_bytes[:Decompression.ED_SUBFRAME_PAYLOAD_END])
            != report_bytes[Decompression.ED_SUBFRAME_PAYLOAD_END]
        ):
            return datapoints
        data_type = report_bytes[2]
        flags = report_bytes[7]
        is_spo2 = data_type % 2 == 1  # odd block ids are SpO2, as in the detector (T-113 #8)
        samples = decode_ed_subframes(
            [report_bytes[:Decompression.ED_SUBFRAME_LENGTH]], is_spo2=is_spo2, state=state
        )
        for sample in samples:
            datapoints.append(DataPoint(
                timestamp=base_timestamp,
                spo2=sample if is_spo2 else None,
                heart_rate=sample if not is_spo2 else None,
                ppg_wave=0,
                status_flags=flags,
            ))
        return datapoints

    # 2. Legacy / 6-byte sub-chunk parsing fallback
    index = 0
    while index + LIVE_SUBCHUNK_LENGTH <= len(report_bytes):
        header = report_bytes[index]
        if header in _DATA_FRAME_HEADERS:
            ppg_wave = report_bytes[index + 2]
            heart_rate = report_bytes[index + 3]
            flags = report_bytes[index + 4]
            spo2 = report_bytes[index + 5]

            if SPO2_MIN_LIVE <= spo2 <= SPO2_MAX and HEART_RATE_MIN_LIVE <= heart_rate <= HEART_RATE_MAX:
                datapoints.append(DataPoint(
                    timestamp=base_timestamp,
                    spo2=spo2,
                    heart_rate=heart_rate,
                    ppg_wave=ppg_wave,
                    status_flags=flags
                ))
            index += LIVE_SUBCHUNK_LENGTH
        else:
            index += 1

    return datapoints


parse_eb_data_frames = parse_ed_data_frames


class Parsers:
    """Stateless Factory for parsing inbound 64-byte USB HID Response Reports."""

    @staticmethod
    def parse_device_info(report_bytes: bytes) -> DeviceInfo:
        return parse_device_info(report_bytes)

    @staticmethod
    def parse_serial(report_bytes: bytes) -> tuple[str | None, str | None]:
        return parse_serial_response(report_bytes)

    @staticmethod
    def parse_device_id(report_bytes: bytes) -> str | None:
        return parse_device_id_response(report_bytes)

    @staticmethod
    def parse_set_device_info_ack(report_bytes: bytes) -> int | None:
        return parse_set_device_info_ack(report_bytes)

    @staticmethod
    def parse_geometry(report_bytes: bytes) -> str | None:
        return parse_storage_architecture_response(report_bytes)

    @staticmethod
    def parse_eb_frames(report_bytes: bytes, base_timestamp: datetime | None = None) -> list[DataPoint]:
        return parse_eb_data_frames(report_bytes, base_timestamp)

    @staticmethod
    def parse_ed_frames(report_bytes: bytes, base_timestamp: datetime | None = None) -> list[DataPoint]:
        return parse_ed_data_frames(report_bytes, base_timestamp)

    @staticmethod
    def decode_ed_subframes(subframes: list[bytes], is_spo2: bool = True) -> list[int | None]:
        return decode_ed_subframes(subframes, is_spo2)

    @staticmethod
    def parse_session_index(report_bytes: bytes) -> list[SessionInfo]:
        return parse_session_index_table(report_bytes)

    @staticmethod
    def parse_user_id(report_bytes: bytes) -> int:
        return parse_user_id_descriptor(report_bytes)
