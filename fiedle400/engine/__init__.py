"""Serial Packet Engine package for Pulsox PO-400 / CMS-60D Pulse Oximeters.

Provides stream buffering, packet detection, and high-level device controller workflows.
"""

from ..protocol import DecodedPacket
from .buffer import SerialByteStreamBuffer
from .cms50f37 import Cms50F37Engine
from .detector import SerialPacketDetector
from .device import SerialDeviceEngine


def make_engine(device, background_reader: bool = False) -> Cms50F37Engine | SerialDeviceEngine:
    """The engine for the protocol the connect probe found: `Cms50F37Engine` for a PO-250 in
    protocol B (T-105, PROTOCOL_B.md), `SerialDeviceEngine` for everything else."""
    if getattr(device, "protocol", "po400") == "cms50f37":
        return Cms50F37Engine(device, background_reader=background_reader)
    return SerialDeviceEngine(device, background_reader=background_reader)


__all__ = [
    "make_engine",
    "SerialByteStreamBuffer",
    "SerialPacketDetector",
    "SerialDeviceEngine",
    "Cms50F37Engine",
    "DecodedPacket",
]
