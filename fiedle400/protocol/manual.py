"""Manual-mode recordings (PROTOCOL.md §3.14, T-042): commands, the 0xD0 header and the subframe decoder.

A PO-400 switched to Manual recording mode keeps one recording, read with its own commands
instead of 0x9C/0x9D. Layouts follow SpO2 Assistant's handlers (SpO2.exe: header parser
0x4e92ac, SpO2 subframe decoder 0x4e9440, pulse 0x4e97ce, download dialog cases 0x4b6c46 /
0x4b75c6) and the capture bum400_20261015_194301.pcap (local archive).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from .checksums import calculate_checksum_7bit
from .models import HEART_RATE_MAX_STORED, SPO2_MAX, Framing, ResponseHeader

HEADER = 0xD0
SPO2_DATA = 0xD3
PULSE_DATA = 0xD2
BLOCK_ACK = 0xD8
HEADER_QUERY = 0xA0
SPO2_REQUEST = 0xA3
PULSE_REQUEST = 0xA2
BLOCK_ACK_REQUEST = 0xA7
DELETE_REQUEST = 0xA1
DELETE_REPLY = 0xD1
SERIES_STOP_FLAG = 0x7F

HEADER_LENGTH = 14
SUBFRAME_LENGTH = 20
ACK_LENGTH = 4
LIVE_FRAME_LENGTH = 6
COMMAND_ACK_LENGTH = 2
SAMPLES_PER_SUBFRAME = 27   # 1 base value + 13 bytes of two deltas each
NO_SPO2 = 0x7F              # invalid / no finger, as SpO2.exe stores it
NO_PULSE = 0xFF

DELTA_NIBBLE_MASK = 0x0F
DELTA_NIBBLE_SHIFT = 4
DELTA_SIGN_BIT = 0x08
DELTA_MAGNITUDE_MASK = 0x07
DELTA_INVALID_MAGNITUDE = 7
YEAR_BASE = 2000
SUBFRAME_MSB_LO_OFFSET = 3
SUBFRAME_MSB_HI_OFFSET = 4
SUBFRAME_BASE_OFFSET = 5
SUBFRAME_DELTA_OFFSET = 6
SUBFRAME_PAYLOAD_LENGTH = 14
SUBFRAME_MSB_GROUP_SIZE = 7

# Frame lengths of everything that can share a report with the manual-mode replies.
_FRAME_LENGTH = {
    HEADER: HEADER_LENGTH,
    SPO2_DATA: SUBFRAME_LENGTH,
    PULSE_DATA: SUBFRAME_LENGTH,
    BLOCK_ACK: ACK_LENGTH,
    DELETE_REPLY: ACK_LENGTH,
    ResponseHeader.LIVE_STREAM: LIVE_FRAME_LENGTH,
    ResponseHeader.COMMAND_ACK: COMMAND_ACK_LENGTH,
}


def _report(*body: int) -> bytes:
    """A raw (unprefixed) command as SpO2 Assistant sends it: body, 7-bit checksum, zero padding."""
    frame = list(body) + [calculate_checksum_7bit(bytes(body))]
    return bytes(frame + [0] * (Framing.REPORT_LENGTH - len(frame)))


def header_query() -> bytes:
    """`A0 00 20`: ask for the manual recording's header (answered by 0xD0)."""
    return _report(HEADER_QUERY, 0x00)


def series_request(opcode: int, start_subframe: int = 0) -> bytes:
    """`A3 00 lo hi` (SpO2) / `A2 00 lo hi` (pulse): send the series from that subframe on."""
    return _report(
        opcode,
        0x00,
        start_subframe & Framing.SEVEN_BIT_MASK,
        (start_subframe >> Framing.SEVEN_BIT_SHIFT) & Framing.SEVEN_BIT_MASK,
    )


def series_end(opcode: int) -> bytes:
    """`A3 7F 00 00` / `A2 7F 00 00`: stop sending that series (also ends the download)."""
    return _report(opcode, SERIES_STOP_FLAG, 0x00, 0x00)


def block_ack(is_spo2: bool) -> bytes:
    """`A7 01 28` after the SpO2 series, `A7 00 27` after the pulse series (answered by 0xD8)."""
    return _report(BLOCK_ACK_REQUEST, 0x01 if is_spo2 else 0x00)


def delete_step(step: int) -> bytes:
    """`A1 00` / `A1 01` / `A1 04`: SpO2.exe's Manual-mode erase (PROTOCOL.md 3.14 G, T-072).

    Static analysis only -- never seen on the wire. Each step is answered by `D1 [step] [status]`;
    SpO2.exe sends the next step after a status-0 reply, and `A1 04` only when a third-series flag
    is set that has no known Manual-mode equivalent (so `clear_memory` never sends it, PROTOCOL.md
    3.14 G "Not confirmed").
    """
    return _report(DELETE_REQUEST, step)


def parse_delete_reply(frame: bytes) -> tuple[int, int] | None:
    """`D1 [step] [status] [chk]` -> `(step, status)`; status 0 means that step is done."""
    if len(frame) < ACK_LENGTH or frame[0] != DELETE_REPLY or not _checksum_ok(frame[:ACK_LENGTH]):
        return None
    return frame[1], frame[2]


def _checksum_ok(frame: bytes) -> bool:
    return calculate_checksum_7bit(frame[:-1]) == frame[-1]


def frames(reports: Iterable[bytes]) -> list[bytes]:
    """Splits device reports into frames, keeping the manual-mode ones with a valid checksum.

    Live-stream (0xEB) and acknowledgement (F0 70) frames and the zero padding are skipped.
    A frame cut off at the end is dropped; `split_frames` returns it instead.
    """
    return split_frames(b"".join(bytes(report) for report in reports))[0]


def split_frames(stream: bytes) -> tuple[list[bytes], bytes]:
    """Like `frames`, for a byte stream read piece by piece: returns the complete manual-mode
    frames and the bytes of a frame cut off at the end, to put in front of the next read
    (T-112: over serial, 64-byte reads often end inside a 20-byte subframe)."""
    out: list[bytes] = []
    i = 0
    while i < len(stream):
        opcode = stream[i]
        frame_length = _FRAME_LENGTH.get(opcode)
        if frame_length is None:
            i += 1
            continue
        frame = stream[i:i + frame_length]
        if len(frame) < frame_length:
            return out, bytes(frame)
        if opcode in (HEADER, SPO2_DATA, PULSE_DATA, BLOCK_ACK, DELETE_REPLY):
            if not _checksum_ok(frame):
                i += 1  # not a frame after all: resync on the next byte (T-113 #12)
                continue
            out.append(frame)
        i += frame_length
    return out, b""


@dataclass
class ManualHeader:
    start: datetime | None
    samples: int          # one per second
    kind: int             # byte 1: 0x00=PR, 0x01=SpO2, 0x04=PI in SpO2.exe (0x00 in captures)


def parse_header(frame: bytes) -> ManualHeader | None:
    """`D0 kind YY MM DD hh mm ss ?? ?? n0 n1 n2 chk`: the sample count is 7-bit little-endian."""
    if len(frame) < HEADER_LENGTH or frame[0] != HEADER or not _checksum_ok(frame[:HEADER_LENGTH]):
        return None
    samples = (
        frame[10]
        | (frame[11] << Framing.SEVEN_BIT_SHIFT)
        | (frame[12] << (Framing.SEVEN_BIT_SHIFT * 2))
    )
    try:
        start = datetime(YEAR_BASE + frame[2], frame[3], frame[4], frame[5], frame[6], frame[7])
    except ValueError:
        start = None
    return ManualHeader(start=start, samples=samples, kind=frame[1])


def subframe_sequence(frame: bytes) -> int:
    return frame[1] | (frame[2] << Framing.SEVEN_BIT_SHIFT)


def decode_subframe(frame: bytes) -> list[int]:
    """Always 27 values, as SpO2.exe decodes them: invalid ones are 0x7F (SpO2) or 0xFF (pulse).

    Wire bytes 5..18 are 7-bit safe; bytes 3..4 carry their bit 7 MSBs (SpO2.exe
    0x4e8ac9..0x4e8b4d): bit (i - 5) of byte 3 restores bit 7 of byte i for i = 5..11, and
    bit (i - 12) of byte 4 restores bit 7 of byte i for i = 12..18. After MSB reassembly,
    byte 5 is the first value (0xFF = all probe-out) and bytes 6..18 each hold two deltas,
    high nibble first, as sign (bit 3) and magnitude (bits 0..2). A negative 7 (nibble 0xF)
    marks an invalid sample, and trailing 0xFF filler bytes keep the rest of the subframe
    invalid.
    """
    is_spo2 = frame[0] == SPO2_DATA
    bad, high = (NO_SPO2, SPO2_MAX) if is_spo2 else (NO_PULSE, HEART_RATE_MAX_STORED)
    msb_lo = frame[SUBFRAME_MSB_LO_OFFSET]
    msb_hi = frame[SUBFRAME_MSB_HI_OFFSET]
    payload = bytearray(frame[SUBFRAME_BASE_OFFSET:SUBFRAME_BASE_OFFSET + SUBFRAME_PAYLOAD_LENGTH])
    for i in range(SUBFRAME_MSB_GROUP_SIZE):
        if msb_lo & (1 << i):
            payload[i] |= Framing.MSB_BIT
        if msb_hi & (1 << i):
            payload[i + SUBFRAME_MSB_GROUP_SIZE] |= Framing.MSB_BIT
    base = payload[0]
    if base <= 0 or base > high:
        base = bad
    if base == bad:
        return [bad] * SAMPLES_PER_SUBFRAME
    values = [base]
    for byte in payload[1:]:
        for nibble in (byte >> DELTA_NIBBLE_SHIFT, byte & DELTA_NIBBLE_MASK):
            magnitude = nibble & DELTA_MAGNITUDE_MASK
            if nibble & DELTA_SIGN_BIT:
                values.append(bad if magnitude == DELTA_INVALID_MAGNITUDE else (values[-1] - magnitude) & 0xFF)
            else:
                values.append((values[-1] + magnitude) & 0xFF)
    return [value if 0 < value <= high else bad for value in values]


def records(spo2: list[int], pulse: list[int], samples: int) -> list[tuple[int | None, int | None]]:
    """(SpO2, pulse) per second; both None where the SpO2 sample is invalid (no finger)."""
    out: list[tuple[int | None, int | None]] = []
    for i in range(samples):
        spo2_value = spo2[i] if i < len(spo2) else NO_SPO2
        pulse_value = pulse[i] if i < len(pulse) else NO_PULSE
        if spo2_value == NO_SPO2:
            out.append((None, None))
        else:
            out.append((spo2_value, None if pulse_value == NO_PULSE else pulse_value))
    return out
