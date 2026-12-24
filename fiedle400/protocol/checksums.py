"""7-Bit modulo-128 checksums and 7-bit Little-Endian integer unpacking utilities."""

from typing import List, Union

SEVEN_BIT_MASK = 0x7F
SEVEN_BIT_SHIFT = 7
MSB_BIT = 0x80


def calculate_checksum_7bit(data: Union[bytes, bytearray, List[int]]) -> int:
    """Calculates 7-bit Modulo-128 sum checksum: (sum(data)) mod 128."""
    return sum(data) & SEVEN_BIT_MASK


def unpack_7bit_le_28bit(b0: int, b1: int, b2: int, b3: int) -> int:
    """Unpacks four 7-bit Little-Endian bytes into a 28-bit integer (e.g. the 0xEC sample count)."""
    return (
        (b0 & SEVEN_BIT_MASK)
        | ((b1 & SEVEN_BIT_MASK) << SEVEN_BIT_SHIFT)
        | ((b2 & SEVEN_BIT_MASK) << (SEVEN_BIT_SHIFT * 2))
        | ((b3 & SEVEN_BIT_MASK) << (SEVEN_BIT_SHIFT * 3))
    )
