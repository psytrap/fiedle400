"""Protocol data models, opcodes, and framing constants for Pulsox PO-400."""

from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum
from typing import Optional


class Framing(IntEnum):
    """Protocol HID Report Framing and Header Constants."""
    REPORT_LENGTH = 64
    HEADER_BYTE_0 = 0x7D
    HEADER_BYTE_1 = 0x81
    PADDING_BYTE = 0x80
    SESSION_INDEX_HEADER = 0xEC  # Response report header byte for stored session index metadata
    MAX_SESSION_SLOTS = 32       # Maximum stored session slot capacity in device EEPROM/Flash


# --- Protocol Timing Constants ---
# Microcontrollers over USB HID require small delays between writes to flush output buffers
# and allow report state machines to transition without packet drops.
HID_POLL_INTERVAL_SECONDS = 0.002   # 2ms poll interval to avoid high CPU utilization during HID reads
HID_READ_TIMEOUT_SECONDS = 0.25     # 250ms maximum timeout when waiting for a specific HID response packet
COMMAND_ACK_DELAY_SECONDS = 0.05    # 50ms settling time after issuing command reports before reading ACKs


class Opcode(IntEnum):
    """Protocol Command Opcodes for Pulsox PO-400 / Contec CMS-60D v2."""
    UNLOCK_HANDSHAKE = 0xA7
    STORAGE_NEGOTIATION = 0xA2
    READ_RTC = 0x82
    SET_RTC = 0x83
    DEVICE_INFO = 0x8E
    SESSION_INDEX_QUERY = 0x9C
    DATA_STREAM_QUERY = 0x9B
    STORAGE_READ = 0x9D
    FLASH_CLEAR = 0xAA
    GEOMETRY_QUERY = 0x9E


@dataclass
class DataPoint:
    """Instantaneous physiological sample."""
    timestamp: datetime
    spo2: Optional[int] = None
    heart_rate: Optional[int] = None
    ppg_wave: Optional[int] = None
    status_flags: int = 0

    @property
    def is_valid(self) -> bool:
        """Returns True if SpO2 and Heart Rate readings are within valid physiological range."""
        if self.spo2 is not None and self.heart_rate is not None:
            return 30 <= self.spo2 <= 100 and 25 <= self.heart_rate <= 250
        return False


@dataclass
class SessionInfo:
    """Stored recording session metadata."""
    session_id: int
    user_id: int = 1
    record_count: int = 0
    stored_duration_seconds: int = 0
    timestamp: Optional[datetime] = None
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
    firmware_version: Optional[str] = None
    hardware_id: Optional[str] = None
    vendor_id: Optional[str] = None
    product_id: Optional[str] = None
    serial_number: Optional[str] = None
    user_profile: Optional[str] = None
    flash_geometry: Optional[str] = None


@dataclass
class DecodedPacket:
    """Represents a single parsed packet event detected from the byte stream."""
    packet_type: str  # "SESSION_INDEX", "STORED_BLOCK", "LIVE_STREAM", "COMMAND_ACK", "RTC_RESPONSE", "DEVICE_INFO", "SERIAL_PROFILE", "GEOMETRY_INFO", "FLASH_SENTINEL", "CORRUPT_FRAME"
    timestamp: datetime
    spo2: Optional[int] = None
    heart_rate: Optional[int] = None
    ppg_wave: int = 0
    status_flags: int = 0x00
    status_text: str = "ok"
    session_info: Optional[SessionInfo] = None
    device_info: Optional[DeviceInfo] = None
    raw_payload: Optional[bytes] = None
    block_id: Optional[int] = None
    sequence: Optional[int] = None
    sequence_gap: bool = False
    expected_sequence: Optional[int] = None
    invalid_sample: bool = False  # stored series pair outside the physiological range (finger out): value is None
