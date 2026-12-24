"""Readers for recordings already on disk: .spo2, .csv and .json (T-013).

Standard library only, so `fiedle400 view` works in the zero-dependency binary.
Every reader returns records in the shape the download produces and the HTML
viewer takes: {"timestamp": ISO string, "spo2": int or None,
"heart_rate": int or None, "flags": "probe-out" or None}, one per second.
A value outside the valid range (SpO2 1-100 %, pulse 1-250 bpm) becomes None;
a second with neither value is marked probe-out.
"""

import csv
import glob
import json
import os
import struct
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from fiedle400.export import (
    SPO2_HEADER_SIZE,
    SPO2_MAGIC,
    SPO2_OFFSET_DATETIME,
    SPO2_OFFSET_MAGIC,
    format_elapsed_timestamp,
    parse_elapsed_seconds,
    parse_record_datetime,
    reading_value,
)
from fiedle400.protocol.models import HEART_RATE_MAX, SPO2_MAX

RECORDING_EXTENSIONS = (".spo2", ".csv", ".json")


_value = reading_value  # shared with the .SpO2 writer (T-115 #6)


def _record_from_text(timestamp_text: str, spo2: Optional[int], heart_rate: Optional[int]) -> Dict[str, Any]:
    return {
        "timestamp": timestamp_text,
        "spo2": spo2,
        "heart_rate": heart_rate,
        "flags": "probe-out" if spo2 is None and heart_rate is None else None,
    }


def _record(timestamp: datetime, spo2: Optional[int], heart_rate: Optional[int]) -> Dict[str, Any]:
    return _record_from_text(timestamp.isoformat(), spo2, heart_rate)


def read_spo2_file(filepath: str) -> Tuple[Optional[datetime], List[Dict[str, Any]]]:
    """Parse a Contec .SpO2 binary file (SPO2_FORMAT.md) into start time and records.

    Clockless recordings (e.g. PO-250 / CMS50D+ saved by SpO2 Assistant or fiedle400) store
    (0, 0, 0) for year/month/day; those return start_date_time=None and elapsed HH:MM:SS timestamps.
    """
    with open(filepath, "rb") as spo2_file:
        data = spo2_file.read()
    if len(data) < SPO2_HEADER_SIZE:
        raise ValueError(f"File too small ({len(data)} bytes, expected >= {SPO2_HEADER_SIZE})")
    magic = struct.unpack_from("<I", data, SPO2_OFFSET_MAGIC)[0]
    if magic != SPO2_MAGIC:
        raise ValueError(f"Invalid .SpO2 magic number: 0x{magic:08X} (expected 0x{SPO2_MAGIC:08X})")
    year, month, day, hour, minute, second, count = struct.unpack_from("<7I", data, SPO2_OFFSET_DATETIME)
    payload = data[SPO2_HEADER_SIZE:]
    sample_count = min(count, len(payload) // 2)
    if (year, month, day) == (0, 0, 0):
        if not (hour < 24 and minute < 60 and second < 60):
            raise ValueError(f"Invalid start time in the .SpO2 header: {year}-{month}-{day} {hour}:{minute}:{second}")
        base_elapsed = hour * 3600 + minute * 60 + second
        records = [
            _record_from_text(
                format_elapsed_timestamp(base_elapsed + i),
                _value(payload[2 * i], SPO2_MAX),
                _value(payload[2 * i + 1], HEART_RATE_MAX),
            )
            for i in range(sample_count)
        ]
        return None, records
    try:
        start_date_time = datetime(year, month, day, hour, minute, second)
    except ValueError:
        raise ValueError(f"Invalid start time in the .SpO2 header: {year}-{month}-{day} {hour}:{minute}:{second}")
    records = [
        _record(
            start_date_time + timedelta(seconds=i),
            _value(payload[2 * i], SPO2_MAX),
            _value(payload[2 * i + 1], HEART_RATE_MAX),
        )
        for i in range(sample_count)
    ]
    return start_date_time, records


def _from_rows(rows: List[Dict[str, Any]], filepath: str) -> Tuple[Optional[datetime], List[Dict[str, Any]]]:
    """Records from dict rows (CSV or JSON). A row without a usable timestamp follows
    the previous one by a second; the first row must have one, since the viewer's
    time axis would otherwise be invented. Supports both ISO datetimes and elapsed HH:MM:SS."""
    records: List[Dict[str, Any]] = []
    previous_datetime: Optional[datetime] = None
    previous_elapsed: Optional[int] = None
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f"Unexpected record {row!r} in {filepath}")
        raw_timestamp = row.get("timestamp") or row.get("time")
        heart_rate_raw = row.get("heart_rate")
        if heart_rate_raw in (None, ""):
            heart_rate_raw = row.get("pulse", row.get("pr"))
        spo2 = _value(row.get("spo2"), SPO2_MAX)
        heart_rate = _value(heart_rate_raw, HEART_RATE_MAX)
        if previous_elapsed is not None:
            elapsed_seconds = parse_elapsed_seconds(raw_timestamp)
            if elapsed_seconds is None:
                elapsed_seconds = previous_elapsed + 1
            previous_elapsed = elapsed_seconds
            records.append(_record_from_text(format_elapsed_timestamp(elapsed_seconds), spo2, heart_rate))
            continue
        timestamp = parse_record_datetime(raw_timestamp)
        if timestamp is None:
            if previous_datetime is None:
                elapsed_seconds = parse_elapsed_seconds(raw_timestamp)
                if elapsed_seconds is None:
                    raise ValueError(f"The first record in {filepath} has no timestamp")
                previous_elapsed = elapsed_seconds
                records.append(_record_from_text(format_elapsed_timestamp(elapsed_seconds), spo2, heart_rate))
                continue
            timestamp = previous_datetime + timedelta(seconds=1)
        previous_datetime = timestamp
        records.append(_record(timestamp, spo2, heart_rate))
    if not records:
        raise ValueError(f"{filepath} contains no records")
    if previous_elapsed is not None:
        return None, records
    return parse_record_datetime(records[0]["timestamp"]), records


def read_csv_file(filepath: str) -> Tuple[Optional[datetime], List[Dict[str, Any]]]:
    """Parse a fiedle400 CSV export (columns timestamp, spo2, heart_rate, ...)."""
    # utf-8-sig: Excel's "CSV UTF-8" starts with a byte-order mark (T-115 #4).
    with open(filepath, "r", encoding="utf-8-sig", newline="") as csv_file:
        return _from_rows(list(csv.DictReader(csv_file)), filepath)


def read_json_file(filepath: str) -> Tuple[Optional[datetime], List[Dict[str, Any]]]:
    """Parse a fiedle400 JSON export (a list of records, or {"samples": [...]})."""
    with open(filepath, "r", encoding="utf-8") as json_file:
        data = json.load(json_file)
    rows = data.get("samples") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError(f"Unexpected JSON format in {filepath}")
    return _from_rows(rows, filepath)


def load_session_file(filepath: str) -> Tuple[Optional[datetime], List[Dict[str, Any]]]:
    """Load a recording from a .spo2, .csv or .json file (chosen by extension)."""
    if not os.path.isfile(filepath):
        raise FileNotFoundError(f"File not found: {filepath}")
    extension = os.path.splitext(filepath)[1].lower()
    if extension == ".csv":
        return read_csv_file(filepath)
    if extension == ".json":
        return read_json_file(filepath)
    if extension in (".spo2", ""):
        return read_spo2_file(filepath)
    raise ValueError(f"Unsupported file format '{extension}' for {filepath} (use .spo2, .csv or .json)")


def find_latest_session_file(search_directory: str = ".") -> Optional[str]:
    """The most recently modified .spo2/.csv/.json file in `search_directory`, or None."""
    candidates = {
        os.path.abspath(candidate_path)
        for candidate_path in glob.glob(os.path.join(search_directory, "*"))
        if os.path.isfile(candidate_path) and os.path.splitext(candidate_path)[1].lower() in RECORDING_EXTENSIONS
    }
    if not candidates:
        return None
    return max(candidates, key=os.path.getmtime)
