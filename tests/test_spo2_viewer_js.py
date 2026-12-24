"""Behavioral tests for fiedle400/viewer/spo2_viewer.js under Node.js (P069).

Runs the standalone viewer script built by spo2_viewer.build_viewer_html(...)
inside a lightweight zero-dependency stub DOM + Canvas 2D recording harness
under Node (skipped when `node` is not installed). Verifies chart rendering,
DPR scaling, grey no-signal bands (P067), channel and event-band checkbox
toggles (P076), click-drag zoom + Reset zoom, hover tooltip, live parameter
recomputation (recomputeEvents / recomputePulse), and resize/print hooks.
"""

import json
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from fiedle400.viewer import spo2_viewer  # noqa: E402

HARNESS = r"""
var fs = require('fs');
var spec = JSON.parse(fs.readFileSync(0, 'utf8'));
var options = spec.options || {};
var clientWidth = options.clientWidth || 900;
var canvasHeight = options.canvasHeight || 420;
var canvasLeft = options.canvasLeft !== undefined ? options.canvasLeft : 20;
var canvasTop = options.canvasTop !== undefined ? options.canvasTop : 50;

function makeElement(id, extra) {
  var listeners = {};
  var el = Object.assign({
    id: id,
    textContent: '',
    innerHTML: '',
    value: '',
    checked: false,
    style: {},
    children: [],
    appendChild: function (child) { this.children.push(child); return child; },
    addEventListener: function (type, fn) {
      if (!listeners[type]) listeners[type] = [];
      listeners[type].push(fn);
    },
    dispatchEvent: function (type, eventObj) {
      var list = listeners[type] || [];
      var ev = Object.assign({ target: this, type: type }, eventObj || {});
      for (var i = 0; i < list.length; i++) list[i](ev);
    }
  }, extra || {});
  return el;
}

var renderCount = 0;
var lastFrameOps = [];
var currentPath = [];

var context = {
  strokeStyle: '#000',
  fillStyle: '#000',
  lineWidth: 1,
  font: '',
  textAlign: 'left',
  setTransform: function (a, b, c, d, e, f) {
    lastFrameOps = [{ op: 'setTransform', args: [a, b, c, d, e, f] }];
  },
  clearRect: function (x, y, w, h) {
    renderCount += 1;
    lastFrameOps.push({ op: 'clearRect', x: x, y: y, w: w, h: h });
  },
  beginPath: function () {
    currentPath = [];
    lastFrameOps.push({ op: 'beginPath' });
  },
  moveTo: function (x, y) {
    currentPath.push({ kind: 'moveTo', x: x, y: y });
    lastFrameOps.push({ op: 'moveTo', x: x, y: y });
  },
  lineTo: function (x, y) {
    currentPath.push({ kind: 'lineTo', x: x, y: y });
    lastFrameOps.push({ op: 'lineTo', x: x, y: y });
  },
  stroke: function () {
    lastFrameOps.push({
      op: 'stroke',
      strokeStyle: this.strokeStyle,
      lineWidth: this.lineWidth,
      points: currentPath.slice()
    });
  },
  fillRect: function (x, y, w, h) {
    lastFrameOps.push({ op: 'fillRect', x: x, y: y, w: w, h: h, fillStyle: this.fillStyle });
  },
  fillText: function (text, x, y) {
    lastFrameOps.push({
      op: 'fillText',
      text: String(text),
      x: x,
      y: y,
      fillStyle: this.fillStyle,
      textAlign: this.textAlign
    });
  }
};

var parentElement = { clientWidth: clientWidth };
var canvas = makeElement('chart', {
  width: clientWidth,
  height: canvasHeight,
  parentElement: parentElement,
  getContext: function (kind) {
    if (kind !== '2d') throw new Error('Unsupported context: ' + kind);
    return context;
  },
  getBoundingClientRect: function () {
    return {
      left: canvasLeft,
      top: canvasTop,
      width: parentElement.clientWidth,
      height: canvasHeight
    };
  }
});

var elements = {
  'spo2-data': makeElement('spo2-data', { textContent: spec.dataJson }),
  'spo2-events': makeElement('spo2-events', { textContent: spec.eventsJson }),
  'meta': makeElement('meta'),
  'chart': canvas,
  'chartWrapper': makeElement('chartWrapper'),
  'tooltip': makeElement('tooltip', { style: { display: 'none' } }),
  'resetZoom': makeElement('resetZoom', { style: { display: 'none' } }),
  'stats': makeElement('stats'),
  'showSpo2': makeElement('showSpo2', { checked: true }),
  'showHeartRate': makeElement('showHeartRate', { checked: true }),
  'showDesaturationEvents': makeElement('showDesaturationEvents', { checked: true }),
  'showPulseEvents': makeElement('showPulseEvents', { checked: true }),
  'dropPercent': makeElement('dropPercent'),
  'minimumTime': makeElement('minimumTime'),
  'criteriaLevel': makeElement('criteriaLevel'),
  'pulseDropBpm': makeElement('pulseDropBpm'),
  'pulseMinimumTime': makeElement('pulseMinimumTime'),
  'printButton': makeElement('printButton')
};

var createdElements = [];
var document = {
  getElementById: function (id) {
    if (!(id in elements)) throw new Error('Unexpected element id: ' + id);
    return elements[id];
  },
  createElement: function (tag) {
    var el = makeElement('created:' + tag + ':' + createdElements.length);
    createdElements.push(el);
    return el;
  }
};

var printCount = 0;
var windowListeners = {};
var window = {
  devicePixelRatio: options.devicePixelRatio || 1,
  print: function () { printCount += 1; },
  addEventListener: function (type, fn) {
    if (!windowListeners[type]) windowListeners[type] = [];
    windowListeners[type].push(fn);
  },
  dispatchEvent: function (type, eventObj) {
    var list = windowListeners[type] || [];
    var ev = Object.assign({ type: type }, eventObj || {});
    for (var i = 0; i < list.length; i++) list[i](ev);
  }
};

function takeSnapshot() {
  var selectionDiv = elements.chartWrapper.children[0] || null;
  return {
    meta: elements.meta.textContent,
    statsHtml: elements.stats.innerHTML,
    tooltip: {
      display: elements.tooltip.style.display,
      left: elements.tooltip.style.left,
      top: elements.tooltip.style.top,
      innerHTML: elements.tooltip.innerHTML
    },
    resetZoomDisplay: elements.resetZoom.style.display,
    selectionDiv: selectionDiv ? {
      display: selectionDiv.style.display,
      left: selectionDiv.style.left,
      width: selectionDiv.style.width
    } : null,
    canvas: {
      width: canvas.width,
      height: canvas.height,
      styleWidth: canvas.style.width,
      styleHeight: canvas.style.height
    },
    inputs: {
      dropPercent: String(elements.dropPercent.value),
      minimumTime: String(elements.minimumTime.value),
      criteriaLevel: String(elements.criteriaLevel.value),
      pulseDropBpm: String(elements.pulseDropBpm.value),
      pulseMinimumTime: String(elements.pulseMinimumTime.value)
    },
    printCount: printCount,
    renderCount: renderCount,
    ops: lastFrameOps.slice()
  };
}

new Function('document', 'window', spec.script)(document, window);

var snapshots = { initial: takeSnapshot() };
var steps = spec.steps || [];
for (var s = 0; s < steps.length; s++) {
  var step = steps[s];
  if (step.action === 'snapshot') {
    snapshots[step.name] = takeSnapshot();
  } else if (step.action === 'set_checked') {
    elements[step.id].checked = step.checked;
    elements[step.id].dispatchEvent('change', {});
  } else if (step.action === 'set_value') {
    elements[step.id].value = String(step.value);
    elements[step.id].dispatchEvent('input', {});
  } else if (step.action === 'dispatch') {
    if (step.target === 'window') {
      window.dispatchEvent(step.type, step.event || {});
    } else {
      elements[step.target].dispatchEvent(step.type, step.event || {});
    }
  } else if (step.action === 'set_viewport') {
    if (step.clientWidth !== undefined) parentElement.clientWidth = step.clientWidth;
    if (step.devicePixelRatio !== undefined) window.devicePixelRatio = step.devicePixelRatio;
  } else {
    throw new Error('Unknown step action: ' + step.action);
  }
}

process.stdout.write(JSON.stringify(snapshots));
"""


def _extract_viewer_parts(records):
    """Extract inline JSON payloads and JS script from build_viewer_html."""
    html = spo2_viewer.build_viewer_html(records)
    data_tag = '<script id="spo2-data" type="application/json">'
    events_tag = '<script id="spo2-events" type="application/json">'
    script_tag = "<script>\n"

    data_start = html.index(data_tag) + len(data_tag)
    data_end = html.index("</script>", data_start)
    events_start = html.index(events_tag, data_end) + len(events_tag)
    events_end = html.index("</script>", events_start)
    script_start = html.index(script_tag, events_end) + len(script_tag)
    script_end = html.index("\n</script>", script_start)

    return html[data_start:data_end], html[events_start:events_end], html[script_start:script_end]


def _fall(start, depth, duration):
    return [start - -(-depth * k // duration) for k in range(1, duration + 1)]


def _make_sample_recording():
    """60-second recording with:
    - 1 desaturation event (drop 4% over 12 s, indices 10..22, plus a 3% fall at 32..44)
    - 1 pulse-rate event (drop 6 bpm over 10 s, indices 12..22, plus a 4 bpm fall at 34..44)
    - 1 single-sample probe-out gap (index 5)
    - 1 multi-sample probe-out gap (indices 26..29)
    - 1 trailing probe-out gap (indices 58..59)
    """
    spo2 = (
        [97] * 5
        + [None]  # index 5: 1-sample no-signal run
        + [97] * 4
        + _fall(97, 4, 12)  # indices 10..21 (start=9, nadir=21 -> drop 4%, dur 12s)
        + [95, 96, 97, 97]  # indices 22..25
        + [None, None, None, None]  # indices 26..29: 4-sample no-signal run
        + [97, 97]  # indices 30..31
        + _fall(97, 3, 12)  # indices 32..43 (3% drop -> only triggers when drop <= 3)
        + [96, 97] * 7  # indices 44..57
        + [None, None]  # indices 58..59: trailing no-signal run
    )
    hr = (
        [80] * 5
        + [None]  # index 5
        + [80] * 6
        + _fall(80, 6, 10)  # indices 12..21 (start=11, nadir=21 -> drop 6 bpm, dur 10s)
        + [78, 79, 80, 80]  # indices 22..25
        + [None, None, None, None]  # indices 26..29
        + [80, 80, 80, 80]  # indices 30..33
        + _fall(80, 4, 10)  # indices 34..43 (4 bpm drop -> triggers when pulseDropBpm <= 4)
        + [79, 80] * 7  # indices 44..57
        + [None, None]  # indices 58..59
    )
    records = []
    for i, (spo2_val, hr_val) in enumerate(zip(spo2, hr, strict=True)):
        records.append({
            "timestamp": f"2026-10-20T22:00:{i:02d}",
            "spo2": spo2_val,
            "heart_rate": hr_val,
            "flags": "probe-out" if spo2_val is None else "ok",
        })
    return records


def _fill_rects(ops, fill_style):
    return [op for op in ops if op["op"] == "fillRect" and op["fillStyle"] == fill_style]


def _strokes(ops, stroke_style):
    return [op for op in ops if op["op"] == "stroke" and op["strokeStyle"] == stroke_style]


def _fill_texts(ops, fill_style=None):
    return [
        op["text"]
        for op in ops
        if op["op"] == "fillText" and (fill_style is None or op["fillStyle"] == fill_style)
    ]


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestSpo2ViewerJsBehavior(unittest.TestCase):
    GREY_BAND = "rgba(160,160,160,0.22)"
    RED_BAND = "rgba(197,48,48,0.18)"
    AMBER_BAND = "rgba(214,158,46,0.28)"
    SPO2_COLOR = "#2b6cb0"
    HR_COLOR = "#c05621"
    AXIS_COLOR = "#ccc"
    TICK_COLOR = "#666"

    def _run_viewer(self, records, steps=None, options=None):
        data_json, events_json, script = _extract_viewer_parts(records)
        payload = {
            "dataJson": data_json,
            "eventsJson": events_json,
            "script": script,
            "options": options or {},
            "steps": steps or [],
        }
        proc = subprocess.run(
            ["node", "-e", HARNESS],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_empty_recording_shows_message_and_skips_render(self):
        snap = self._run_viewer([])["initial"]
        self.assertEqual(snap["meta"], "No records in this recording.")
        self.assertEqual(snap["renderCount"], 0)
        self.assertEqual(snap["statsHtml"], "")

    def test_initial_render_dpr_stats_and_layer_order(self):
        records = _make_sample_recording()
        snap = self._run_viewer(
            records,
            options={"clientWidth": 900, "canvasHeight": 420, "devicePixelRatio": 2},
        )["initial"]

        # DPR scaling and CSS dimensions
        self.assertEqual(snap["renderCount"], 1)
        self.assertEqual(snap["canvas"], {
            "width": 1800,
            "height": 840,
            "styleWidth": "900px",
            "styleHeight": "420px",
        })
        self.assertIn(
            {"op": "setTransform", "args": [2, 0, 0, 2, 0, 0]},
            snap["ops"],
        )
        self.assertEqual(snap["resetZoomDisplay"], "none")

        # Meta header and stats table rows
        self.assertEqual(
            snap["meta"],
            "2026-10-20 22:00:00 to 2026-10-20 22:00:59 -- duration 1m 0s",
        )
        stats_html = snap["statsHtml"]
        for expected in (
            "Recording",
            "1m 0s (60 records)",
            "No-signal / probe-out",
            "0m 7s (11.7%)",
            "Desaturation analysis",
            "1 (red bands; fall of at least 4% over 10-180 s)",
            "Basal SpO2",
            "Pulse-rate events",
            "1 (amber bands; fall of at least 6 bpm over 8-180 s)",
        ):
            self.assertIn(expected, stats_html)

        # Axes, labels, series paths, and bands
        ops = snap["ops"]
        self.assertEqual(len(_strokes(ops, self.AXIS_COLOR)), 1)
        self.assertIn("100%", _fill_texts(ops, self.SPO2_COLOR))
        self.assertIn("30", _fill_texts(ops, self.HR_COLOR))
        self.assertIn("22:00:00", _fill_texts(ops, self.TICK_COLOR))
        self.assertIn("22:00:59", _fill_texts(ops, self.TICK_COLOR))

        grey_bands = _fill_rects(ops, self.GREY_BAND)
        red_bands = _fill_rects(ops, self.RED_BAND)
        amber_bands = _fill_rects(ops, self.AMBER_BAND)
        self.assertEqual(len(grey_bands), 3)  # 1-sample, 4-sample, trailing 2-sample
        self.assertGreaterEqual(grey_bands[0]["w"], 2)  # 1-sample minimum width >= 2
        self.assertEqual(len(red_bands), 1)
        self.assertEqual(len(amber_bands), 1)

        # Draw order: grey no-signal < red desat < amber pulse < SpO2 & HR series
        last_grey = max(i for i, op in enumerate(ops) if op.get("fillStyle") == self.GREY_BAND)
        first_red = min(i for i, op in enumerate(ops) if op.get("fillStyle") == self.RED_BAND)
        first_amber = min(i for i, op in enumerate(ops) if op.get("fillStyle") == self.AMBER_BAND)
        first_spo2 = min(i for i, op in enumerate(ops) if op["op"] == "stroke" and op["strokeStyle"] == self.SPO2_COLOR)
        first_hr = min(i for i, op in enumerate(ops) if op["op"] == "stroke" and op["strokeStyle"] == self.HR_COLOR)
        self.assertLess(last_grey, first_red)
        self.assertLess(first_red, first_amber)
        self.assertLess(first_amber, first_spo2)
        self.assertLess(first_spo2, first_hr)

        # Gaps break series paths into separate moveTo segments
        spo2_points = _strokes(ops, self.SPO2_COLOR)[0]["points"]
        move_tos = [p for p in spo2_points if p["kind"] == "moveTo"]
        self.assertEqual(len(move_tos), 3)

    def test_no_signal_band_treats_out_of_range_numeric_spo2_as_invalid(self):
        records = [
            {"timestamp": f"2026-10-20T22:00:{i:02d}", "spo2": val, "heart_rate": 70, "flags": "ok"}
            for i, val in enumerate([97, 0, 97, 127, 97])
        ]
        snap = self._run_viewer(records)["initial"]
        grey_bands = _fill_rects(snap["ops"], self.GREY_BAND)
        self.assertEqual(len(grey_bands), 2)
        for band in grey_bands:
            self.assertGreaterEqual(band["w"], 2)
        # T-044: stats() reads shared analysis.summary so numeric out-of-range
        # values (0, 127) are counted as no-signal/probe-out too.
        self.assertIn("0m 2s (40.0%)", snap["statsHtml"])

    def test_channel_and_event_band_checkbox_toggles(self):
        records = _make_sample_recording()
        steps = [
            {"action": "set_checked", "id": "showDesaturationEvents", "checked": False},
            {"action": "snapshot", "name": "no_desat_bands"},
            {"action": "set_checked", "id": "showDesaturationEvents", "checked": True},
            {"action": "set_checked", "id": "showPulseEvents", "checked": False},
            {"action": "snapshot", "name": "no_pulse_bands"},
            {"action": "set_checked", "id": "showPulseEvents", "checked": True},
            {"action": "set_checked", "id": "showSpo2", "checked": False},
            {"action": "snapshot", "name": "no_spo2"},
            {"action": "set_checked", "id": "showHeartRate", "checked": False},
            {"action": "snapshot", "name": "neither_channel"},
        ]
        snaps = self._run_viewer(records, steps=steps)

        # Unchecking desaturation bands hides red bands only
        ops = snaps["no_desat_bands"]["ops"]
        self.assertEqual(len(_fill_rects(ops, self.RED_BAND)), 0)
        self.assertEqual(len(_fill_rects(ops, self.AMBER_BAND)), 1)
        self.assertEqual(len(_strokes(ops, self.SPO2_COLOR)), 1)
        self.assertTrue(_fill_texts(ops, self.SPO2_COLOR))

        # Unchecking pulse bands hides amber bands only
        ops = snaps["no_pulse_bands"]["ops"]
        self.assertEqual(len(_fill_rects(ops, self.RED_BAND)), 1)
        self.assertEqual(len(_fill_rects(ops, self.AMBER_BAND)), 0)
        self.assertEqual(len(_strokes(ops, self.HR_COLOR)), 1)
        self.assertTrue(_fill_texts(ops, self.HR_COLOR))

        # Hiding SpO2 also hides SpO2 labels AND red desaturation bands (even though showDesaturationEvents is checked)
        ops = snaps["no_spo2"]["ops"]
        self.assertEqual(len(_strokes(ops, self.SPO2_COLOR)), 0)
        self.assertEqual(_fill_texts(ops, self.SPO2_COLOR), [])
        self.assertEqual(len(_fill_rects(ops, self.RED_BAND)), 0)
        self.assertEqual(len(_strokes(ops, self.HR_COLOR)), 1)
        self.assertEqual(len(_fill_rects(ops, self.AMBER_BAND)), 1)

        # Hiding HR too hides HR labels AND amber pulse bands; grey no-signal bands stay visible
        ops = snaps["neither_channel"]["ops"]
        self.assertEqual(len(_strokes(ops, self.HR_COLOR)), 0)
        self.assertEqual(_fill_texts(ops, self.HR_COLOR), [])
        self.assertEqual(len(_fill_rects(ops, self.AMBER_BAND)), 0)
        self.assertEqual(len(_fill_rects(ops, self.GREY_BAND)), 3)

    def test_click_drag_zoom_jitter_guard_and_reset(self):
        records = _make_sample_recording()
        # canvasLeft=20, paddingLeft=50, clientWidth=900, paddingRight=55 -> plot x in [50, 845]
        steps = [
            # Short click / tiny drag (5 px <= 6 px threshold) -> ignored
            {"action": "dispatch", "target": "chart", "type": "mousedown", "event": {"clientX": 220, "clientY": 150}},
            {"action": "dispatch", "target": "chart", "type": "mousemove", "event": {"clientX": 225, "clientY": 150}},
            {"action": "snapshot", "name": "during_tiny_drag"},
            {"action": "dispatch", "target": "window", "type": "mouseup", "event": {"clientX": 225, "clientY": 150}},
            {"action": "snapshot", "name": "after_tiny_drag"},
            # Real drag across middle of plot -> zooms in
            {"action": "dispatch", "target": "chart", "type": "mousedown", "event": {"clientX": 270, "clientY": 150}},
            {"action": "dispatch", "target": "chart", "type": "mousemove", "event": {"clientX": 570, "clientY": 150}},
            {"action": "snapshot", "name": "during_zoom_drag"},
            {"action": "dispatch", "target": "window", "type": "mouseup", "event": {"clientX": 570, "clientY": 150}},
            {"action": "snapshot", "name": "zoomed"},
            # Reset zoom button restores full range
            {"action": "dispatch", "target": "resetZoom", "type": "click"},
            {"action": "snapshot", "name": "after_reset"},
        ]
        snaps = self._run_viewer(records, steps=steps)

        self.assertEqual(snaps["during_tiny_drag"]["selectionDiv"]["display"], "block")
        self.assertEqual(snaps["after_tiny_drag"]["selectionDiv"]["display"], "none")
        self.assertEqual(snaps["after_tiny_drag"]["renderCount"], snaps["initial"]["renderCount"])
        self.assertEqual(snaps["after_tiny_drag"]["resetZoomDisplay"], "none")

        self.assertEqual(snaps["during_zoom_drag"]["selectionDiv"], {
            "display": "block",
            "left": "250px",
            "width": "300px",
        })
        self.assertEqual(snaps["zoomed"]["selectionDiv"]["display"], "none")
        self.assertEqual(snaps["zoomed"]["resetZoomDisplay"], "inline")
        self.assertEqual(snaps["zoomed"]["renderCount"], snaps["initial"]["renderCount"] + 1)
        self.assertEqual(snaps["zoomed"]["statsHtml"], snaps["initial"]["statsHtml"])

        zoomed_ticks = _fill_texts(snaps["zoomed"]["ops"], self.TICK_COLOR)
        self.assertNotIn("22:00:00", zoomed_ticks)
        self.assertNotIn("22:00:59", zoomed_ticks)

        self.assertEqual(snaps["after_reset"]["resetZoomDisplay"], "none")
        reset_ticks = _fill_texts(snaps["after_reset"]["ops"], self.TICK_COLOR)
        self.assertIn("22:00:00", reset_ticks)
        self.assertIn("22:00:59", reset_ticks)

    def test_hover_tooltip_formatting_nulls_toggles_and_mouseleave(self):
        records = [
            {"timestamp": "2026-10-20T22:00:00", "spo2": 98, "heart_rate": 64, "flags": "ok"},
            {"timestamp": "2026-10-20T22:00:01", "spo2": None, "heart_rate": None, "flags": "probe-out"},
            {"timestamp": "2026-10-20T22:00:02", "spo2": 95, "heart_rate": 72, "flags": "ok"},
        ]
        # canvasLeft=20, canvasTop=50, clientWidth=900, paddingLeft=50, paddingRight=55 -> plotWidth=795
        # index 0 -> pointerX=50 (clientX=70); index 1 -> pointerX=447.5 (clientX=468); index 2 -> pointerX=845 (clientX=865)
        steps = [
            {"action": "dispatch", "target": "chart", "type": "mousemove", "event": {"clientX": 70, "clientY": 160}},
            {"action": "snapshot", "name": "hover_valid"},
            {"action": "dispatch", "target": "chart", "type": "mousemove", "event": {"clientX": 468, "clientY": 160}},
            {"action": "snapshot", "name": "hover_null"},
            {"action": "set_checked", "id": "showSpo2", "checked": False},
            {"action": "dispatch", "target": "chart", "type": "mousemove", "event": {"clientX": 865, "clientY": 160}},
            {"action": "snapshot", "name": "hover_hr_only"},
            {"action": "set_checked", "id": "showSpo2", "checked": True},
            {"action": "set_checked", "id": "showHeartRate", "checked": False},
            {"action": "dispatch", "target": "chart", "type": "mousemove", "event": {"clientX": 865, "clientY": 160}},
            {"action": "snapshot", "name": "hover_spo2_only"},
            {"action": "dispatch", "target": "chart", "type": "mouseleave"},
            {"action": "snapshot", "name": "after_leave"},
        ]
        snaps = self._run_viewer(records, steps=steps)

        self.assertEqual(snaps["hover_valid"]["tooltip"], {
            "display": "block",
            "left": "62px",
            "top": "100px",
            "innerHTML": "22:00:00<br>SpO2: 98%<br>HR: 64 bpm",
        })
        self.assertEqual(
            snaps["hover_null"]["tooltip"]["innerHTML"],
            "22:00:01<br>SpO2: --<br>HR: --",
        )
        self.assertEqual(
            snaps["hover_hr_only"]["tooltip"]["innerHTML"],
            "22:00:02<br>HR: 72 bpm",
        )
        self.assertEqual(
            snaps["hover_spo2_only"]["tooltip"]["innerHTML"],
            "22:00:02<br>SpO2: 95%",
        )
        self.assertEqual(snaps["after_leave"]["tooltip"]["display"], "none")

    def test_live_parameter_recomputation_and_invalid_input_guards(self):
        records = _make_sample_recording()
        steps = [
            # Lowering dropPercent from 4 -> 3 picks up the second 3% desaturation event
            {"action": "set_value", "id": "dropPercent", "value": "3"},
            {"action": "snapshot", "name": "drop_3"},
            # Raising criteriaLevel from 88 -> 95 classifies events below 95%
            {"action": "set_value", "id": "criteriaLevel", "value": "95"},
            {"action": "snapshot", "name": "criteria_95"},
            # Raising minimumTime to 15 filters out both 12 s events
            {"action": "set_value", "id": "minimumTime", "value": "15"},
            {"action": "snapshot", "name": "min_time_15"},
            # Lowering pulseDropBpm from 6 -> 4 picks up the second 4 bpm pulse event
            {"action": "set_value", "id": "pulseDropBpm", "value": "4"},
            {"action": "snapshot", "name": "pulse_drop_4"},
            # Raising pulseMinimumTime to 15 filters out both 10 s pulse events
            {"action": "set_value", "id": "pulseMinimumTime", "value": "15"},
            {"action": "snapshot", "name": "pulse_min_15"},
            # Invalid / out-of-range inputs must be ignored without re-rendering
            {"action": "set_value", "id": "dropPercent", "value": "0"},
            {"action": "set_value", "id": "dropPercent", "value": "21"},
            {"action": "set_value", "id": "dropPercent", "value": "abc"},
            {"action": "set_value", "id": "minimumTime", "value": "0"},
            {"action": "set_value", "id": "minimumTime", "value": "181"},
            {"action": "set_value", "id": "criteriaLevel", "value": "0"},
            {"action": "set_value", "id": "criteriaLevel", "value": "100"},
            {"action": "set_value", "id": "pulseDropBpm", "value": "1"},
            {"action": "set_value", "id": "pulseDropBpm", "value": "21"},
            {"action": "set_value", "id": "pulseMinimumTime", "value": "0"},
            {"action": "set_value", "id": "pulseMinimumTime", "value": "181"},
            {"action": "snapshot", "name": "after_invalid"},
        ]
        snaps = self._run_viewer(records, steps=steps)

        # Defaults loaded from analysis block
        self.assertEqual(snaps["initial"]["inputs"], {
            "dropPercent": "4",
            "minimumTime": "10",
            "criteriaLevel": "88",
            "pulseDropBpm": "6",
            "pulseMinimumTime": "8",
        })

        self.assertEqual(len(_fill_rects(snaps["drop_3"]["ops"], self.RED_BAND)), 2)
        self.assertIn("2 (red bands; fall of at least 3% over 10-180 s)", snaps["drop_3"]["statsHtml"])

        self.assertIn("Events below 95%", snaps["criteria_95"]["statsHtml"])
        self.assertIn("Time below 95% SpO2", snaps["criteria_95"]["statsHtml"])

        self.assertEqual(len(_fill_rects(snaps["min_time_15"]["ops"], self.RED_BAND)), 0)
        self.assertIn("0 (red bands; fall of at least 3% over 15-180 s)", snaps["min_time_15"]["statsHtml"])

        self.assertEqual(len(_fill_rects(snaps["pulse_drop_4"]["ops"], self.AMBER_BAND)), 2)
        self.assertIn("2 (amber bands; fall of at least 4 bpm over 8-180 s)", snaps["pulse_drop_4"]["statsHtml"])

        self.assertEqual(len(_fill_rects(snaps["pulse_min_15"]["ops"], self.AMBER_BAND)), 0)
        self.assertIn("0 (amber bands; fall of at least 4 bpm over 15-180 s)", snaps["pulse_min_15"]["statsHtml"])

        self.assertEqual(snaps["after_invalid"]["renderCount"], snaps["pulse_min_15"]["renderCount"])
        self.assertEqual(snaps["after_invalid"]["statsHtml"], snaps["pulse_min_15"]["statsHtml"])

    def test_print_and_resize_hooks_preserve_fixed_css_height(self):
        records = _make_sample_recording()
        steps = [
            {"action": "dispatch", "target": "printButton", "type": "click"},
            {"action": "set_viewport", "clientWidth": 640},
            {"action": "dispatch", "target": "window", "type": "resize"},
            {"action": "snapshot", "name": "after_resize"},
            {"action": "set_viewport", "clientWidth": 720},
            {"action": "dispatch", "target": "window", "type": "beforeprint"},
            {"action": "snapshot", "name": "after_beforeprint"},
            {"action": "set_viewport", "clientWidth": 900},
            {"action": "dispatch", "target": "window", "type": "afterprint"},
            {"action": "snapshot", "name": "after_afterprint"},
        ]
        snaps = self._run_viewer(
            records,
            steps=steps,
            options={"clientWidth": 900, "canvasHeight": 420, "devicePixelRatio": 2},
        )

        self.assertEqual(snaps["after_resize"]["printCount"], 1)
        self.assertEqual(snaps["after_resize"]["renderCount"], 2)
        self.assertEqual(snaps["after_resize"]["canvas"], {
            "width": 1280,
            "height": 840,
            "styleWidth": "640px",
            "styleHeight": "420px",
        })

        self.assertEqual(snaps["after_beforeprint"]["renderCount"], 3)
        self.assertEqual(snaps["after_beforeprint"]["canvas"], {
            "width": 1440,
            "height": 840,
            "styleWidth": "720px",
            "styleHeight": "420px",
        })

        self.assertEqual(snaps["after_afterprint"]["renderCount"], 4)
        self.assertEqual(snaps["after_afterprint"]["canvas"], {
            "width": 1800,
            "height": 840,
            "styleWidth": "900px",
            "styleHeight": "420px",
        })


if __name__ == "__main__":
    unittest.main()
