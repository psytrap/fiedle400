"""Export module for Pulsox PO-400 session data.

Supports exporting session records to:
- HTML viewer page (default since T-012: a self-contained chart page, see fiedle400/viewer/)
- Contec .SpO2 binary format (compatible with SpO2 Assistant and OSCAR)
- CSV (Comma-Separated Values)
- JSON (JavaScript Object Notation)
"""

import csv
import io
import json
import os
import re
import struct
import warnings
from datetime import datetime, timedelta
from typing import Any

from .protocol.models import HEART_RATE_MAX, SPO2_MAX, SPO2_MIN_STORED

# Header length and field offsets for .SpO2 binary format (0x043C)
SPO2_HEADER_SIZE = 1084
SPO2_OFFSET_MAGIC = 0x0000
SPO2_OFFSET_CHANNEL_FLAG = 0x0358
SPO2_OFFSET_PROTOCOL_TAG = 0x0360
SPO2_OFFSET_DATETIME = 0x0420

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

# Upper bound for appending _1, _2, ... when avoiding filename collisions
DEFAULT_FILENAME_COLLISION_LIMIT = 10000

# Formats export_records writes; the first is the download default (T-012).
EXPORT_FORMATS = ("html", "spo2", "csv", "json")

_ELAPSED_TIMESTAMP_RE = re.compile(r"^(\d{2,}):([0-5]\d):([0-5]\d)$")
_UNSAFE_FILENAME_CHARS_RE = re.compile(r'[\\/:*?"<>|\s]+')


def sanitize_filename_prefix(device_id: str | None) -> str:
    """Return a filesystem-safe filename prefix for `device_id`, or 'fiedle400' if empty."""
    if not isinstance(device_id, str):
        return "fiedle400"
    cleaned = _UNSAFE_FILENAME_CHARS_RE.sub("_", device_id.strip()).strip("_ .")
    return cleaned or "fiedle400"


def format_elapsed_timestamp(total_seconds: int) -> str:
    """Format an unclocked elapsed offset in seconds as HH:MM:SS (e.g., 00:00:00)."""
    clamped = max(0, int(total_seconds))
    hours = clamped // 3600
    minutes = (clamped % 3600) // 60
    seconds = clamped % 60
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def parse_elapsed_seconds(timestamp_value: Any) -> int | None:
    """Parse an unclocked elapsed HH:MM:SS timestamp into total seconds, or None."""
    if not isinstance(timestamp_value, str):
        return None
    match = _ELAPSED_TIMESTAMP_RE.match(timestamp_value.strip())
    if not match:
        return None
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds)


def parse_record_datetime(timestamp_value: Any) -> datetime | None:
    """Helper to parse a timestamp from ISO string or datetime object."""
    if isinstance(timestamp_value, datetime):
        return timestamp_value
    if isinstance(timestamp_value, str):
        try:
            return datetime.fromisoformat(timestamp_value)
        except ValueError:
            pass
    return None


def reading_value(raw: Any, high: int) -> int | None:
    """`raw` as an int if it is a number in 1..high (text such as "97.0" too), else None.
    NaN and anything that is not a number are None (T-115 #6)."""
    if raw is None or raw == "" or raw == "None":
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value != value or not SPO2_MIN_STORED <= value <= high:  # NaN or out of range
        return None
    return int(round(value))


def _sample_positions(records: list[dict[str, Any]]) -> list[int]:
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
    first_datetime = parse_record_datetime(records[0].get("timestamp")) if records else None
    first_elapsed = (
        parse_elapsed_seconds(records[0].get("timestamp"))
        if (records and first_datetime is None)
        else None
    )
    positions: list[int] = []
    unpadded = 0  # seconds of over-long pauses left out of the file so far
    warned_earlier = False
    for i, record in enumerate(records):
        position = positions[-1] + 1 if i else 0
        real: int | None = None
        if first_datetime is not None and i:
            timestamp = parse_record_datetime(record.get("timestamp"))
            if timestamp is not None:
                try:
                    real = int((timestamp - first_datetime).total_seconds()) - unpadded
                except TypeError:  # naive vs aware datetimes
                    real = position
        elif first_elapsed is not None and i:
            record_elapsed = parse_elapsed_seconds(record.get("timestamp"))
            if record_elapsed is not None:
                real = (record_elapsed - first_elapsed) - unpadded
        if real is not None:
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


def pad_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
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
    first_datetime = parse_record_datetime(records[0].get("timestamp"))
    first_elapsed = parse_elapsed_seconds(records[0].get("timestamp")) if first_datetime is None else None
    out: list[dict[str, Any]] = []
    # Fillers are dated from the last real record before them, so a break left out of the file
    # (over MAX_GAP_FILL_S) does not date the fillers after it too early (T-115 #2).
    if first_datetime is not None:
        anchor_position, anchor_time = 0, first_datetime
        for position, record in zip(positions, records, strict=True):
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
    anchor_position, anchor_elapsed = 0, first_elapsed if first_elapsed is not None else 0
    for position, record in zip(positions, records, strict=True):
        while len(out) < position:
            second = len(out)
            out.append({
                "timestamp": format_elapsed_timestamp(anchor_elapsed + (second - anchor_position)),
                "spo2": None,
                "heart_rate": None,
                "flags": "probe-out",
            })
        out.append(record)
        record_elapsed = parse_elapsed_seconds(record.get("timestamp"))
        if record_elapsed is not None:
            anchor_position, anchor_elapsed = position, record_elapsed
    return out


def _resolve_spo2_start_fields(
    records: list[dict[str, Any]],
    start_date_time: datetime | None,
) -> tuple[int, int, int, int, int, int]:
    """Return the 6 header datetime uint32s (year, month, day, hour, minute, second).

    Clockless recordings (e.g. PO-250) store (0, 0, 0) for year/month/day to match
    SpO2.exe / OSCAR.
    """
    elapsed_start: int | None = None
    if start_date_time is None:
        if records and records[0].get("timestamp"):
            start_date_time = parse_record_datetime(records[0]["timestamp"])
            if start_date_time is None:
                elapsed_start = parse_elapsed_seconds(records[0]["timestamp"])
        if start_date_time is None and elapsed_start is None:
            start_date_time = datetime.now()

    if start_date_time is not None:
        return (
            start_date_time.year,
            start_date_time.month,
            start_date_time.day,
            start_date_time.hour,
            start_date_time.minute,
            start_date_time.second,
        )
    assert elapsed_start is not None
    return (
        0,
        0,
        0,
        (elapsed_start // 3600) % 24,
        (elapsed_start % 3600) // 60,
        elapsed_start % 60,
    )


def _pack_spo2_payload(
    records: list[dict[str, Any]],
    positions: list[int],
    sample_count: int,
) -> bytearray:
    """Pack 1 Hz [SpO2, Heart Rate] payload bytes with synchronized sentinel pairs."""
    # Seconds with no record (a pause between sessions) stay probe-out.
    payload = bytearray([SPO2_INVALID_SPO2, SPO2_INVALID_HEART_RATE] * sample_count)
    for position, record in zip(positions, records, strict=True):
        spo2 = reading_value(record.get("spo2"), SPO2_MAX)
        heart_rate = reading_value(record.get("heart_rate"), HEART_RATE_MAX)

        # OSCAR's probe-out check is an AND of both sentinel bytes (T-004,
        # SPO2_FORMAT.md §5.2): it never treats a single channel as probe-out
        # on its own. If either channel is invalid, write the sentinel pair
        # for both -- fiedle400's own output must never produce a record
        # OSCAR would import as a literal (e.g. SpO2 127%) on one channel.
        if spo2 is not None and heart_rate is not None:
            payload[position * 2] = int(spo2)
            payload[position * 2 + 1] = int(heart_rate)
        else:
            payload[position * 2] = SPO2_INVALID_SPO2
            payload[position * 2 + 1] = SPO2_INVALID_HEART_RATE

    return payload


def build_spo2_binary(
    records: list[dict[str, Any]],
    start_date_time: datetime | None = None,
) -> bytes:
    """Build binary .SpO2 file content from extracted session records.

    Args:
        records: List of session record dictionaries containing 'spo2', 'heart_rate', and 'timestamp'.
        start_date_time: Explicit recording start datetime. If None, derived from records[0] or datetime.now().

    Returns:
        bytes: Complete binary .SpO2 file payload (1084-byte header + N * 2 bytes, where N
            covers the elapsed seconds, gaps between sessions included).
    """
    header_fields = _resolve_spo2_start_fields(records, start_date_time)
    positions = _sample_positions(records)
    sample_count = positions[-1] + 1 if positions else 0
    header = bytearray(SPO2_HEADER_SIZE)

    # 0x0000: Magic (0x0358 = 856), 0x0004: Version (1)
    struct.pack_into("<II", header, SPO2_OFFSET_MAGIC, SPO2_MAGIC, SPO2_VERSION)

    # 0x0358: Channel flag (1)
    struct.pack_into("<I", header, SPO2_OFFSET_CHANNEL_FLAG, SPO2_CHANNEL_FLAG)

    # 0x0360: Protocol tag "BLE\0" (UTF-16LE)
    header[SPO2_OFFSET_PROTOCOL_TAG:SPO2_OFFSET_PROTOCOL_TAG + len(SPO2_TAG_BLE)] = SPO2_TAG_BLE

    # 0x0420: Datetime block and total 1 Hz sample count.
    struct.pack_into("<7I", header, SPO2_OFFSET_DATETIME, *header_fields, sample_count)

    payload = _pack_spo2_payload(records, positions, sample_count)
    return bytes(header + payload)


def generate_iso_filename(
    selected_sessions: list[Any],
    extension: str = "spo2",
    device_id: str | None = None,
) -> str:
    """Generates a uniform filename with ISO start and end datetimes.

    Format (clocked sessions): {prefix}_{start_iso}_{end_iso}.{ext}
    Format (clockless sessions, e.g. PO-250): {prefix}_download_{now_iso}.{ext}
    Exports with a non-empty `device_id` use the sanitized Device ID as prefix;
    empty or None IDs fall back to 'fiedle400'.
    """
    clean_extension = extension.lower().lstrip(".")
    prefix = sanitize_filename_prefix(device_id)
    valid_starts = [session.timestamp for session in selected_sessions if session.timestamp]
    if not valid_starts:
        download_iso = datetime.now().strftime("%Y-%m-%dT%H%M%S")
        return f"{prefix}_download_{download_iso}.{clean_extension}"

    start_date_time = min(valid_starts)
    valid_ends = [
        (session.timestamp + timedelta(seconds=session.duration_seconds))
        for session in selected_sessions if session.timestamp
    ]
    end_date_time = max(valid_ends)
    start_iso = start_date_time.strftime("%Y-%m-%dT%H%M%S")
    end_iso = end_date_time.strftime("%Y-%m-%dT%H%M%S")
    return f"{prefix}_{start_iso}_{end_iso}.{clean_extension}"


def default_filename_for_records(
    records: list[dict[str, Any]],
    extension: str = "html",
    device_id: str | None = None,
) -> str:
    """Generate a default export filename directly from downloaded records.

    Clocked records: {prefix}_{first_iso}_{last_iso}.{ext}
    Clockless records (e.g. PO-250 elapsed HH:MM:SS): {prefix}_download_{now_iso}.{ext}
    """
    clean_extension = extension.lower().lstrip(".")
    prefix = sanitize_filename_prefix(device_id)
    timestamps = [
        parsed
        for record in records
        if (parsed := parse_record_datetime(record.get("timestamp"))) is not None
    ]
    if not timestamps:
        download_iso = datetime.now().strftime("%Y-%m-%dT%H%M%S")
        return f"{prefix}_download_{download_iso}.{clean_extension}"
    start_iso = min(timestamps).strftime("%Y-%m-%dT%H%M%S")
    end_iso = max(timestamps).strftime("%Y-%m-%dT%H%M%S")
    return f"{prefix}_{start_iso}_{end_iso}.{clean_extension}"


def get_next_available_filename(filepath: str, max_attempts: int = DEFAULT_FILENAME_COLLISION_LIMIT) -> str:
    """Generate next available filename by appending a counter suffix (_1, _2, etc.) that does not yet exist on disk."""
    if not os.path.exists(filepath):
        return filepath
    base, extension = os.path.splitext(filepath)
    if re.search(r"_\d{8}_\d{6}$", base):
        # Do not treat the HHMMSS part of a YYYYMMDD_HHMMSS timestamp as a collision counter.
        prefix = base
        index = 1
    else:
        match = re.search(r"^(.*)_(\d+)$", base)
        if match:
            prefix = match.group(1)
            index = int(match.group(2)) + 1
        else:
            prefix = base
            index = 1

    for _ in range(max_attempts):
        candidate = f"{prefix}_{index}{extension}"
        if not os.path.exists(candidate):
            return candidate
        index += 1

    return f"{prefix}_{index}{extension}"


def export_records(
    records: list[dict[str, Any]],
    output_filename: str | None = None,
    format: str = "spo2",
    output_directory: str | None = None,
    device_id: str | None = None,
    event_parameters: dict[str, int] | None = None,
) -> str:
    """Save extracted records into the requested file format (.html, .spo2, .csv, or .json).

    Args:
        records: List of record dictionaries.
        output_filename: Target path or filename. If omitted, a timestamped name is generated.
        format: Target format ('html', 'spo2', 'csv', or 'json'). Ignored if output_filename has a recognized extension.
        output_directory: Directory for the generated name. Ignored when output_filename is given;
            omitted means the current directory, preserving the plain-CLI behaviour.
        device_id: Optional Device ID label to embed in HTML viewer output and default filenames.
        event_parameters: Optional event-detection parameters to embed in HTML viewer output.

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
        prefix = sanitize_filename_prefix(device_id)
        candidate = f"{prefix}_all_sessions_{timestamp_text}.{clean_format}"
        if output_directory:
            candidate = os.path.join(output_directory, candidate)
        output_filename = get_next_available_filename(os.path.abspath(candidate))

    if clean_format not in EXPORT_FORMATS:  # before any directory is made (T-115 #8)
        raise ValueError(f"Unsupported export format '{clean_format}'. Supported: {', '.join(EXPORT_FORMATS)}.")
    output_path = os.path.abspath(output_filename)

    # Build the whole content first: an error then leaves an existing file as it was, not
    # emptied (T-115 #5).
    if clean_format == "html":
        # spo2_viewer imports this module, so import lazily here.
        from fiedle400.viewer import spo2_viewer
        content = spo2_viewer.build_viewer_html(
            records,
            device_id=device_id,
            event_parameters=event_parameters,
        ).encode("utf-8")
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
