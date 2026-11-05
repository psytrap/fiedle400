"""Export module for Pulsox PO-400 session data.

Supports exporting session records to:
- HTML viewer page (default since T-012: a self-contained chart page, see spo2_viewer.py)
- Contec .SpO2 binary format (compatible with SpO2 Assistant and OSCAR)
- CSV (Comma-Separated Values)
- JSON (JavaScript Object Notation)
"""

import csv
import io
import json
import os
import struct
import warnings
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

# Header length for .SpO2 binary format (0x043C)
SPO2_HEADER_SIZE = 1084

# Magic constants
SPO2_MAGIC = 0x0358  # 856
SPO2_VERSION = 1
SPO2_CHANNEL_FLAG = 1
SPO2_TAG_BLE = b"B\x00L\x00E\x00"

# Sentinel bytes for probe-out / disconnected / invalid data
SPO2_INVALID_SPO2 = 127  # 0x7F
SPO2_INVALID_HEART_RATE = 255    # 0xFF

# Longest between-session gap that is padded with sentinel samples (2 bytes per second).
# A longer one is more likely a wrong device clock than a real pause: it is not padded, one
# probe-out sample marks the break, and a warning says so (T-020).
MAX_GAP_FILL_S = 12 * 3600

# Formats export_records writes; the first is the download default (T-012).
EXPORT_FORMATS = ("html", "spo2", "csv", "json")


def parse_record_datetime(timestamp_value: Any) -> Optional[datetime]:
    """Helper to parse a timestamp from ISO string or datetime object."""
    if isinstance(timestamp_value, datetime):
        return timestamp_value
    if isinstance(timestamp_value, str):
        try:
            return datetime.fromisoformat(timestamp_value)
        except ValueError:
            pass
    return None


def reading_value(raw: Any, high: int) -> Optional[int]:
    """`raw` as an int if it is a number in 1..high (text such as "97.0" too), else None.
    NaN and anything that is not a number are None (T-115 #6)."""
    if raw is None or raw == "" or raw == "None":
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value != value or not 1 <= value <= high:  # NaN or out of range
        return None
    return int(round(value))


def _sample_positions(records: List[Dict[str, Any]]) -> List[int]:
    """File position (second since the first record) of each record.

    A .SpO2 file has one start time and one sample per second, so a pause between
    two stored sessions has to be written as samples too, or every later record
    lands earlier than it happened (T-020). A record whose timestamp is later than
    the next free position is placed at its real time; the skipped seconds stay
    probe-out. Missing, unparsable or non-advancing timestamps just follow the
    previous record by one second, as before. A pause over MAX_GAP_FILL_S is not
    padded: one probe-out second marks it, the records after it follow on, and a
    warning is issued, because the timestamps after it no longer match real time.
    """
    first = parse_record_datetime(records[0].get("timestamp")) if records else None
    positions: List[int] = []
    unpadded = 0  # seconds of over-long pauses left out of the file so far
    warned_earlier = False
    for i, record in enumerate(records):
        position = positions[-1] + 1 if i else 0
        timestamp = parse_record_datetime(record.get("timestamp")) if first is not None and i else None
        if timestamp is not None:
            try:
                real = int((timestamp - first).total_seconds()) - unpadded
            except TypeError:  # naive vs aware datetimes
                real = position
            if real - position > MAX_GAP_FILL_S:
                warnings.warn(
                    f"Pause of {real - position} s before record {i + 1} is longer than "
                    f"{MAX_GAP_FILL_S // 3600} h, which looks like a wrong device clock: it is "
                    "not padded into the .SpO2 file, so timestamps after it are too early "
                    "by that amount. Export the sessions separately to keep their times.",
                    UserWarning,
                    stacklevel=2,
                )
                position += 1  # one probe-out second marks the break
                unpadded += real - position
            else:
                if real < position - 1 and not warned_earlier:
                    # T-115 #3: records out of time order (e.g. sessions joined newest first)
                    # cannot be placed at their real time in a one-start-time file.
                    warned_earlier = True
                    warnings.warn(
                        f"Record {i + 1} is {position - real} s earlier than the record before it: the "
                        ".SpO2 file places it right after that one, so its time in the file is wrong. "
                        "Export the sessions oldest first, or separately.",
                        UserWarning,
                        stacklevel=2,
                    )
                position = max(position, real)
        positions.append(position)
    return positions


def pad_records(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return `records` with one entry per elapsed second, gaps filled with probe-out records.

    Same placement as build_spo2_binary (it uses the same positions), for callers that
    read records by list index and need index == second: the HTML viewer and the
    desaturation detector (T-022). A pause between sessions shows up as probe-out
    records (spo2/heart_rate None, flags "probe-out") instead of being squeezed out.
    A pause over MAX_GAP_FILL_S is not padded and gives a warning, like build_spo2_binary.
    """
    positions = _sample_positions(records)
    if not records or positions[-1] + 1 == len(records):
        return list(records)
    first = parse_record_datetime(records[0].get("timestamp"))
    out: List[Dict[str, Any]] = []
    # Fillers are dated from the last real record before them, so a break left out of the file
    # (over MAX_GAP_FILL_S) does not date the fillers after it too early (T-115 #2).
    anchor_position, anchor_time = 0, first
    for position, record in zip(positions, records):
        while len(out) < position:
            second = len(out)
            out.append({
                "timestamp": (anchor_time + timedelta(seconds=second - anchor_position)).isoformat(),
                "spo2": None,
                "heart_rate": None,
                "flags": "probe-out",
            })
        out.append(record)
        record_time = parse_record_datetime(record.get("timestamp"))
        if record_time is not None:
            anchor_position, anchor_time = position, record_time
    return out


def build_spo2_binary(
    records: List[Dict[str, Any]],
    start_date_time: Optional[datetime] = None,
) -> bytes:
    """Build binary .SpO2 file content from extracted session records.

    Args:
        records: List of session record dictionaries containing 'spo2', 'heart_rate', and 'timestamp'.
        start_date_time: Explicit recording start datetime. If None, derived from records[0] or datetime.now().

    Returns:
        bytes: Complete binary .SpO2 file payload (1084-byte header + N * 2 bytes, where N
            covers the elapsed seconds, gaps between sessions included).
    """
    if start_date_time is None:
        if records and records[0].get("timestamp"):
            start_date_time = parse_record_datetime(records[0]["timestamp"])
        if start_date_time is None:
            start_date_time = datetime.now()

    positions = _sample_positions(records)
    sample_count = positions[-1] + 1 if positions else 0
    header = bytearray(SPO2_HEADER_SIZE)

    # 0x0000: Magic (0x0358 = 856), 0x0004: Version (1)
    struct.pack_into("<II", header, 0x0000, SPO2_MAGIC, SPO2_VERSION)

    # 0x0358: Channel flag (1)
    struct.pack_into("<I", header, 0x0358, SPO2_CHANNEL_FLAG)

    # 0x0360: Protocol tag "BLE\0" (UTF-16LE)
    header[0x0360:0x0366] = SPO2_TAG_BLE

    # 0x0420: Datetime block and total 1 Hz sample count
    struct.pack_into(
        "<7I",
        header,
        0x0420,
        start_date_time.year,
        start_date_time.month,
        start_date_time.day,
        start_date_time.hour,
        start_date_time.minute,
        start_date_time.second,
        sample_count,
    )

    # Payload: 2 bytes per second [SpO2 (uint8), Heart Rate (uint8)]
    # Seconds with no record (a pause between sessions) stay probe-out.
    payload = bytearray([SPO2_INVALID_SPO2, SPO2_INVALID_HEART_RATE] * sample_count)
    for position, record in zip(positions, records):
        spo2 = reading_value(record.get("spo2"), 100)
        heart_rate = reading_value(record.get("heart_rate"), 250)

        # Check for valid physiological ranges
        spo2_valid = spo2 is not None
        heart_rate_valid = heart_rate is not None

        # OSCAR's probe-out check is an AND of both sentinel bytes (T-004,
        # SPO2_FORMAT.md §5.2): it never treats a single channel as probe-out
        # on its own. If either channel is invalid, write the sentinel pair
        # for both -- fiedle400's own output must never produce a record
        # OSCAR would import as a literal (e.g. SpO2 127%) on one channel.
        if spo2_valid and heart_rate_valid:
            spo2_byte = int(spo2)
            heart_rate_byte = int(heart_rate)
        else:
            spo2_byte = SPO2_INVALID_SPO2
            heart_rate_byte = SPO2_INVALID_HEART_RATE

        payload[position * 2] = spo2_byte
        payload[position * 2 + 1] = heart_rate_byte

    return bytes(header + payload)


def export_records(
    records: List[Dict[str, Any]],
    output_filename: Optional[str] = None,
    format: str = "spo2",
    output_directory: Optional[str] = None,
) -> str:
    """Save extracted records into the requested file format (.html, .spo2, .csv, or .json).

    Args:
        records: List of record dictionaries.
        output_filename: Target path or filename. If omitted, a timestamped name is generated.
        format: Target format ('html', 'spo2', 'csv', or 'json'). Ignored if output_filename has a recognized extension.
        output_directory: Directory for the generated name. Ignored when output_filename is given;
            omitted means the current directory, preserving the plain-CLI behaviour.

    Returns:
        str: Absolute path of the saved output file.
    """
    clean_format = format.lower().lstrip(".")

    # Auto-detect format from output_filename extension if supplied
    if output_filename:
        _, extension = os.path.splitext(output_filename)
        extension_clean = extension.lower().lstrip(".")
        if extension_clean in EXPORT_FORMATS:
            clean_format = extension_clean

    if not output_filename:
        timestamp_text = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_filename = f"fiedle400_all_sessions_{timestamp_text}.{clean_format}"
        if output_directory:
            output_filename = os.path.join(output_directory, output_filename)

    if clean_format not in EXPORT_FORMATS:  # before any directory is made (T-115 #8)
        raise ValueError(f"Unsupported export format '{clean_format}'. Supported: {', '.join(EXPORT_FORMATS)}.")
    output_path = os.path.abspath(output_filename)

    # Build the whole content first: an error then leaves an existing file as it was, not
    # emptied (T-115 #5).
    if clean_format == "html":
        from fiedle400 import spo2_viewer  # imports this module, so not at the top
        content = spo2_viewer.build_viewer_html(records).encode("utf-8")
    elif clean_format == "spo2":
        content = build_spo2_binary(records)
    elif clean_format == "csv":
        text = io.StringIO(newline="")
        writer = csv.DictWriter(
            text,
            fieldnames=["session_id", "user_id", "block_id", "sequence", "timestamp", "spo2", "heart_rate", "flags"],
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(records)
        content = text.getvalue().encode("utf-8")
    else:
        content = json.dumps(records, indent=2).encode("utf-8")

    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    with open(output_path, "wb") as output_file:
        output_file.write(content)

    return output_path
