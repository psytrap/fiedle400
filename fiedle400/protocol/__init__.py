"""Pulsox PO-400 Protocol Package.

Exports all wire framing, data models, checksums, commands, parsers, and decompression utilities.
"""

from .checksums import (
    MSB_BIT,
    SEVEN_BIT_MASK,
    SEVEN_BIT_SHIFT,
    calculate_checksum_7bit,
    unpack_7bit_le_28bit,
)
from .commands import (
    SUBCOMMAND_STORAGE_INIT,
    SUBCOMMAND_STORAGE_READ_BLOCK,
    Commands,
    StorageSubcommand,
    build_data_stream_query_command,
    build_hid_command,
    build_read_time_command,
    build_reset_session_index_command,
    build_segment_ack_command,
    build_session_data_command,
    build_session_index_query_command,
    build_session_page_command,
    build_set_time_command,
    build_stop_data_stream_command,
    build_storage_block_command,
    build_storage_init_command,
    build_unlock_negotiate_handshake,
)
from .decompression import (
    decode_ed_subframes,
    decode_status_flags,
    unmask_subframe_msb,
)
from .hardware import (
    HID_USB_IDS,
    KNOWN_DEVICES,
    MODEL_STRINGS,
    SERIAL_USB_IDS,
    decode_usb_vid_pid,
    describe_model,
    is_known_model,
)
from .models import (
    HEART_RATE_MAX,
    HEART_RATE_MAX_STORED,
    HEART_RATE_MIN_LIVE,
    HEART_RATE_MIN_STORED,
    SPO2_MAX,
    SPO2_MIN_LIVE,
    SPO2_MIN_STORED,
    DataPoint,
    DecodedPacket,
    DeviceInfo,
    Framing,
    Opcode,
    ResponseHeader,
    SessionInfo,
)
from .parsers import (
    Parsers,
    parse_device_info,
    parse_eb_data_frames,
    parse_ed_data_frames,
    parse_serial_response,
    parse_session_index_table,
    parse_storage_architecture_response,
    parse_user_id_descriptor,
)

__all__ = [
    # Models
    "Framing",
    "Opcode",
    "ResponseHeader",
    "SPO2_MIN_LIVE",
    "SPO2_MIN_STORED",
    "SPO2_MAX",
    "HEART_RATE_MIN_LIVE",
    "HEART_RATE_MIN_STORED",
    "HEART_RATE_MAX",
    "HEART_RATE_MAX_STORED",
    "DataPoint",
    "SessionInfo",
    "DeviceInfo",
    "DecodedPacket",
    # Checksums
    "SEVEN_BIT_MASK",
    "SEVEN_BIT_SHIFT",
    "MSB_BIT",
    "calculate_checksum_7bit",
    "unpack_7bit_le_28bit",
    # Decompression
    "unmask_subframe_msb",
    "decode_status_flags",
    "decode_ed_subframes",
    # Commands
    "Commands",
    "StorageSubcommand",
    "SUBCOMMAND_STORAGE_INIT",
    "SUBCOMMAND_STORAGE_READ_BLOCK",
    "build_hid_command",
    "build_unlock_negotiate_handshake",
    "build_session_data_command",
    "build_session_page_command",
    "build_session_index_query_command",
    "build_reset_session_index_command",
    "build_data_stream_query_command",
    "build_stop_data_stream_command",
    "build_storage_init_command",
    "build_segment_ack_command",
    "build_storage_block_command",
    "build_set_time_command",
    "build_read_time_command",
    # Parsers
    "Parsers",
    "parse_serial_response",
    "parse_storage_architecture_response",
    "parse_device_info",
    "parse_session_index_table",
    "parse_user_id_descriptor",
    "parse_ed_data_frames",
    "parse_eb_data_frames",
    # Hardware
    "decode_usb_vid_pid",
    "KNOWN_DEVICES",
    "describe_model",
    "is_known_model",
    "HID_USB_IDS",
    "SERIAL_USB_IDS",
    "MODEL_STRINGS",
]
