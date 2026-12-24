"""Internal Serial Packet Engine facade for backward compatibility.

This module re-exports components from `fiedle400.engine` and `fiedle400.protocol`.
New code should import directly from `fiedle400.engine`.
"""

from .engine import (
    Cms50F37Engine,
    DecodedPacket,
    SerialByteStreamBuffer,
    SerialDeviceEngine,
    SerialPacketDetector,
    make_engine,
)
from .protocol import (
    Commands,
    DataPoint,
    DeviceInfo,
    Parsers,
    SessionInfo,
    decode_status_flags,
)

__all__ = [
    "make_engine",
    "Cms50F37Engine",
    "SerialByteStreamBuffer",
    "SerialPacketDetector",
    "SerialDeviceEngine",
    "DecodedPacket",
    "DataPoint",
    "SessionInfo",
    "DeviceInfo",
    "Parsers",
    "Commands",
    "decode_status_flags",
]
