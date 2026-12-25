"""Protocol data models, opcodes, and framing constants for Pulsox PO-400."""

from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum

# Valid physiological reading bounds shared across protocol decoders, export, and analysis.
SPO2_MIN_LIVE = 30
SPO2_MIN_STORED = 1
SPO2_MAX = 100
HEART_RATE_MIN_LIVE = 25
HEART_RATE_MIN_STORED = 1
HEART_RATE_MAX = 250
HEART_RATE_MAX_STORED = 254  # stored series/desaturation ceiling; 255 (0xFF) is the invalid sentinel


class Framing(IntEnum):
    """Protocol HID Report Framing, Header, and 7-Bit Wire Constants."""
    REPORT_LENGTH = 64
    HEADER_BYTE_0 = 0x7D
    HEADER_BYTE_1 = 0x81
    PADDING_BYTE = 0x80
    SEVEN_BIT_MASK = 0x7F
    SEVEN_BIT_SHIFT = 7
    MSB_BIT = 0x80


class StorageSubcommand(IntEnum):
    """Storage Transfer Sub-commands for 0x9D Reports."""
    INIT = 0x02
    READ_BLOCK = 0x04
    DELETE = 0x7F


class Series(IntEnum):
    """Stored recording data series identifiers for 0x9D commands and 0xED frames."""
    SPO2 = 0x01
    PULSE = 0x02


class Decompression(IntEnum):
    """0xED stored-data subframe geometry and delta-nibble decompression constants."""
    ED_SUBFRAME_LENGTH = 30
    ED_SUBFRAME_PAYLOAD_END = 29
    ED_SUBFRAME_DATA_START = 8
    ED_SUBFRAME_MASK_BITS = 7
    ED_STORED_SUBTYPE = 0x04
    NIBBLE_MASK = 0x0F
    NIBBLE_SHIFT = 4
    DYNAMIC_BASE_ESCAPE = 0xF0
    EOF_TERMINATOR_BYTE = 0xFF


class Opcode(IntEnum):
    """Protocol Command Opcodes for Pulsox PO-400 / Contec CMS-60D v2."""
    UNLOCK_HANDSHAKE = 0xA7
    STORAGE_NEGOTIATION = 0xA2
    MODEL_QUERY = 0x81
    READ_RTC = 0x82
    SET_RTC = 0x83
    DEVICE_INFO = 0x8E
    SET_DEVICE_INFO = 0x8F
    SESSION_INDEX_QUERY = 0x9C
    DATA_STREAM_QUERY = 0x9B
    STORAGE_READ = 0x9D
    FLASH_CLEAR = 0xAA
    GEOMETRY_QUERY = 0x9E
    HARDWARE_INFO = 0xAD


class ResponseHeader(IntEnum):
    """Inbound frame header bytes for Pulsox PO-400 / Contec CMS-60D v2."""
    FIRMWARE_VERSION = 0x81
    SERIAL_PROFILE = 0x8E
    GEOMETRY = 0x9E
    GEOMETRY_ALT = 0x9F
    LIVE_STREAM = 0xEB
    SESSION_INDEX = 0xEC
    STORED_DATA = 0xED
    COMMAND_ACK = 0xF0
    MODEL_DESCRIPTOR = 0xF1
    RTC_RESPONSE = 0xF2
    SET_RTC_ACK = 0xF3
    USER_PROFILE = 0xFE
    SET_DEVICE_INFO_ACK = 0xFF


@dataclass
class DataPoint:
    """Instantaneous physiological sample."""
    timestamp: datetime
    spo2: int | None = None
    heart_rate: int | None = None
    ppg_wave: int | None = None
    status_flags: int = 0

    @property
    def is_valid(self) -> bool:
        """Returns True if SpO2 and Heart Rate readings are within valid physiological range."""
        if self.spo2 is not None and self.heart_rate is not None:
            return (
                SPO2_MIN_LIVE <= self.spo2 <= SPO2_MAX
                and HEART_RATE_MIN_LIVE <= self.heart_rate <= HEART_RATE_MAX
            )
        return False


@dataclass
class SessionInfo:
    """Stored recording session metadata."""
    session_id: int
    user_id: int = 1
    record_count: int = 0
    stored_duration_seconds: int = 0
    timestamp: datetime | None = None
    raw_samples: int = 0   # samples stored (0xEC header), one per second, so equal to record_count (T-075)
    manual: bool = False   # the Manual-mode recording (0xD0 header, PROTOCOL.md 3.14), not an 0xEC entry

    @property
    def duration_seconds(self) -> int:
        """Returns duration in seconds."""
        if self.stored_duration_seconds > 0:
            return self.stored_duration_seconds
        return max(0, self.record_count)

    @property
    def duration_text(self) -> str:
        """Formats record count into human-readable duration (e.g., '3h 37m 36s', '42m 44s', '15s')."""
        total_seconds = self.duration_seconds
        if total_seconds <= 0:
            return "0s"
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60
        if hours > 0:
            return f"{hours}h {minutes:02d}m {seconds:02d}s"
        elif minutes > 0:
            return f"{minutes}m {seconds:02d}s"
        else:
            return f"{seconds}s"


@dataclass
class DeviceInfo:
    """Hardware and firmware descriptors."""
    firmware_version: str | None = None
    hardware_id: str | None = None
    vendor_id: str | None = None
    product_id: str | None = None
    serial_number: str | None = None
    device_id: str | None = None
    user_profile: str | None = None
    flash_geometry: str | None = None


@dataclass
class DecodedPacket:
    """Represents a single parsed packet event detected from the byte stream."""
    packet_type: str  # "SESSION_INDEX", "STORED_BLOCK", "LIVE_STREAM", "COMMAND_ACK", "RTC_RESPONSE", "DEVICE_INFO", "SERIAL_PROFILE", "GEOMETRY_INFO", "FLASH_SENTINEL", "CORRUPT_FRAME"
    timestamp: datetime
    spo2: int | None = None
    heart_rate: int | None = None
    ppg_wave: int = 0
    status_flags: int = 0x00
    status_text: str = "ok"
    session_info: SessionInfo | None = None
    device_info: DeviceInfo | None = None
    raw_payload: bytes | None = None
    block_id: int | None = None
    sequence: int | None = None
    sequence_gap: bool = False
    expected_sequence: int | None = None
    invalid_sample: bool = False  # stored series pair outside the physiological range (finger out): value is None
