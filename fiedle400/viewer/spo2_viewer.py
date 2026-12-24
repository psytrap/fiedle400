"""Self-contained HTML viewer for a decoded SpO2/pulse recording.

HTML/CSS (`spo2_viewer.html`) and JavaScript (`spo2_viewer.js`) live alongside
this module as standalone package assets and are inlined at build time with
the recording's JSON payload so the exported page never fetches anything else
and works from a plain file:// open in any browser with no server and no
extra dependency (D-02, T-005).
"""

import functools
import html
import importlib.resources
import json

from fiedle400 import desaturation
from fiedle400.export import pad_records


@functools.lru_cache(maxsize=1)
def _load_assets() -> tuple[str, str]:
    """Load the bundled HTML template and JS script from package resources."""
    package_files = importlib.resources.files("fiedle400.viewer")
    html_template = package_files.joinpath("spo2_viewer.html").read_text(encoding="utf-8")
    viewer_script = package_files.joinpath("spo2_viewer.js").read_text(encoding="utf-8")
    return html_template, viewer_script


def build_viewer_html(records, username=None):
    """Builds a self-contained HTML page with `records` injected as inline JSON.

    `records` is the list of dicts fiedle400's engine/export already produce
    (timestamp, spo2, heart_rate, flags, ...); only the fields the template
    actually uses are kept, so other callers' extra dict keys never leak in.
    Escapes `<` in the JSON so a value can never prematurely close the
    `<script>` tag it's embedded in -- defensive; none of this data can
    contain it today, but it costs nothing to not depend on that staying true.
    When `username` is non-empty, it is stored as metadata in the inline
    `spo2-events` JSON block (reserved for future viewer display, P058).
    """
    # One entry per elapsed second (T-022): the chart places records by list index and the
    # event detector treats neighbours as one second apart, so a pause between two stored
    # sessions has to be present as probe-out records or it is drawn/analysed as a fall.
    records = pad_records(records)
    payload = [
        {
            "timestamp": record.get("timestamp"),
            "spo2": record.get("spo2"),
            "heart_rate": record.get("heart_rate"),
            "flags": record.get("flags"),
        }
        for record in records
    ]
    data_json = json.dumps(payload).replace("<", "\\u003c")
    spo2 = [point["spo2"] for point in payload]
    events = desaturation.detect_events(spo2)
    pulse = [point["heart_rate"] for point in payload]
    pulse_events = desaturation.detect_pulse_events(pulse)
    analysis = {
        "events": events,
        "summary": desaturation.summarize(spo2, events),
        "parameters": {
            "drop": desaturation.DROP,
            "min_time": desaturation.MIN_TIME,
            "max_time": desaturation.MAX_TIME,
            "criteria": desaturation.CRITERIA,
        },
        "pulse": {
            "events": pulse_events,
            "summary": desaturation.summarize_pulse(pulse, pulse_events),
            "parameters": {
                "drop": desaturation.PULSE_DROP,
                "min_time": desaturation.PULSE_MIN_TIME,
                "max_time": desaturation.MAX_TIME,
            },
        },
    }
    clean_username = username.strip() if isinstance(username, str) else ""
    if clean_username:
        analysis["username"] = clean_username
        escaped_username = html.escape(clean_username, quote=True)
        tab_title = f"Recording - {escaped_username}"
        username_attr = escaped_username
        username_text = escaped_username
    else:
        tab_title = "fiedle400 recording"
        username_attr = ""
        username_text = "fiedle400 recording"
    state = {
        "version": 1,
        "state": "original",
        "frozen": False,
        "user_name": clean_username,
        "parameters": analysis["parameters"],
        "pulse_parameters": analysis["pulse"]["parameters"],
        "show": {
            "spo2": True,
            "heart_rate": True,
            "desaturation_events": True,
            "pulse_events": True,
        },
    }
    events_json = json.dumps(analysis).replace("<", "\\u003c")
    state_json = json.dumps(state).replace("<", "\\u003c")
    html_template, viewer_script = _load_assets()
    return (
        html_template.replace("%%TAB_TITLE%%", tab_title)
        .replace("%%USERNAME_ATTR%%", username_attr)
        .replace("%%USERNAME_TEXT%%", username_text)
        .replace("%%SCRIPT%%", viewer_script.rstrip("\n"))
        .replace("%%DATA%%", data_json)
        .replace("%%EVENTS%%", events_json)
        .replace("%%STATE%%", state_json)
    )
