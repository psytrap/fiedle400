"""Serial Packet Engine package for Pulsox PO-400 / CMS-60D Pulse Oximeters.

Provides stream buffering, packet detection, and high-level device controller workflows.
"""

from ..protocol import DecodedPacket
from .buffer import SerialByteStreamBuffer
from .cms50f37 import Cms50F37Engine
from .detector import SerialPacketDetector
from .device import SerialDeviceEngine

__all__ = [
    "SerialByteStreamBuffer",
    "SerialPacketDetector",
    "SerialDeviceEngine",
    "Cms50F37Engine",
    "DecodedPacket",
]
