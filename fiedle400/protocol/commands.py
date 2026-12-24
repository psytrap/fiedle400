"""Outbound 64-byte USB HID report builders and Commands factory."""

from datetime import datetime
from enum import IntEnum
from typing import List, Optional

from .models import Framing, Opcode
from .checksums import calculate_checksum_7bit


class StorageSubcommand(IntEnum):
    """Storage Transfer Sub-commands for 0x9D Reports."""
    INIT = 0x02
    READ_BLOCK = 0x04
    FINALIZE = 0x7F


# Legacy Storage Subcommand Aliases
SUBCOMMAND_STORAGE_INIT = StorageSubcommand.INIT
SUBCOMMAND_STORAGE_READ_BLOCK = StorageSubcommand.READ_BLOCK
SUBCOMMAND_STORAGE_FINALIZE = StorageSubcommand.FINALIZE


def build_hid_command(command_code: int, args: Optional[List[int]] = None) -> bytes:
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
    sub_unlock = [Framing.HEADER_BYTE_0, Framing.HEADER_BYTE_1, Opcode.UNLOCK_HANDSHAKE] + [Framing.PADDING_BYTE] * 6
    sub_negotiate = [Framing.HEADER_BYTE_0, Framing.HEADER_BYTE_1, Opcode.STORAGE_NEGOTIATION]
    payload = sub_unlock + sub_negotiate
    padding_length = Framing.REPORT_LENGTH - len(payload)
    return bytes(payload + [Framing.PADDING_BYTE] * padding_length)


def build_session_data_command(sub_command: int, block_id: int, session_id: int) -> bytes:
    """Builds a 64-byte 0x9D HID storage command report matching exact PCAP / usbmon 9-byte framing.

    Header Framing (9 Bytes):
        [0x9D, sub_command, block_id, user_id, session_id, 0x00, 0x00, 0x00, checksum]
    """
    if sub_command == SUBCOMMAND_STORAGE_INIT:
        command = [0x9D, 0x02, 0x7F, 0x7F, 0x7F, 0x00, 0x00, 0x00, 0x1C]
    elif sub_command == SUBCOMMAND_STORAGE_FINALIZE:
        command = [0x9D, 0x7F, 0x7F, 0x7F, 0x7F, 0x00, 0x00, 0x00, 0x19]
    else:
        # 7-bit fields and checksum, like every other command (T-113 #11).
        base = [0x9D, sub_command & 0x7F, block_id & 0x7F, 0x01, session_id & 0x7F, 0x00, 0x00, 0x00]
        checksum = sum(base) & 0x7F
        command = base + [checksum]
    
    command.extend([0x00] * (64 - len(command)))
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
    sub_low = page_index & 0x7F
    sub_high = (page_index >> 7) & 0x7F
    sub_top = (page_index >> 14) & 0x7F
    base = [0x9D, 0x04, data_type & 0xFF, user_id & 0xFF, session_id & 0xFF, sub_low, sub_high, sub_top]
    checksum = calculate_checksum_7bit(base)
    command = base + [checksum]
    command.extend([0x00] * (64 - len(command)))
    return bytes(command)


def build_session_index_query_command() -> bytes:
    """Builds the 64-byte 0x9C report to query the stored session metadata index table."""
    return build_hid_command(Opcode.SESSION_INDEX_QUERY, [0x01, 0x1D])


def build_reset_session_index_command() -> bytes:
    """Builds the 64-byte 0x9C report to reset the flash session index iterator back to slot 0."""
    return build_hid_command(Opcode.SESSION_INDEX_QUERY, [0x80, 0x00])


def build_data_stream_query_command() -> bytes:
    """Builds the 64-byte 0x9B report to activate periodic data streaming."""
    return build_hid_command(Opcode.DATA_STREAM_QUERY, [0x00, 0x1B])


def build_stop_data_stream_command() -> bytes:
    """Builds the 64-byte 0x9B report to deactivate periodic data streaming (0x9B [0x80, 0x00])."""
    return build_hid_command(Opcode.DATA_STREAM_QUERY, [0x80, 0x00])


def build_storage_init_command() -> bytes:
    """Builds the 64-byte 0x9D storage transfer initialization report."""
    return build_session_data_command(SUBCOMMAND_STORAGE_INIT, 0x7F, 0x7F)


def build_read_spo2_block_command(session_id: int = 1) -> bytes:
    """Builds the 64-byte 0x9D 0x04 0x01 report to request the SpO2 data block (Block 1)."""
    return build_session_data_command(SUBCOMMAND_STORAGE_READ_BLOCK, 0x01, session_id)


def build_read_pulse_block_command(session_id: int = 1) -> bytes:
    """Builds the 64-byte 0x9D 0x04 0x02 report to request the Pulse Rate data block (Block 2)."""
    return build_session_data_command(SUBCOMMAND_STORAGE_READ_BLOCK, 0x02, session_id)


def build_segment_ack_command() -> bytes:
    """Builds the 64-byte 0x9D 0x02 non-destructive segment acknowledgment report."""
    return build_session_data_command(SUBCOMMAND_STORAGE_INIT, 0x7F, 0x7F)


def build_storage_block_command(block_id: int, session_id: int) -> bytes:
    """Builds the 64-byte 0x9D report to request a specific session block."""
    return build_session_data_command(SUBCOMMAND_STORAGE_READ_BLOCK, block_id, session_id)


def build_delete_all_command() -> bytes:
    """DESTRUCTIVE: `9D 7F 7F 7F 7F 00 00 19`, SpO2 Assistant's "Delete All" (PROTOCOL.md 3.13).

    Erases every Auto-mode recording; confirmed by the vendor captures. Byte for byte as the
    vendor sends it (8 bytes, checksum at byte 7).
    """
    command = [0x9D, 0x7F, 0x7F, 0x7F, 0x7F, 0x00, 0x00]
    command.append(calculate_checksum_7bit(command))
    return bytes(command + [0x00] * (64 - len(command)))


def build_delete_entry_command(user_id: int, entry: int, series: int = 2) -> bytes:
    """DESTRUCTIVE: `9D 7F [series] [user] [entry] 00 00 [chk]`, SpO2 Assistant's "Delete" of one
    data series (2 = pulse, 1 = SpO2) of one recording (PROTOCOL.md 3.13). Decoded from SpO2.exe;
    never captured on the wire."""
    command = [0x9D, 0x7F, series & 0x7F, user_id & 0x7F, entry & 0x7F, 0x00, 0x00]
    command.append(calculate_checksum_7bit(command))
    return bytes(command + [0x00] * (64 - len(command)))


def build_storage_finalize_command() -> bytes:
    """Old name for `build_delete_all_command` (the bytes were once read as a "finalize")."""
    return build_delete_all_command()


def build_select_session_command(session_id: int) -> bytes:
    """Builds the 64-byte 0xA5 HID report to select an active session index slot."""
    return build_hid_command(0xA5, [session_id & 0xFF, 0x00])


def build_download_session_command(session_id: int) -> bytes:
    """Builds the 64-byte 0xA6 HID report to initiate session download handshake."""
    return build_hid_command(0xA6, [session_id & 0xFF, 0x00])


def build_set_time_command(date_time: Optional[datetime] = None) -> bytes:
    """Builds a 64-byte 0x83 HID report to set the device Real-Time Clock (RTC)."""
    if date_time is None:
        date_time = datetime.now()
    year = date_time.year % 100
    month = date_time.month
    day = date_time.day
    hour = date_time.hour
    minute = date_time.minute
    second = date_time.second
    buffer = [0x83, year, month, day, hour, minute, second]
    checksum = (0x133 - sum(buffer)) & 0xFF
    payload = buffer + [checksum, 0x01, 0x34]
    padding_length = 64 - len(payload)
    return bytes(payload + [0x00] * padding_length)


def build_read_time_command() -> bytes:
    """Builds a 64-byte 0x82 HID report to read the active device Real-Time Clock (RTC)."""
    buffer = [0x82, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00]
    checksum = sum(buffer) & 0xFF
    buffer.append(checksum)
    padding_length = 64 - len(buffer)
    return bytes(buffer + [0x00] * padding_length)


class Commands:
    """Stateless Factory for constructing 64-byte USB HID Outbound Command Reports."""
    
    @staticmethod
    def build_hid(command_code: int, args: Optional[List[int]] = None) -> bytes:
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
    def read_spo2_block(session_id: int = 1) -> bytes:
        return build_read_spo2_block_command(session_id)

    @staticmethod
    def read_pulse_block(session_id: int = 1) -> bytes:
        return build_read_pulse_block_command(session_id)

    @staticmethod
    def storage_finalize() -> bytes:
        return build_storage_finalize_command()

    @staticmethod
    def delete_all() -> bytes:
        return build_delete_all_command()

    @staticmethod
    def delete_entry(user_id: int, entry: int, series: int = 2) -> bytes:
        return build_delete_entry_command(user_id, entry, series)

    @staticmethod
    def read_time() -> bytes:
        return build_read_time_command()

    @staticmethod
    def set_time(date_time: Optional[datetime] = None) -> bytes:
        return build_set_time_command(date_time)

    @staticmethod
    def select_session(session_id: int) -> bytes:
        return build_select_session_command(session_id)

    @staticmethod
    def download_session(session_id: int) -> bytes:
        return build_download_session_command(session_id)
