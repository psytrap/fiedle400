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


def build_viewer_html(records, device_id=None):
    """Builds a self-contained HTML page with `records` injected as inline JSON.

    `records` is the list of dicts fiedle400's engine/export already produce
    (timestamp, spo2, heart_rate, flags, ...); only the fields the template
    actually uses are kept, so other callers' extra dict keys never leak in.
    Escapes `<` in the JSON so a value can never prematurely close the
    `<script>` tag it's embedded in -- defensive; none of this data can
    contain it today, but it costs nothing to not depend on that staying true.
    When `device_id` is non-empty, it is stored in `#spo2-state` and `#spo2-events`
    and displayed in the page heading and `<title>`.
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
    clean_device_id = device_id.strip() if isinstance(device_id, str) else ""
    if clean_device_id:
        analysis["device_id"] = clean_device_id
        escaped_device_id = html.escape(clean_device_id, quote=True)
        tab_title = f"Recording - {escaped_device_id}"
        device_id_attr = escaped_device_id
        device_id_text = escaped_device_id
    else:
        tab_title = "fiedle400 recording"
        device_id_attr = ""
        device_id_text = "fiedle400 recording"
    state = {
        "version": 1,
        "state": "original",
        "frozen": False,
        "device_id": clean_device_id,
        "comment": "",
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
        .replace("%%DEVICE_ID_ATTR%%", device_id_attr)
        .replace("%%DEVICE_ID_TEXT%%", device_id_text)
        .replace("%%SCRIPT%%", viewer_script.rstrip("\n"))
        .replace("%%DATA%%", data_json)
        .replace("%%EVENTS%%", events_json)
        .replace("%%STATE%%", state_json)
    )
