"""Subframe bitmask unmasking, delta-nibble decompression, and status flag decoding."""

from typing import Any

from .models import (
    HEART_RATE_MAX_STORED,
    SPO2_MAX,
    Decompression,
    Framing,
    ResponseHeader,
)

STATUS_FLAG_PROBE_OUT = 0x10
STATUS_FLAG_SEARCHING = 0x20
STATUS_FLAG_LOW_PERFUSION = 0x40
STATUS_FLAG_KNOWN_MASK = (
    STATUS_FLAG_PROBE_OUT | STATUS_FLAG_SEARCHING | STATUS_FLAG_LOW_PERFUSION
)

FALLBACK_SPO2_BASE = 98
FALLBACK_HEART_RATE_BASE = 60


def unmask_subframe_msb(chunk: bytes | bytearray) -> bytearray:
    """Restores Bit 7 (MSB) for payload bytes 8..28 using mask bytes 5 (m0), 6 (m1), and 7 (m2).

    Unmasking formula:
        Bytes 8..14:  B[i] |= ((m0 << (15 - i)) & 0x80) -> Bit (i - 8) of m0
        Bytes 15..21: B[i] |= ((m1 << (22 - i)) & 0x80) -> Bit (i - 15) of m1
        Bytes 22..28: B[i] |= ((m2 << (29 - i)) & 0x80) -> Bit (i - 22) of m2
    """
    if len(chunk) < Decompression.ED_SUBFRAME_PAYLOAD_END:
        return bytearray()

    m0, m1, m2 = chunk[5], chunk[6], chunk[7]
    unmasked = bytearray(chunk[Decompression.ED_SUBFRAME_DATA_START:Decompression.ED_SUBFRAME_PAYLOAD_END])
    for i in range(Decompression.ED_SUBFRAME_MASK_BITS):
        if (m0 >> i) & 1:
            unmasked[i] |= Framing.MSB_BIT
        if (m1 >> i) & 1:
            unmasked[i + Decompression.ED_SUBFRAME_MASK_BITS] |= Framing.MSB_BIT
        if (m2 >> i) & 1:
            unmasked[i + (Decompression.ED_SUBFRAME_MASK_BITS * 2)] |= Framing.MSB_BIT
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
    if flags & STATUS_FLAG_PROBE_OUT or (flags & Decompression.NIBBLE_MASK == Decompression.NIBBLE_MASK):
        parts.append("probe-out")
    if flags & STATUS_FLAG_SEARCHING:
        parts.append("searching")
    if flags & STATUS_FLAG_LOW_PERFUSION:
        parts.append("low-perfusion")
    unknown = flags & ~STATUS_FLAG_KNOWN_MASK
    if unknown and not (flags & Decompression.NIBBLE_MASK == Decompression.NIBBLE_MASK):
        parts.append(f"0x{unknown:02x}")
    return ",".join(parts) if parts else f"0x{flags:02x}"


def _consume_escape_byte(
    unmasked: bytearray,
    position: int,
    base_value: int | None,
    pending_split: int | None,
) -> tuple[int | None, int | None, int, bool]:
    """Resolves split-base continuations and `0xF_` dynamic base / `0xFF 0xFF` terminator escapes.

    Returns `(base_value, pending_split, advance, terminated)`. `advance == 0` means the byte
    at `position` is normal delta-nibble data rather than an escape sequence.
    """
    byte = unmasked[position]

    if pending_split is not None:
        if pending_split == Decompression.DYNAMIC_BASE_ESCAPE and byte == Decompression.EOF_TERMINATOR_BYTE:
            return base_value, None, 1, True
        return pending_split | (byte & Decompression.NIBBLE_MASK), None, 1, False

    if (byte & Decompression.DYNAMIC_BASE_ESCAPE) != Decompression.DYNAMIC_BASE_ESCAPE:
        return base_value, None, 0, False

    if position == len(unmasked) - 1:
        return base_value, (byte & Decompression.NIBBLE_MASK) << Decompression.NIBBLE_SHIFT, 1, False

    next_byte = unmasked[position + 1]
    if byte == Decompression.EOF_TERMINATOR_BYTE and next_byte == Decompression.EOF_TERMINATOR_BYTE:
        return base_value, None, 2, True
    if (next_byte & Decompression.DYNAMIC_BASE_ESCAPE) == Decompression.DYNAMIC_BASE_ESCAPE:
        new_base = ((byte & Decompression.NIBBLE_MASK) << Decompression.NIBBLE_SHIFT) | (next_byte & Decompression.NIBBLE_MASK)
        return new_base, None, 2, False

    return base_value, None, 0, False


def _decode_nibble_pair(byte: int, base_value: int, max_value: int) -> list[int | None]:
    """Decompresses one delta-nibble byte into 1 or 2 range-validated samples."""
    high_nibble = (byte >> Decompression.NIBBLE_SHIFT) & Decompression.NIBBLE_MASK
    low_nibble = byte & Decompression.NIBBLE_MASK

    high_sample = base_value - high_nibble
    high_value = high_sample if (0 < high_sample <= max_value) else None
    if low_nibble == Decompression.NIBBLE_MASK:
        return [high_value]

    low_sample = base_value - low_nibble
    low_value = low_sample if (0 < low_sample <= max_value) else None
    return [high_value, low_value]


def decode_ed_subframes(
    subframes: list[bytes],
    is_spo2: bool = True,
    state: dict[str, Any] | None = None,
) -> list[int | None]:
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
    samples: list[int | None] = []
    base_value: int | None = state.get("base_value") if state else None
    pending_split: int | None = state.get("pending_split") if state else None
    max_value = SPO2_MAX if is_spo2 else HEART_RATE_MAX_STORED
    fallback_base = FALLBACK_SPO2_BASE if is_spo2 else FALLBACK_HEART_RATE_BASE

    for subframe in subframes:
        if (
            len(subframe) < Decompression.ED_SUBFRAME_LENGTH
            or subframe[0] != ResponseHeader.STORED_DATA
            or subframe[1] != Decompression.ED_STORED_SUBTYPE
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
