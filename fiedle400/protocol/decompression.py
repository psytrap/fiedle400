"""Subframe bitmask unmasking, delta-nibble decompression, and status flag decoding."""

from typing import List, Optional, Tuple, Union, Dict, Any

from .checksums import MSB_BIT
from .models import HEART_RATE_MAX_STORED, ResponseHeader, SPO2_MAX

ED_SUBFRAME_LENGTH = 30
ED_SUBFRAME_PAYLOAD_END = 29
ED_SUBFRAME_DATA_START = 8
ED_SUBFRAME_MASK_BITS = 7
ED_STORED_SUBTYPE = 0x04

STATUS_FLAG_PROBE_OUT = 0x10
STATUS_FLAG_SEARCHING = 0x20
STATUS_FLAG_LOW_PERFUSION = 0x40
STATUS_FLAG_KNOWN_MASK = (
    STATUS_FLAG_PROBE_OUT | STATUS_FLAG_SEARCHING | STATUS_FLAG_LOW_PERFUSION
)

NIBBLE_MASK = 0x0F
NIBBLE_SHIFT = 4
DYNAMIC_BASE_ESCAPE = 0xF0
EOF_TERMINATOR_BYTE = 0xFF
FALLBACK_SPO2_BASE = 98
FALLBACK_HEART_RATE_BASE = 60


def unmask_subframe_msb(chunk: Union[bytes, bytearray]) -> bytearray:
    """Restores Bit 7 (MSB) for payload bytes 8..28 using mask bytes 5 (m0), 6 (m1), and 7 (m2).

    Unmasking formula:
        Bytes 8..14:  B[i] |= ((m0 << (15 - i)) & 0x80) -> Bit (i - 8) of m0
        Bytes 15..21: B[i] |= ((m1 << (22 - i)) & 0x80) -> Bit (i - 15) of m1
        Bytes 22..28: B[i] |= ((m2 << (29 - i)) & 0x80) -> Bit (i - 22) of m2
    """
    if len(chunk) < ED_SUBFRAME_PAYLOAD_END:
        return bytearray()

    m0, m1, m2 = chunk[5], chunk[6], chunk[7]
    unmasked = bytearray(chunk[ED_SUBFRAME_DATA_START:ED_SUBFRAME_PAYLOAD_END])
    for i in range(ED_SUBFRAME_MASK_BITS):
        if (m0 >> i) & 1:
            unmasked[i] |= MSB_BIT
        if (m1 >> i) & 1:
            unmasked[i + ED_SUBFRAME_MASK_BITS] |= MSB_BIT
        if (m2 >> i) & 1:
            unmasked[i + (ED_SUBFRAME_MASK_BITS * 2)] |= MSB_BIT
    return unmasked


def decode_status_flags(flags: int) -> str:
    """Decode PO-400 status/quality flags byte into human-readable string.

    Known flag bits:
        bit 4 (0x10): Probe disconnected / finger out
        bit 5 (0x20): Pulse search / signal invalid
        bit 6 (0x40): Low perfusion index
        0x30 (0x10|0x20): Probe out + searching = "probe-out"
        0x00: Normal / valid reading
    """
    if flags == 0x00:
        return "ok"
    parts = []
    if flags & STATUS_FLAG_PROBE_OUT or (flags & NIBBLE_MASK == NIBBLE_MASK):
        parts.append("probe-out")
    if flags & STATUS_FLAG_SEARCHING:
        parts.append("searching")
    if flags & STATUS_FLAG_LOW_PERFUSION:
        parts.append("low-perfusion")
    unknown = flags & ~STATUS_FLAG_KNOWN_MASK
    if unknown and not (flags & NIBBLE_MASK == NIBBLE_MASK):
        parts.append(f"0x{unknown:02x}")
    return ",".join(parts) if parts else f"0x{flags:02x}"


def _consume_escape_byte(
    unmasked: bytearray,
    position: int,
    base_value: Optional[int],
    pending_split: Optional[int],
) -> Tuple[Optional[int], Optional[int], int, bool]:
    """Resolves split-base continuations and `0xF_` dynamic base / `0xFF 0xFF` terminator escapes.

    Returns `(base_value, pending_split, advance, terminated)`. `advance == 0` means the byte
    at `position` is normal delta-nibble data rather than an escape sequence.
    """
    byte = unmasked[position]

    if pending_split is not None:
        if pending_split == DYNAMIC_BASE_ESCAPE and byte == EOF_TERMINATOR_BYTE:
            return base_value, None, 1, True
        return pending_split | (byte & NIBBLE_MASK), None, 1, False

    if (byte & DYNAMIC_BASE_ESCAPE) != DYNAMIC_BASE_ESCAPE:
        return base_value, None, 0, False

    if position == len(unmasked) - 1:
        return base_value, (byte & NIBBLE_MASK) << NIBBLE_SHIFT, 1, False

    next_byte = unmasked[position + 1]
    if byte == EOF_TERMINATOR_BYTE and next_byte == EOF_TERMINATOR_BYTE:
        return base_value, None, 2, True
    if (next_byte & DYNAMIC_BASE_ESCAPE) == DYNAMIC_BASE_ESCAPE:
        new_base = ((byte & NIBBLE_MASK) << NIBBLE_SHIFT) | (next_byte & NIBBLE_MASK)
        return new_base, None, 2, False

    return base_value, None, 0, False


def _decode_nibble_pair(byte: int, base_value: int, max_value: int) -> List[Optional[int]]:
    """Decompresses one delta-nibble byte into 1 or 2 range-validated samples."""
    high_nibble = (byte >> NIBBLE_SHIFT) & NIBBLE_MASK
    low_nibble = byte & NIBBLE_MASK

    high_sample = base_value - high_nibble
    high_value = high_sample if (0 < high_sample <= max_value) else None
    if low_nibble == NIBBLE_MASK:
        return [high_value]

    low_sample = base_value - low_nibble
    low_value = low_sample if (0 < low_sample <= max_value) else None
    return [high_value, low_value]


def decode_ed_subframes(
    subframes: List[bytes],
    is_spo2: bool = True,
    state: Optional[Dict[str, Any]] = None,
) -> List[Optional[int]]:
    """Decodes delta-compressed samples (one per second, T-075) from a sequence of 30-byte 0xED 0x04 subframes.

    Reversed from SpO2.exe (0x004c4fa7) and verified on PO-400 hardware:
    - Restores Bit 7 for bytes 8..28 via m0 (5), m1 (6), m2 (7).
    - Detects 0xF_ 0xF_ dynamic base value escape: ((B1 & 0x0F) << 4) | (B2 & 0x0F).
    - Supports cross-subframe split-base (when B1 is at byte index 28).
    - Stops on 0xFF 0xFF terminator ("遇到无效包，结束").
    - Decompresses two samples per byte, one second apart (SpO2.exe 0x4e9b49):
        Sample 1 = BaseValue - (B >> 4)
        Sample 2 = BaseValue - (B & 0x0F)  (skipped if Low-Nibble == 0x0F padding)
    - Validates physiological ranges:
        SpO2: 1..100 (out-of-range -> None for probe-out)
        HR:   1..254 (out-of-range -> None for probe-out)
    """
    samples: List[Optional[int]] = []
    base_value: Optional[int] = state.get("base_value") if state else None
    pending_split: Optional[int] = state.get("pending_split") if state else None
    max_value = SPO2_MAX if is_spo2 else HEART_RATE_MAX_STORED
    fallback_base = FALLBACK_SPO2_BASE if is_spo2 else FALLBACK_HEART_RATE_BASE

    for subframe in subframes:
        if (
            len(subframe) < ED_SUBFRAME_LENGTH
            or subframe[0] != ResponseHeader.STORED_DATA
            or subframe[1] != ED_STORED_SUBTYPE
        ):
            continue

        unmasked = unmask_subframe_msb(subframe)
        position = 0
        while position < len(unmasked):
            base_value, pending_split, advance, terminated = _consume_escape_byte(
                unmasked, position, base_value, pending_split
            )
            if terminated:
                if state is not None:
                    state["base_value"] = base_value
                    state["pending_split"] = pending_split
                return samples
            if advance:
                position += advance
                continue

            if base_value is None:
                base_value = fallback_base

            samples.extend(_decode_nibble_pair(unmasked[position], base_value, max_value))
            position += 1

    if state is not None:
        state["base_value"] = base_value
        state["pending_split"] = pending_split

    return samples
