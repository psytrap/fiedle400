#!/usr/bin/env python3
"""Generate a deterministic 10-hour synthetic recording for SpO2 Assistant validation.

Usage:
    python3 scripts/make_spo2_assistant_check.py [OUTDIR]

Default OUTDIR is ``output/spo2-assistant-check``.

Exports through ``fiedle400.export.export_records``:
- ``spo2_assistant_check.spo2`` (Contec binary .SpO2 for Windows SpO2 Assistant)
- ``spo2_assistant_check.html`` (fiedle400 interactive HTML viewer)
- ``expected_summary.json`` (expected event triggers and report metrics)

Verifies exact 1 Hz round-trip parity via ``fiedle400.recording.read_spo2_file`` and
asserts expected SpO2, severe (<88%), pulse-rate, and probe-out counts before returning.
"""

import json
import os
import sys
from datetime import datetime, timedelta
from typing import Any

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from fiedle400.desaturation import (  # noqa: E402
    CRITERIA,
    detect_events,
    detect_pulse_events,
    summarize,
    summarize_pulse,
)
from fiedle400.export import export_records  # noqa: E402
from fiedle400.recording import read_spo2_file  # noqa: E402

DURATION_SECONDS = 10 * 3600  # 36,000 samples at 1 Hz
START = datetime(2026, 10, 21, 22, 0, 0)
BASELINE_SPO2 = 97
BASELINE_HR = 72
DEFAULT_OUTDIR = os.path.join("output", "spo2-assistant-check")


def _ramp(start: int, end: int, duration: int) -> list[int]:
    """Return ``duration`` integer samples ramping linearly from ``start`` to ``end``."""
    delta = end - start
    sign = 1 if delta >= 0 else -1
    return [start + sign * -(-abs(delta) * k // duration) for k in range(1, duration + 1)]


def _set_segment(series: list[int | None], start_idx: int, values: list[int | None]) -> int:
    """Write ``values`` into ``series`` starting at ``start_idx``; return end index."""
    end_idx = start_idx + len(values)
    series[start_idx:end_idx] = values
    return end_idx


def build_records() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Construct the 10-hour synthetic 1 Hz recording and scenario metadata."""
    spo2: list[int | None] = [BASELINE_SPO2] * DURATION_SECONDS
    hr: list[int | None] = [BASELINE_HR] * DURATION_SECONDS
    scenarios: list[dict[str, Any]] = []

    # 1. Mild desaturation event at +1h: 97% -> 92% (-5% over 18 s), recover +1%/s.
    t1 = 1 * 3600
    pos = _set_segment(spo2, t1 + 1, _ramp(97, 92, 18))
    end = _set_segment(spo2, pos, _ramp(92, 97, 5))
    scenarios.append({
        "name": "Mild desaturation",
        "channel": "spo2",
        "offset_s": t1,
        "end_s": end,
        "expected": "event (mild, >=88%)",
        "detail": "97% -> 92% (-5% over 18 s)",
    })

    # 2. Severe desaturation event (<88%) at +3h: 97% -> 84% (-13% over 30 s), hold 84% for 25 s.
    t2 = 3 * 3600
    pos = _set_segment(spo2, t2 + 1, _ramp(97, 84, 30))
    pos = _set_segment(spo2, pos, [84] * 25)
    end = _set_segment(spo2, pos, _ramp(84, 97, 13))
    scenarios.append({
        "name": "Severe desaturation (<88%)",
        "channel": "spo2",
        "offset_s": t2,
        "end_s": end,
        "expected": "event (severe, <88%)",
        "detail": "97% -> 84% (-13% over 30 s, hold 25 s)",
    })

    # 3. Short dip control (non-event) at +4h: 97% -> 92% over 6 s (< 10 s min duration).
    t3 = 4 * 3600
    pos = _set_segment(spo2, t3 + 1, _ramp(97, 92, 6))
    end = _set_segment(spo2, pos, _ramp(92, 97, 5))
    scenarios.append({
        "name": "Short dip control",
        "channel": "spo2",
        "offset_s": t3,
        "end_s": end,
        "expected": "none",
        "detail": "97% -> 92% over 6 s (<10 s)",
    })

    # 4. Pulse-rate fall event at +5h: settle at 74 bpm, fall 74 -> 64 bpm (-10 bpm over 14 s).
    t4 = 5 * 3600
    pos = _set_segment(hr, t4 - 12, _ramp(BASELINE_HR, 74, 2))
    pos = _set_segment(hr, pos, [74] * 11)  # ends at t4 inclusive
    pos = _set_segment(hr, pos, _ramp(74, 64, 14))
    end = _set_segment(hr, pos, _ramp(64, BASELINE_HR, 8))
    scenarios.append({
        "name": "Pulse-rate fall",
        "channel": "pulse",
        "offset_s": t4,
        "end_s": end,
        "expected": "event",
        "detail": "74 -> 64 bpm (-10 bpm over 14 s)",
    })

    # 5. Pulse-rate rise control (non-event) at +6h: 70 -> 84 bpm over 12 s, fast return (4 s).
    t5 = 6 * 3600
    pos = _set_segment(hr, t5 - 12, _ramp(BASELINE_HR, 70, 2))
    pos = _set_segment(hr, pos, [70] * 11)  # ends at t5 inclusive
    pos = _set_segment(hr, pos, _ramp(70, 84, 12))
    pos = _set_segment(hr, pos, [84] * 20)
    # Return to baseline in 4 s (-3 bpm/s: both <8 s and >=2 bpm/s so it never triggers a fall).
    end = _set_segment(hr, pos, _ramp(84, BASELINE_HR, 4))
    scenarios.append({
        "name": "Pulse-rate rise control",
        "channel": "pulse",
        "offset_s": t5,
        "end_s": end,
        "expected": "none",
        "detail": "70 -> 84 bpm over 12 s",
    })

    # 6. Probe-out gap at +7h: 30 s of invalid sentinels (0x7F / 0xFF).
    t6 = 7 * 3600
    _set_segment(spo2, t6, [None] * 30)
    end = _set_segment(hr, t6, [None] * 30)
    scenarios.append({
        "name": "Probe-out gap",
        "channel": "artifact",
        "offset_s": t6,
        "end_s": end,
        "expected": "30 s gap (0x7F/0xFF)",
        "detail": "30 s spo2=None, heart_rate=None",
    })

    records = [
        {
            "timestamp": (START + timedelta(seconds=i)).isoformat(),
            "spo2": spo2[i],
            "heart_rate": hr[i],
            "flags": "probe-out" if spo2[i] is None and hr[i] is None else None,
        }
        for i in range(DURATION_SECONDS)
    ]
    return records, scenarios


def _format_offset(seconds: int) -> str:
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    return f"+{hours:02d}:{minutes:02d}:{secs:02d}"


def _enrich_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "start_s": ev["start"],
            "nadir_s": ev["nadir"],
            "duration_s": ev["nadir"] - ev["start"],
            "start_timestamp": (START + timedelta(seconds=ev["start"])).isoformat(),
            "nadir_timestamp": (START + timedelta(seconds=ev["nadir"])).isoformat(),
            "from_value": ev["from_percent"],
            "to_value": ev["to_percent"],
        }
        for ev in events
    ]


def verify_round_trip(
    expected_records: list[dict[str, Any]],
    spo2_path: str,
) -> list[dict[str, Any]]:
    """Read back the exported .SpO2 file and assert exact sample, timestamp, and value parity."""
    rt_start, rt_records = read_spo2_file(spo2_path)
    assert rt_start == START, f"Start time mismatch: {rt_start!r} != {START!r}"
    assert len(rt_records) == DURATION_SECONDS, (
        f"Sample count mismatch: {len(rt_records)} != {DURATION_SECONDS}"
    )
    for i, (exp, got) in enumerate(zip(expected_records, rt_records, strict=True)):
        assert got["timestamp"] == exp["timestamp"], (
            f"Timestamp mismatch at index {i}: {got['timestamp']!r} != {exp['timestamp']!r}"
        )
        assert got["spo2"] == exp["spo2"], (
            f"SpO2 mismatch at index {i}: {got['spo2']!r} != {exp['spo2']!r}"
        )
        assert got["heart_rate"] == exp["heart_rate"], (
            f"HR mismatch at index {i}: {got['heart_rate']!r} != {exp['heart_rate']!r}"
        )
        assert got["flags"] == exp["flags"], (
            f"Flags mismatch at index {i}: {got['flags']!r} != {exp['flags']!r}"
        )
    return rt_records


def print_summary_table(payload: dict[str, Any]) -> None:
    """Print a clean human-readable summary table to stdout."""
    spo2_s = payload["spo2_summary"]
    pulse_s = payload["pulse_summary"]
    print("SpO2 Assistant Validation Check (10 h / 36,000 samples @ 1 Hz)")
    print(f"Window: {payload['start']} .. {payload['end']}")
    print(f"Files:  {payload['files']['spo2']}")
    print(f"        {payload['files']['html']}")
    print(f"        {payload['files']['summary']}")
    print()
    print(f"{'Offset':<10} {'Timestamp':<20} {'Scenario':<27} {'Expected':<22} {'Detected'}")
    print("-" * 102)
    for sc in payload["scenarios"]:
        print(
            f"{sc['offset']:<10} {sc['timestamp']:<20} {sc['name']:<27} "
            f"{sc['expected']:<22} {sc['detected']}"
        )
    print()
    print(f"{'Metric':<34} {'SpO2':<18} {'Pulse'}")
    print("-" * 70)
    rows = [
        ("Total samples", str(spo2_s["samples"]), str(pulse_s["samples"])),
        ("Valid samples", str(spo2_s["valid_samples"]), str(pulse_s["valid_samples"])),
        ("Probe-out samples", str(payload["probe_out_samples"]), str(payload["probe_out_samples"])),
        ("Artifact (%)", f"{spo2_s['artifact_percent']:.2f}%", f"{pulse_s['artifact_percent']:.2f}%"),
        ("Total events", str(spo2_s["total_event"]), str(pulse_s["total_event"])),
        ("Index (/hr)", f"{spo2_s['index_per_hour']:.2f}", f"{pulse_s['index_per_hour']:.2f}"),
        (
            "Adjusted index (/hr)",
            f"{spo2_s['adjusted_index_per_hour']:.2f}",
            f"{pulse_s['adjusted_index_per_hour']:.2f}",
        ),
        (
            "Avg event duration (s)",
            f"{spo2_s['average_event_duration_seconds']:.1f}",
            f"{pulse_s['average_event_duration_seconds']:.1f}",
        ),
        ("Events <88%", str(spo2_s["events_below_criteria"]), "-"),
        ("Avg low SpO2 (%)", f"{spo2_s['average_low_spo2']:.2f}", "-"),
        ("Avg low SpO2 <88% (%)", f"{spo2_s['average_low_spo2_below_criteria']:.2f}", "-"),
        ("Time <88% (s)", str(spo2_s["time_below_criteria_seconds"]), "-"),
        ("Basal SpO2 (%)", f"{spo2_s['basal_spo2']:.2f}", "-"),
    ]
    for label, s_val, p_val in rows:
        print(f"{label:<34} {s_val:<18} {p_val}")


def main(argv: list[str]) -> int:
    outdir = os.path.abspath(argv[1] if len(argv) > 1 else DEFAULT_OUTDIR)
    os.makedirs(outdir, exist_ok=True)

    spo2_path = os.path.join(outdir, "spo2_assistant_check.spo2")
    html_path = os.path.join(outdir, "spo2_assistant_check.html")
    summary_path = os.path.join(outdir, "expected_summary.json")

    records, scenarios = build_records()
    exported_spo2 = export_records(records, output_filename=spo2_path, format="spo2")
    exported_html = export_records(records, output_filename=html_path, format="html")

    rt_records = verify_round_trip(records, exported_spo2)

    spo2_series = [rec["spo2"] for rec in rt_records]
    hr_series = [rec["heart_rate"] for rec in rt_records]
    probe_out_count = sum(1 for rec in rt_records if rec["flags"] == "probe-out")

    spo2_events = detect_events(spo2_series)
    pulse_events = detect_pulse_events(hr_series)
    spo2_summary = summarize(spo2_series, spo2_events, criteria=CRITERIA)
    pulse_summary = summarize_pulse(hr_series, pulse_events)

    assert len(spo2_events) == 2, f"Expected 2 SpO2 events, got {len(spo2_events)}: {spo2_events}"
    assert spo2_summary["events_below_criteria"] == 1, (
        f"Expected 1 severe (<88%) event, got {spo2_summary['events_below_criteria']}"
    )
    assert len(pulse_events) == 1, f"Expected 1 pulse event, got {len(pulse_events)}: {pulse_events}"
    assert probe_out_count == 30, f"Expected 30 probe-out samples, got {probe_out_count}"

    scenario_rows = []
    for sc in scenarios:
        channel = sc["channel"]
        if channel == "spo2":
            hits = [ev for ev in spo2_events if sc["offset_s"] <= ev["start"] < sc["end_s"]]
            detected = (
                f"{ev['from_percent']}%->{ev['to_percent']}% ({ev['nadir'] - ev['start']} s)"
                for ev in hits
            )
            detected_text = ", ".join(detected) if hits else "none"
        elif channel == "pulse":
            hits = [ev for ev in pulse_events if sc["offset_s"] <= ev["start"] < sc["end_s"]]
            detected = (
                f"{ev['from_percent']}->{ev['to_percent']} bpm ({ev['nadir'] - ev['start']} s)"
                for ev in hits
            )
            detected_text = ", ".join(detected) if hits else "none"
        else:
            gap_count = sum(
                1 for rec in rt_records[sc["offset_s"]:sc["end_s"]] if rec["flags"] == "probe-out"
            )
            detected_text = f"{gap_count} s probe-out"

        scenario_rows.append({
            "name": sc["name"],
            "channel": channel,
            "offset_s": sc["offset_s"],
            "offset": _format_offset(sc["offset_s"]),
            "timestamp": (START + timedelta(seconds=sc["offset_s"])).isoformat(),
            "detail": sc["detail"],
            "expected": sc["expected"],
            "detected": detected_text,
        })

    payload: dict[str, Any] = {
        "start": START.isoformat(),
        "end": (START + timedelta(seconds=DURATION_SECONDS - 1)).isoformat(),
        "duration_seconds": DURATION_SECONDS,
        "sample_rate_hz": 1,
        "baseline": {"spo2": BASELINE_SPO2, "heart_rate": BASELINE_HR},
        "probe_out_samples": probe_out_count,
        "files": {
            "spo2": exported_spo2,
            "html": exported_html,
            "summary": summary_path,
        },
        "scenarios": scenario_rows,
        "spo2_summary": spo2_summary,
        "spo2_events": _enrich_events(spo2_events),
        "pulse_summary": pulse_summary,
        "pulse_events": _enrich_events(pulse_events),
    }

    with open(summary_path, "w", encoding="utf-8") as summary_file:
        json.dump(payload, summary_file, indent=2)
        summary_file.write("\n")

    print_summary_table(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
