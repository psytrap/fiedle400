"""7-Bit modulo-128 checksums and 7-bit Little-Endian integer unpacking utilities."""

from typing import List, Union


def calculate_checksum_7bit(data: Union[bytes, bytearray, List[int]]) -> int:
    """Calculates 7-bit Modulo-128 sum checksum: (sum(data)) mod 128."""
    return sum(data) & 0x7F


def unpack_7bit_le_28bit(b0: int, b1: int, b2: int, b3: int) -> int:
    """Unpacks four 7-bit Little-Endian bytes into a 28-bit integer (e.g. the 0xEC sample count)."""
    return (b0 & 0x7F) | ((b1 & 0x7F) << 7) | ((b2 & 0x7F) << 14) | ((b3 & 0x7F) << 21)
