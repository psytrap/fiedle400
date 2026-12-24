"""Outbound 64-byte USB HID report builders and Commands factory."""

import re
from datetime import datetime
from enum import IntEnum

from .checksums import SEVEN_BIT_MASK, SEVEN_BIT_SHIFT, calculate_checksum_7bit
from .models import Framing, Opcode


class StorageSubcommand(IntEnum):
    """Storage Transfer Sub-commands for 0x9D Reports."""
    INIT = 0x02
    READ_BLOCK = 0x04


# Legacy Storage Subcommand Aliases
SUBCOMMAND_STORAGE_INIT = StorageSubcommand.INIT
SUBCOMMAND_STORAGE_READ_BLOCK = StorageSubcommand.READ_BLOCK

# Bare-report framing and command payload constants
BARE_REPORT_PADDING = 0x00
UNLOCK_SUBFRAME_PADDING = 6
STORAGE_INIT_FILL = SEVEN_BIT_MASK
STORAGE_INIT_CHECKSUM = 0x1C
STORAGE_DELETE_SUBCOMMAND = 0x7F
DEFAULT_USER_ID = 0x01
SERIES_SPO2 = 1
SERIES_PULSE = 2

SESSION_INDEX_QUERY_ARGS = [0x01, 0x1D]
SESSION_INDEX_RESET_ARGS = [0x80, 0x00]
DATA_STREAM_START_ARGS = [0x00, 0x1B]
DATA_STREAM_STOP_ARGS = [0x80, 0x00]

SET_RTC_CHECKSUM_BASE = 0x133
SET_RTC_TRAILER = [0x01, 0x34]
READ_RTC_SUBCOMMAND = 0x02

DEVICE_ID_MAX_LEN = 7
DEVICE_ID_ALLOWED_DESCRIPTION = "1–7 ASCII characters: A–Z, a–z, 0–9, space, _, -, +"
SET_DEVICE_ID_SUBINDEX = 0x03
_DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9 _+-]{1,7}$")


def validate_device_id(value: str) -> str:
    """Validate a PO-400 Device ID against SpO2.exe's character and length rules.

    Matches SpO2.exe (`0x0045393d` + `0x00453e2c`): 1–7 characters from
    A–Z, a–z, 0–9, space, '_', '-', '+'. Rejects empty or whitespace-only
    strings so callers do not accidentally blank the stored ID.
    """
    if (
        not isinstance(value, str)
        or not (1 <= len(value) <= DEVICE_ID_MAX_LEN)
        or not value.strip()
        or not _DEVICE_ID_RE.match(value)
    ):
        raise ValueError(
            f"Invalid Device ID {value!r}. Must be {DEVICE_ID_ALLOWED_DESCRIPTION} "
            "(at least 1 non-space character)."
        )
    return value


def build_set_device_id_command(device_id: str) -> bytes:
    """Builds a 64-byte 0x8F 0x03 HID report to write the 7-character PO-400 Device ID.

    Frame (10 B, zero-padded to 64 B):
        [0x8F, 0x03, *padded_7_bytes, chk]
    where `padded_7_bytes` is `device_id.rjust(7, " ").encode("ascii")` masked to 7 bits
    and `chk = sum(frame[:9]) & 0x7F` (SpO2.exe static analysis, PROTOCOL.md §3.8).
    """
    validated = validate_device_id(device_id)
    padded = [byte & SEVEN_BIT_MASK for byte in validated.rjust(DEVICE_ID_MAX_LEN, " ").encode("ascii")]
    frame = [Opcode.SET_DEVICE_INFO, SET_DEVICE_ID_SUBINDEX, *padded]
    frame.append(calculate_checksum_7bit(frame))
    return bytes(frame + [BARE_REPORT_PADDING] * (Framing.REPORT_LENGTH - len(frame)))


def build_hid_command(command_code: int, args: list[int] | None = None) -> bytes:
    """Builds a 64-byte HID output report formatted for Contec/GigaDevice HID controllers.

    Format: 0x7D, 0x81, command_code, [args...], padded to 64 bytes with 0x80.
    """
    payload = [Framing.HEADER_BYTE_0, Framing.HEADER_BYTE_1, command_code & 0xFF]
    if args:
        payload.extend([argument & 0xFF for argument in args])

    padding_length = Framing.REPORT_LENGTH - len(payload)
    return bytes(payload + [Framing.PADDING_BYTE] * padding_length)


def build_unlock_negotiate_handshake() -> bytes:
    """Builds the 64-byte combined unlock & storage negotiation HID report (Packet #549).

    Concatenates Opcode.UNLOCK_HANDSHAKE (0xA7) and Opcode.STORAGE_NEGOTIATION (0xA2)
    to unlock the PO-400 microcontroller state machine.
    """
    sub_unlock = [Framing.HEADER_BYTE_0, Framing.HEADER_BYTE_1, Opcode.UNLOCK_HANDSHAKE] + [Framing.PADDING_BYTE] * UNLOCK_SUBFRAME_PADDING
    sub_negotiate = [Framing.HEADER_BYTE_0, Framing.HEADER_BYTE_1, Opcode.STORAGE_NEGOTIATION]
    payload = sub_unlock + sub_negotiate
    padding_length = Framing.REPORT_LENGTH - len(payload)
    return bytes(payload + [Framing.PADDING_BYTE] * padding_length)


def build_session_data_command(sub_command: int, block_id: int, session_id: int) -> bytes:
    """Builds a 64-byte 0x9D HID storage command report matching exact PCAP / usbmon 9-byte framing.

    Header Framing (9 Bytes):
        [0x9D, sub_command, block_id, user_id, session_id, 0x00, 0x00, 0x00, checksum]
    """
    if sub_command == StorageSubcommand.INIT:
        command = [
            Opcode.STORAGE_READ,
            StorageSubcommand.INIT,
            STORAGE_INIT_FILL,
            STORAGE_INIT_FILL,
            STORAGE_INIT_FILL,
            0x00,
            0x00,
            0x00,
            STORAGE_INIT_CHECKSUM,
        ]
    else:
        # 7-bit fields and checksum, like every other command (T-113 #11).
        base = [
            Opcode.STORAGE_READ,
            sub_command & SEVEN_BIT_MASK,
            block_id & SEVEN_BIT_MASK,
            DEFAULT_USER_ID,
            session_id & SEVEN_BIT_MASK,
            0x00,
            0x00,
            0x00,
        ]
        checksum = calculate_checksum_7bit(base)
        command = base + [checksum]

    command.extend([BARE_REPORT_PADDING] * (Framing.REPORT_LENGTH - len(command)))
    return bytes(command)


def build_session_page_command(data_type: int, session_id: int, page_index: int = 0, user_id: int = 1) -> bytes:
    """Builds a 64-byte 0x9D HID storage command report requesting flash subframes.

    Header Framing (9 Bytes):
        [0x9D, 0x04, data_type, user_id, session_id, sub_low, sub_high, sub_top, checksum]

    Checksum Formula:
        sum(header[0:8]) % 128

    `sub_top` (bits 14..20 of the sample offset) is confirmed on real PO-400 hardware (`P118`,
    2026-12-24, Session #2 with 20,175 samples): offsets 16384..20175 on SpO2 and 16384, 20175
    on Pulse returned exact `full[offset:]` data with no wrap-around. Before T-112 it was always
    0, so an offset past 16383 s (about 4 h 33 min) wrapped to the start of the recording.
    """
    sub_low = page_index & SEVEN_BIT_MASK
    sub_high = (page_index >> SEVEN_BIT_SHIFT) & SEVEN_BIT_MASK
    sub_top = (page_index >> (SEVEN_BIT_SHIFT * 2)) & SEVEN_BIT_MASK
    base = [
        Opcode.STORAGE_READ,
        StorageSubcommand.READ_BLOCK,
        data_type & 0xFF,
        user_id & 0xFF,
        session_id & 0xFF,
        sub_low,
        sub_high,
        sub_top,
    ]
    checksum = calculate_checksum_7bit(base)
    command = base + [checksum]
    command.extend([BARE_REPORT_PADDING] * (Framing.REPORT_LENGTH - len(command)))
    return bytes(command)


def build_session_index_query_command() -> bytes:
    """Builds the 64-byte 0x9C report to query the stored session metadata index table."""
    return build_hid_command(Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_QUERY_ARGS)


def build_reset_session_index_command() -> bytes:
    """Builds the 64-byte 0x9C report to reset the flash session index iterator back to slot 0."""
    return build_hid_command(Opcode.SESSION_INDEX_QUERY, SESSION_INDEX_RESET_ARGS)


def build_data_stream_query_command() -> bytes:
    """Builds the 64-byte 0x9B report to activate periodic data streaming."""
    return build_hid_command(Opcode.DATA_STREAM_QUERY, DATA_STREAM_START_ARGS)


def build_stop_data_stream_command() -> bytes:
    """Builds the 64-byte 0x9B report to deactivate periodic data streaming (0x9B [0x80, 0x00])."""
    return build_hid_command(Opcode.DATA_STREAM_QUERY, DATA_STREAM_STOP_ARGS)


def build_storage_init_command() -> bytes:
    """Builds the 64-byte 0x9D storage transfer initialization report."""
    return build_session_data_command(StorageSubcommand.INIT, STORAGE_INIT_FILL, STORAGE_INIT_FILL)


def build_segment_ack_command() -> bytes:
    """Builds the 64-byte 0x9D 0x02 non-destructive segment acknowledgment report."""
    return build_session_data_command(StorageSubcommand.INIT, STORAGE_INIT_FILL, STORAGE_INIT_FILL)


def build_storage_block_command(block_id: int, session_id: int) -> bytes:
    """Builds the 64-byte 0x9D report to request a specific session block."""
    return build_session_data_command(StorageSubcommand.READ_BLOCK, block_id, session_id)


def build_delete_all_command() -> bytes:
    """DESTRUCTIVE: `9D 7F 7F 7F 7F 00 00 19`, SpO2 Assistant's "Delete All" (PROTOCOL.md 3.13).

    Erases every Auto-mode recording; confirmed by the vendor captures. Byte for byte as the
    vendor sends it (8 bytes, checksum at byte 7).
    """
    command = [
        Opcode.STORAGE_READ,
        STORAGE_DELETE_SUBCOMMAND,
        STORAGE_INIT_FILL,
        STORAGE_INIT_FILL,
        STORAGE_INIT_FILL,
        0x00,
        0x00,
    ]
    command.append(calculate_checksum_7bit(command))
    return bytes(command + [BARE_REPORT_PADDING] * (Framing.REPORT_LENGTH - len(command)))


def build_delete_entry_command(user_id: int, entry: int, series: int = SERIES_PULSE) -> bytes:
    """DESTRUCTIVE: `9D 7F [series] [user] [entry] 00 00 [chk]`, SpO2 Assistant's "Delete" of one
    data series (2 = pulse, 1 = SpO2) of one recording (PROTOCOL.md 3.13). Decoded from SpO2.exe;
    never captured on the wire."""
    command = [
        Opcode.STORAGE_READ,
        STORAGE_DELETE_SUBCOMMAND,
        series & SEVEN_BIT_MASK,
        user_id & SEVEN_BIT_MASK,
        entry & SEVEN_BIT_MASK,
        0x00,
        0x00,
    ]
    command.append(calculate_checksum_7bit(command))
    return bytes(command + [BARE_REPORT_PADDING] * (Framing.REPORT_LENGTH - len(command)))


def build_set_time_command(date_time: datetime | None = None) -> bytes:
    """Builds a 64-byte 0x83 HID report to set the device Real-Time Clock (RTC)."""
    if date_time is None:
        date_time = datetime.now()
    year = date_time.year % 100
    month = date_time.month
    day = date_time.day
    hour = date_time.hour
    minute = date_time.minute
    second = date_time.second
    buffer = [Opcode.SET_RTC, year, month, day, hour, minute, second]
    # Vendor SET_RTC framing (PROTOCOL.md §3.3): complement checksum (0x133 - sum) followed by 0x01 0x34 trailer.
    checksum = (SET_RTC_CHECKSUM_BASE - sum(buffer)) & 0xFF
    payload = buffer + [checksum] + SET_RTC_TRAILER
    padding_length = Framing.REPORT_LENGTH - len(payload)
    return bytes(payload + [BARE_REPORT_PADDING] * padding_length)


def build_read_time_command() -> bytes:
    """Builds a 64-byte 0x82 HID report to read the active device Real-Time Clock (RTC)."""
    buffer = [Opcode.READ_RTC, READ_RTC_SUBCOMMAND, 0x00, 0x00, 0x00, 0x00, 0x00]
    checksum = sum(buffer) & 0xFF
    buffer.append(checksum)
    padding_length = Framing.REPORT_LENGTH - len(buffer)
    return bytes(buffer + [BARE_REPORT_PADDING] * padding_length)


class Commands:
    """Stateless Factory for constructing 64-byte USB HID Outbound Command Reports."""

    @staticmethod
    def build_hid(command_code: int, args: list[int] | None = None) -> bytes:
        return build_hid_command(command_code, args)

    @staticmethod
    def unlock_handshake() -> bytes:
        return build_unlock_negotiate_handshake()

    @staticmethod
    def session_data(sub_command: int, block_id: int, session_id: int) -> bytes:
        return build_session_data_command(sub_command, block_id, session_id)

    @staticmethod
    def query_sessions() -> bytes:
        return build_session_index_query_command()

    @staticmethod
    def reset_session_index() -> bytes:
        return build_reset_session_index_command()

    @staticmethod
    def query_data_stream() -> bytes:
        return build_data_stream_query_command()

    @staticmethod
    def stop_data_stream() -> bytes:
        return build_stop_data_stream_command()

    @staticmethod
    def storage_init() -> bytes:
        return build_storage_init_command()

    @staticmethod
    def storage_block(block_id: int, session_id: int) -> bytes:
        return build_storage_block_command(block_id, session_id)

    @staticmethod
    def session_page(data_type: int, session_id: int, page_index: int = 0, user_id: int = 1) -> bytes:
        return build_session_page_command(data_type, session_id, page_index, user_id)

    @staticmethod
    def segment_ack() -> bytes:
        return build_segment_ack_command()

    @staticmethod
    def delete_all() -> bytes:
        return build_delete_all_command()

    @staticmethod
    def delete_entry(user_id: int, entry: int, series: int = SERIES_PULSE) -> bytes:
        return build_delete_entry_command(user_id, entry, series)

    @staticmethod
    def read_time() -> bytes:
        return build_read_time_command()

    @staticmethod
    def set_time(date_time: datetime | None = None) -> bytes:
        return build_set_time_command(date_time)

    @staticmethod
    def set_device_id(device_id: str) -> bytes:
        return build_set_device_id_command(device_id)
