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

function makeClassList(initial) {
  var set = {};
  (initial || []).forEach(function (name) { set[name] = true; });
  return {
    add: function (name) { set[name] = true; },
    remove: function (name) { delete set[name]; },
    contains: function (name) { return Boolean(set[name]); },
    list: function () { return Object.keys(set).sort(); }
  };
}

function makeElement(id, extra) {
  var listeners = {};
  var attrs = {};
  var el = Object.assign({
    id: id,
    textContent: '',
    innerHTML: '',
    value: '',
    checked: false,
    disabled: false,
    style: {},
    classList: makeClassList(),
    children: [],
    parentNode: null,
    setAttribute: function (k, v) { attrs[k] = String(v); },
    getAttribute: function (k) { return k in attrs ? attrs[k] : null; },
    appendChild: function (child) {
      child.parentNode = this;
      this.children.push(child);
      return child;
    },
    removeChild: function (child) {
      var idx = this.children.indexOf(child);
      if (idx !== -1) this.children.splice(idx, 1);
      child.parentNode = null;
      return child;
    },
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
  },
  createPattern: function (_source, repeat) {
    return 'pattern:excluded-hatch:' + repeat;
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
  'spo2-state': makeElement('spo2-state', { textContent: spec.stateJson || '' }),
  'deviceIdInput': makeElement('deviceIdInput'),
  'deviceIdStatic': makeElement('deviceIdStatic'),
  'stateBadge': makeElement('stateBadge', { textContent: 'Report (read-only)' }),
  'saveEditedButton': makeElement('saveEditedButton'),
  'saveReportButton': makeElement('saveReportButton'),
  'frozenParametersSummary': makeElement('frozenParametersSummary'),
  'commentInput': makeElement('commentInput'),
  'commentStatic': makeElement('commentStatic', { textContent: 'None', classList: makeClassList(['emptyComment']) }),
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
  'excludeModeButton': makeElement('excludeModeButton'),
  'excludedEmpty': makeElement('excludedEmpty', { style: { display: 'inline-flex' } }),
  'excludedChips': makeElement('excludedChips'),
  'clearExcludedButton': makeElement('clearExcludedButton', { style: { display: 'none' } }),
  'dropPercent': makeElement('dropPercent'),
  'minimumTime': makeElement('minimumTime'),
  'criteriaLevel': makeElement('criteriaLevel'),
  'pulseDropBpm': makeElement('pulseDropBpm'),
  'pulseMinimumTime': makeElement('pulseMinimumTime'),
  'printButton': makeElement('printButton')
};

var bodyElement = makeElement('body');
var savedDownloads = [];
var pickerCalls = [];
var blobStore = {};
var blobCounter = 0;

function StubBlob(parts, opts) {
  this.text = (parts || []).join('');
  this.type = (opts && opts.type) || '';
}
var StubURL = {
  createObjectURL: function (blob) {
    var key = 'blob:stub/' + (++blobCounter);
    blobStore[key] = blob.text;
    return key;
  },
  revokeObjectURL: function (url) { delete blobStore[url]; }
};

var createdElements = [];
var document = {
  title: '',
  body: bodyElement,
  documentElement: {
    cloneNode: function () {
      var cloneBody = makeElement('body', { classList: makeClassList(bodyElement.classList.list()) });
      var cloneTitle = makeElement('title', { textContent: document.title });
      var cloneTooltip = makeElement('tooltip', {
        innerHTML: elements.tooltip.innerHTML,
        style: Object.assign({}, elements.tooltip.style)
      });
      var cloneStats = makeElement('stats', { innerHTML: elements.stats.innerHTML });
      var cloneExcludedChips = makeElement('excludedChips', { innerHTML: elements.excludedChips.children.length ? '<span>chip</span>' : '' });
      var cloneExcludeModeButton = makeElement('excludeModeButton', {
        classList: makeClassList(elements.excludeModeButton.classList.list())
      });
      var cloneSelectionWrapper = makeElement('chartWrapper');
      var cloneSelection = makeElement('zoomSelection');
      cloneSelectionWrapper.appendChild(cloneSelection);
      var cloneReset = makeElement('resetZoom', { style: Object.assign({}, elements.resetZoom.style) });
      var cloneMeta = makeElement('meta', { textContent: elements.meta.textContent });
      var cloneFrozenSummary = makeElement('frozenParametersSummary', { textContent: elements.frozenParametersSummary.textContent });
      var cloneInput = makeElement('deviceIdInput');
      var cloneStatic = makeElement('deviceIdStatic', { textContent: elements.deviceIdStatic.textContent });
      var cloneCommentInput = makeElement('commentInput', { textContent: elements.commentInput.textContent });
      var cloneCommentStatic = makeElement('commentStatic', {
        textContent: elements.commentStatic.textContent,
        classList: makeClassList(elements.commentStatic.classList.list())
      });
      var cloneState = makeElement('spo2-state', { textContent: elements['spo2-state'].textContent });
      var selectorMap = {
        'body': cloneBody,
        'title': cloneTitle,
        '#tooltip': cloneTooltip,
        '#stats': cloneStats,
        '#excludedChips': cloneExcludedChips,
        '#excludeModeButton': cloneExcludeModeButton,
        '#zoomSelection': cloneSelection,
        '#resetZoom': cloneReset,
        '#meta': cloneMeta,
        '#frozenParametersSummary': cloneFrozenSummary,
        '#deviceIdInput': cloneInput,
        '#deviceIdStatic': cloneStatic,
        '#commentInput': cloneCommentInput,
        '#commentStatic': cloneCommentStatic,
        '#spo2-state': cloneState
      };
      return {
        querySelector: function (selector) { return selectorMap[selector] || null; },
        get outerHTML() {
          var bodyClasses = cloneBody.classList.list().join(' ');
          var inputVal = cloneInput.getAttribute('value');
          var commentStaticClasses = cloneCommentStatic.classList.list().join(' ');
          var excludeBtnClasses = cloneExcludeModeButton.classList.list().join(' ');
          return '<html><head><title>' + cloneTitle.textContent + '</title></head>' +
            '<body class="' + bodyClasses + '">' +
            '<input id="deviceIdInput" value="' + (inputVal === null ? '' : inputVal) + '">' +
            '<span id="deviceIdStatic">' + cloneStatic.textContent + '</span>' +
            '<div id="meta">' + cloneMeta.textContent + '</div>' +
            '<button id="excludeModeButton" class="' + excludeBtnClasses + '">Exclude</button>' +
            '<div id="tooltip" style="display:' + cloneTooltip.style.display + '">' + cloneTooltip.innerHTML + '</div>' +
            '<span id="excludedChips">' + cloneExcludedChips.innerHTML + '</span>' +
            '<table id="stats">' + cloneStats.innerHTML + '</table>' +
            (cloneSelectionWrapper.children.length ? '<div id="zoomSelection"></div>' : '') +
            '<div id="frozenParametersSummary">' + cloneFrozenSummary.textContent + '</div>' +
            '<textarea id="commentInput">' + cloneCommentInput.textContent + '</textarea>' +
            '<div id="commentStatic" class="' + commentStaticClasses + '">' + cloneCommentStatic.textContent + '</div>' +
            '<script id="spo2-state" type="application/json">' + cloneState.textContent + '</script>' +
            '</body></html>';
        }
      };
    }
  },
  getElementById: function (id) {
    if (!(id in elements)) throw new Error('Unexpected element id: ' + id);
    return elements[id];
  },
  createElement: function (tag) {
    var extra = {
      click: function () {
        if (tag === 'a' && this.href && this.download) {
          savedDownloads.push({ filename: this.download, html: blobStore[this.href] || '', via: 'blob' });
        }
      }
    };
    if (tag === 'canvas') {
      extra.width = 0;
      extra.height = 0;
      extra.getContext = function () {
        return {
          fillStyle: '', strokeStyle: '', lineWidth: 1,
          fillRect: function () {}, beginPath: function () {},
          moveTo: function () {}, lineTo: function () {}, stroke: function () {}
        };
      };
    }
    var el = makeElement('created:' + tag + ':' + createdElements.length, extra);
    createdElements.push(el);
    return el;
  }
};

var printCount = 0;
var windowListeners = {};
var window = {
  devicePixelRatio: options.devicePixelRatio || 1,
  location: { pathname: options.locationPathname || '' },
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

if (options.pickerMode && options.pickerMode !== 'unavailable') {
  window.showSaveFilePicker = function (pickerOpts) {
    pickerCalls.push({
      suggestedName: pickerOpts.suggestedName,
      hasStartIn: Boolean(pickerOpts.startIn)
    });
    if (options.pickerMode === 'abort') {
      var err = new Error('User cancelled');
      err.name = 'AbortError';
      return Promise.reject(err);
    }
    if (options.pickerMode === 'security_error') {
      var secErr = new Error('Blocked on file://');
      secErr.name = 'SecurityError';
      return Promise.reject(secErr);
    }
    var written = '';
    var handle = {
      id: 'handle-' + pickerCalls.length,
      createWritable: function () {
        return Promise.resolve({
          write: function (text) { written += text; return Promise.resolve(); },
          close: function () {
            savedDownloads.push({ filename: pickerOpts.suggestedName, html: written, via: 'picker' });
            return Promise.resolve();
          }
        });
      }
    };
    return Promise.resolve(handle);
  };
}

function takeSnapshot() {
  var selectionDiv = elements.chartWrapper.children[0] || null;
  return {
    title: document.title,
    bodyClasses: bodyElement.classList.list(),
    deviceIdInput: {
      value: String(elements.deviceIdInput.value),
      disabled: Boolean(elements.deviceIdInput.disabled)
    },
    deviceIdStatic: elements.deviceIdStatic.textContent,
    commentInput: {
      value: String(elements.commentInput.value),
      disabled: Boolean(elements.commentInput.disabled)
    },
    commentStatic: {
      textContent: elements.commentStatic.textContent,
      classes: elements.commentStatic.classList.list()
    },
    frozenParametersSummary: elements.frozenParametersSummary.textContent,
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
      width: selectionDiv.style.width,
      borderLeft: selectionDiv.style.borderLeft || ''
    } : null,
    excludeModeButton: {
      active: elements.excludeModeButton.classList.contains('active'),
      ariaPressed: elements.excludeModeButton.getAttribute('aria-pressed'),
      disabled: Boolean(elements.excludeModeButton.disabled)
    },
    canvasCursor: canvas.style.cursor || '',
    excludedEmptyDisplay: elements.excludedEmpty.style.display || '',
    clearExcludedDisplay: elements.clearExcludedButton.style.display || '',
    excludedChips: elements.excludedChips.children.map(function (chip) {
      return {
        text: chip.children[0] ? chip.children[0].textContent : ''
      };
    }),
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
      pulseMinimumTime: String(elements.pulseMinimumTime.value),
      disabled: Boolean(elements.dropPercent.disabled)
    },
    checked: {
      spo2: Boolean(elements.showSpo2.checked),
      heart_rate: Boolean(elements.showHeartRate.checked),
      desaturation_events: Boolean(elements.showDesaturationEvents.checked),
      pulse_events: Boolean(elements.showPulseEvents.checked)
    },
    savedDownloads: savedDownloads.slice(),
    pickerCalls: pickerCalls.slice(),
    printCount: printCount,
    renderCount: renderCount,
    ops: lastFrameOps.slice()
  };
}

new Function('document', 'window', 'Blob', 'URL', spec.script)(document, window, StubBlob, StubURL);

function flushMicrotasks() {
  return new Promise(function (resolve) { setImmediate(resolve); });
}

(async function () {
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
      await flushMicrotasks();
    } else if (step.action === 'set_viewport') {
      if (step.clientWidth !== undefined) parentElement.clientWidth = step.clientWidth;
      if (step.devicePixelRatio !== undefined) window.devicePixelRatio = step.devicePixelRatio;
    } else if (step.action === 'click_chip_zoom') {
      elements.excludedChips.children[step.index].children[0].dispatchEvent('click', {});
    } else if (step.action === 'click_chip_remove') {
      elements.excludedChips.children[step.index].children[1].dispatchEvent('click', {});
    } else {
      throw new Error('Unknown step action: ' + step.action);
    }
  }

  process.stdout.write(JSON.stringify(snapshots));
})();
"""


def _extract_viewer_parts(records, device_id=None):
    """Extract inline JSON payloads and JS script from build_viewer_html."""
    html = spo2_viewer.build_viewer_html(records, device_id=device_id)
    data_tag = '<script id="spo2-data" type="application/json">'
    events_tag = '<script id="spo2-events" type="application/json">'
    state_tag = '<script id="spo2-state" type="application/json">'
    script_tag = "<script>\n"

    data_start = html.index(data_tag) + len(data_tag)
    data_end = html.index("</script>", data_start)
    events_start = html.index(events_tag, data_end) + len(events_tag)
    events_end = html.index("</script>", events_start)
    state_start = html.index(state_tag, events_end) + len(state_tag)
    state_end = html.index("</script>", state_start)
    script_start = html.index(script_tag, state_end) + len(script_tag)
    script_end = html.index("\n</script>", script_start)

    return (
        html[data_start:data_end],
        html[events_start:events_end],
        html[state_start:state_end],
        html[script_start:script_end],
    )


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
    EXCLUDED_PATTERN = "pattern:excluded-hatch:repeat"
    SPO2_COLOR = "#2b6cb0"
    HR_COLOR = "#c05621"
    AXIS_COLOR = "#ccc"
    TICK_COLOR = "#666"

    def _run_viewer(self, records, steps=None, options=None, device_id=None, state_override=None):
        data_json, events_json, state_json, script = _extract_viewer_parts(records, device_id=device_id)
        if state_override is not None:
            state_json = state_override if isinstance(state_override, str) else json.dumps(state_override)
        payload = {
            "dataJson": data_json,
            "eventsJson": events_json,
            "stateJson": state_json,
            "script": script,
            "options": options or {},
            "steps": steps or [],
        }
        proc = subprocess.run(
            ["node", "-e", HARNESS],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            encoding="utf-8",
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
            "Excluded",
            "0m 0s (0.0%)",
            "Non-effective (artifact)",
            "Desaturation analysis",
            "1 (red bands; fall of at least 4% over 10-180 s)",
            "Basal SpO2",
            "Pulse-rate analysis",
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
            "borderLeft": "1px solid #2b6cb0",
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
            "disabled": False,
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

    def test_device_id_live_edit_title_sync_and_edited_round_trip(self):
        records = _make_sample_recording()
        steps = [
            {"action": "set_value", "id": "deviceIdInput", "value": "  Dr. Bob / 2 — Schlaf  "},
            {"action": "set_value", "id": "dropPercent", "value": "3"},
            {"action": "set_value", "id": "criteriaLevel", "value": "94"},
            {"action": "set_value", "id": "pulseDropBpm", "value": "4"},
            {"action": "set_checked", "id": "showPulseEvents", "checked": False},
            {"action": "snapshot", "name": "edited_live"},
            {"action": "dispatch", "target": "saveEditedButton", "type": "click"},
            {"action": "snapshot", "name": "after_save_edited"},
        ]
        snaps = self._run_viewer(records, steps=steps, device_id="Alice")
        self.assertEqual(snaps["initial"]["title"], "Recording - Alice")
        self.assertEqual(snaps["initial"]["deviceIdStatic"], "Alice")
        self.assertEqual(snaps["initial"]["bodyClasses"], [])

        self.assertEqual(snaps["edited_live"]["title"], "Recording - Dr. Bob / 2 — Schlaf")
        self.assertEqual(snaps["edited_live"]["deviceIdStatic"], "Dr. Bob / 2 — Schlaf")

        downloads = snaps["after_save_edited"]["savedDownloads"]
        self.assertEqual(len(downloads), 1)
        self.assertEqual(downloads[0]["via"], "blob")
        self.assertEqual(downloads[0]["filename"], "Dr._Bob_2_—_Schlaf_2026-10-20T220000_2026-10-20T220059_edited.html")
        saved_html = downloads[0]["html"]
        self.assertTrue(saved_html.startswith("<!doctype html>\n"))
        self.assertIn("<title>Recording - Dr. Bob / 2 — Schlaf</title>", saved_html)
        self.assertNotIn('id="zoomSelection"', saved_html)
        self.assertIn('<table id="stats"></table>', saved_html)

        state_tag = '<script id="spo2-state" type="application/json">'
        start = saved_html.index(state_tag) + len(state_tag)
        saved_state_json = saved_html[start:saved_html.index("</script>", start)]
        saved_state = json.loads(saved_state_json)
        self.assertEqual(saved_state["state"], "edited")
        self.assertFalse(saved_state["frozen"])
        self.assertEqual(saved_state["device_id"], "Dr. Bob / 2 — Schlaf")
        self.assertEqual(saved_state["parameters"]["drop"], 3)
        self.assertEqual(saved_state["parameters"]["criteria"], 94)
        self.assertEqual(saved_state["pulse_parameters"]["drop"], 4)
        self.assertFalse(saved_state["show"]["pulse_events"])

        # Round-trip reload of the saved _edited.html state restores all edits
        reloaded = self._run_viewer(records, state_override=saved_state_json)["initial"]
        self.assertEqual(reloaded["title"], "Recording - Dr. Bob / 2 — Schlaf")
        self.assertEqual(reloaded["deviceIdInput"], {"value": "Dr. Bob / 2 — Schlaf", "disabled": False})
        self.assertEqual(reloaded["bodyClasses"], [])
        self.assertEqual(reloaded["inputs"]["dropPercent"], "3")
        self.assertEqual(reloaded["inputs"]["criteriaLevel"], "94")
        self.assertEqual(reloaded["inputs"]["pulseDropBpm"], "4")
        self.assertFalse(reloaded["checked"]["pulse_events"])
        self.assertEqual(len(_fill_rects(reloaded["ops"], self.RED_BAND)), 2)
        self.assertEqual(len(_fill_rects(reloaded["ops"], self.AMBER_BAND)), 0)
        self.assertIn("Events below 94%", reloaded["statsHtml"])

    def test_legacy_user_name_state_hydrates_cleanly(self):
        records = _make_sample_recording()
        legacy_state = json.dumps({
            "version": 1,
            "state": "edited",
            "frozen": False,
            "user_name": "Legacy Alice",
        })
        reloaded = self._run_viewer(records, state_override=legacy_state)["initial"]
        self.assertEqual(reloaded["title"], "Recording - Legacy Alice")
        self.assertEqual(reloaded["deviceIdInput"], {"value": "Legacy Alice", "disabled": False})
        self.assertEqual(reloaded["deviceIdStatic"], "Legacy Alice")

    def test_save_report_and_frozen_read_only_mode(self):
        records = _make_sample_recording()
        steps = [
            {"action": "set_value", "id": "deviceIdInput", "value": "   "},
            {"action": "set_value", "id": "dropPercent", "value": "3"},
            {"action": "dispatch", "target": "saveReportButton", "type": "click"},
            {"action": "snapshot", "name": "after_save_report"},
        ]
        snaps = self._run_viewer(records, steps=steps, device_id="Alice")
        downloads = snaps["after_save_report"]["savedDownloads"]
        self.assertEqual(len(downloads), 1)
        self.assertEqual(downloads[0]["filename"], "fiedle400_2026-10-20T220000_2026-10-20T220059_report.html")
        saved_html = downloads[0]["html"]
        state_tag = '<script id="spo2-state" type="application/json">'
        start = saved_html.index(state_tag) + len(state_tag)
        saved_state_json = saved_html[start:saved_html.index("</script>", start)]
        saved_state = json.loads(saved_state_json)
        self.assertEqual(saved_state["state"], "report")
        self.assertTrue(saved_state["frozen"])
        self.assertEqual(saved_state["device_id"], "")

        # Reloading frozen _report.html activates body.frozen, disables edits, keeps zoom/hover active
        frozen_steps = [
            {"action": "set_value", "id": "deviceIdInput", "value": "Hacker"},
            {"action": "set_value", "id": "dropPercent", "value": "10"},
            {"action": "dispatch", "target": "chart", "type": "mousemove", "event": {"clientX": 70, "clientY": 160}},
            {"action": "snapshot", "name": "frozen_after_edit_attempt"},
        ]
        frozen_snaps = self._run_viewer(records, steps=frozen_steps, state_override=saved_state_json)
        init = frozen_snaps["initial"]
        self.assertEqual(init["bodyClasses"], ["frozen"])
        self.assertEqual(init["title"], "fiedle400 recording")
        self.assertEqual(init["deviceIdStatic"], "fiedle400 recording")
        self.assertTrue(init["deviceIdInput"]["disabled"])
        self.assertTrue(init["inputs"]["disabled"])
        self.assertIn("Desaturation: fall ≥ 3% over 10–180 s", init["frozenParametersSummary"])
        self.assertIn("Pulse-rate: fall ≥ 6 bpm over 8–180 s", init["frozenParametersSummary"])

        after = frozen_snaps["frozen_after_edit_attempt"]
        self.assertEqual(after["title"], "fiedle400 recording")
        self.assertEqual(len(_fill_rects(after["ops"], self.RED_BAND)), 2)
        self.assertEqual(after["tooltip"]["display"], "block")

    def test_save_file_picker_handle_reuse_abort_and_security_fallback(self):
        records = _make_sample_recording()
        # Picker success + repeat save reuses lastSavedHandle as startIn
        snaps = self._run_viewer(
            records,
            device_id="Alice",
            options={"pickerMode": "ok"},
            steps=[
                {"action": "dispatch", "target": "saveEditedButton", "type": "click"},
                {"action": "dispatch", "target": "saveReportButton", "type": "click"},
                {"action": "snapshot", "name": "done"},
            ],
        )
        self.assertEqual(snaps["done"]["pickerCalls"], [
            {"suggestedName": "Alice_2026-10-20T220000_2026-10-20T220059_edited.html", "hasStartIn": False},
            {"suggestedName": "Alice_2026-10-20T220000_2026-10-20T220059_report.html", "hasStartIn": True},
        ])
        self.assertEqual([d["via"] for d in snaps["done"]["savedDownloads"]], ["picker", "picker"])

        # AbortError cancels cleanly without falling back to Blob download
        aborted = self._run_viewer(
            records,
            device_id="Alice",
            options={"pickerMode": "abort"},
            steps=[
                {"action": "dispatch", "target": "saveEditedButton", "type": "click"},
                {"action": "snapshot", "name": "done"},
            ],
        )
        self.assertEqual(len(aborted["done"]["pickerCalls"]), 1)
        self.assertEqual(aborted["done"]["savedDownloads"], [])

        # SecurityError (e.g. file:// restriction) falls back to Blob download
        fallback = self._run_viewer(
            records,
            device_id="Alice",
            options={"pickerMode": "security_error"},
            steps=[
                {"action": "dispatch", "target": "saveEditedButton", "type": "click"},
                {"action": "snapshot", "name": "done"},
            ],
        )
        self.assertEqual(len(fallback["done"]["pickerCalls"]), 1)
        self.assertEqual(len(fallback["done"]["savedDownloads"]), 1)
        self.assertEqual(fallback["done"]["savedDownloads"][0]["via"], "blob")

    def test_comment_live_edit_edited_round_trip_and_escaping(self):
        records = _make_sample_recording()
        note = 'Slept well & woke up once.\n<script>alert("x")</script>'
        steps = [
            {"action": "set_value", "id": "commentInput", "value": note},
            {"action": "snapshot", "name": "typed"},
            {"action": "dispatch", "target": "saveEditedButton", "type": "click"},
            {"action": "snapshot", "name": "saved_edited"},
            {"action": "set_value", "id": "commentInput", "value": "   \n  "},
            {"action": "snapshot", "name": "cleared_to_whitespace"},
        ]
        snaps = self._run_viewer(records, steps=steps, device_id="Alice")

        # Initial empty comment displays muted "None" with emptyComment class
        self.assertEqual(snaps["initial"]["commentInput"], {"value": "", "disabled": False})
        self.assertEqual(
            snaps["initial"]["commentStatic"],
            {"textContent": "None", "classes": ["emptyComment"]},
        )

        # Typing updates #commentStatic and removes emptyComment
        self.assertEqual(snaps["typed"]["commentInput"], {"value": note, "disabled": False})
        self.assertEqual(
            snaps["typed"]["commentStatic"],
            {"textContent": note, "classes": []},
        )

        # Clearing to whitespace restores "None" and emptyComment
        self.assertEqual(
            snaps["cleared_to_whitespace"]["commentStatic"],
            {"textContent": "None", "classes": ["emptyComment"]},
        )

        # Save as edited HTML escapes < in #spo2-state and populates cloned comment DOM
        downloads = snaps["saved_edited"]["savedDownloads"]
        self.assertEqual(len(downloads), 1)
        saved_html = downloads[0]["html"]
        self.assertIn(f'<textarea id="commentInput">{note}</textarea>', saved_html)
        self.assertIn(f'<div id="commentStatic" class="">{note}</div>', saved_html)

        state_tag = '<script id="spo2-state" type="application/json">'
        start = saved_html.index(state_tag) + len(state_tag)
        saved_state_json = saved_html[start:saved_html.index("</script>", start)]
        self.assertNotIn("</script", saved_state_json.lower())
        self.assertIn("\\u003cscript>", saved_state_json)
        saved_state = json.loads(saved_state_json)
        self.assertEqual(saved_state["comment"], note)

        # Reloading the saved _edited.html state restores the comment
        reloaded = self._run_viewer(records, state_override=saved_state_json)["initial"]
        self.assertEqual(reloaded["commentInput"], {"value": note, "disabled": False})
        self.assertEqual(reloaded["commentStatic"], {"textContent": note, "classes": []})

    def test_comment_frozen_report_with_text_and_empty_and_legacy_state(self):
        records = _make_sample_recording()
        note = "CPAP mask leaked around 03:00."
        steps = [
            {"action": "set_value", "id": "commentInput", "value": note},
            {"action": "dispatch", "target": "saveReportButton", "type": "click"},
            {"action": "snapshot", "name": "saved_report"},
        ]
        snaps = self._run_viewer(records, steps=steps, device_id="Alice")
        saved_html = snaps["saved_report"]["savedDownloads"][0]["html"]
        state_tag = '<script id="spo2-state" type="application/json">'
        start = saved_html.index(state_tag) + len(state_tag)
        saved_state_json = saved_html[start:saved_html.index("</script>", start)]

        # Frozen report with comment disables #commentInput, ignores edits, shows comment in #commentStatic
        frozen = self._run_viewer(
            records,
            state_override=saved_state_json,
            steps=[
                {"action": "set_value", "id": "commentInput", "value": "Tampered"},
                {"action": "snapshot", "name": "after_attempt"},
            ],
        )
        self.assertTrue(frozen["initial"]["commentInput"]["disabled"])
        self.assertEqual(frozen["initial"]["commentStatic"], {"textContent": note, "classes": []})
        self.assertEqual(frozen["after_attempt"]["commentStatic"], {"textContent": note, "classes": []})

        # Frozen report with empty comment displays "None" with emptyComment class
        empty_report = self._run_viewer(
            records,
            steps=[
                {"action": "dispatch", "target": "saveReportButton", "type": "click"},
                {"action": "snapshot", "name": "saved_empty_report"},
            ],
        )
        empty_html = empty_report["saved_empty_report"]["savedDownloads"][0]["html"]
        self.assertIn('<div id="commentStatic" class="emptyComment">None</div>', empty_html)
        empty_start = empty_html.index(state_tag) + len(state_tag)
        empty_state_json = empty_html[empty_start:empty_html.index("</script>", empty_start)]
        reloaded_empty = self._run_viewer(records, state_override=empty_state_json)["initial"]
        self.assertTrue(reloaded_empty["commentInput"]["disabled"])
        self.assertEqual(
            reloaded_empty["commentStatic"],
            {"textContent": "None", "classes": ["emptyComment"]},
        )

        # Legacy #spo2-state without comment field hydrates cleanly to empty / "None"
        legacy = self._run_viewer(
            records,
            state_override=json.dumps({"version": 1, "state": "edited", "frozen": False, "device_id": "Bob"}),
        )["initial"]
        self.assertEqual(legacy["commentInput"], {"value": "", "disabled": False})
        self.assertEqual(legacy["commentStatic"], {"textContent": "None", "classes": ["emptyComment"]})

    def test_exclude_mode_one_shot_drag_cancel_stats_and_chips(self):
        records = _make_sample_recording()
        # canvasLeft=20, paddingLeft=50, clientWidth=900, paddingRight=55 -> plotWidth=795
        # index i -> clientX = 70 + round((i / 59) * 795)
        def client_x_for(index):
            return 70 + round((index / 59) * 795)

        steps = [
            # Toggle Exclude on, then cancel via Escape
            {"action": "dispatch", "target": "excludeModeButton", "type": "click"},
            {"action": "snapshot", "name": "exclude_on"},
            {"action": "dispatch", "target": "window", "type": "keydown", "event": {"key": "Escape"}},
            {"action": "snapshot", "name": "after_esc"},
            # Toggle on, then cancel via second click
            {"action": "dispatch", "target": "excludeModeButton", "type": "click"},
            {"action": "dispatch", "target": "excludeModeButton", "type": "click"},
            {"action": "snapshot", "name": "after_second_click"},
            # Activate Exclude and drag across the first desat+pulse event + raw probe-out (indices 9..27)
            {"action": "dispatch", "target": "excludeModeButton", "type": "click"},
            {"action": "dispatch", "target": "chart", "type": "mousedown", "event": {"clientX": client_x_for(9), "clientY": 150}},
            {"action": "dispatch", "target": "chart", "type": "mousemove", "event": {"clientX": client_x_for(27), "clientY": 150}},
            {"action": "snapshot", "name": "during_exclude_drag"},
            {"action": "dispatch", "target": "window", "type": "mouseup", "event": {"clientX": client_x_for(27), "clientY": 150}},
            {"action": "snapshot", "name": "after_first_exclude"},
            # Hover inside excluded range (index 15) and outside (index 2)
            {"action": "dispatch", "target": "chart", "type": "mousemove", "event": {"clientX": client_x_for(15), "clientY": 150}},
            {"action": "snapshot", "name": "hover_excluded"},
            {"action": "dispatch", "target": "chart", "type": "mousemove", "event": {"clientX": client_x_for(2), "clientY": 150}},
            {"action": "snapshot", "name": "hover_normal"},
            # Next drag without clicking Exclude zooms (one-shot auto-deactivated)
            {"action": "dispatch", "target": "chart", "type": "mousedown", "event": {"clientX": client_x_for(10), "clientY": 150}},
            {"action": "dispatch", "target": "window", "type": "mouseup", "event": {"clientX": client_x_for(40), "clientY": 150}},
            {"action": "snapshot", "name": "after_zoom_drag"},
            {"action": "dispatch", "target": "resetZoom", "type": "click"},
            # Add an adjacent range (28..30) -> merges with 9..27 into 9..30; then a separate range (45..48)
            {"action": "dispatch", "target": "excludeModeButton", "type": "click"},
            {"action": "dispatch", "target": "chart", "type": "mousedown", "event": {"clientX": client_x_for(28), "clientY": 150}},
            {"action": "dispatch", "target": "window", "type": "mouseup", "event": {"clientX": client_x_for(30), "clientY": 150}},
            {"action": "dispatch", "target": "excludeModeButton", "type": "click"},
            {"action": "dispatch", "target": "chart", "type": "mousedown", "event": {"clientX": client_x_for(45), "clientY": 150}},
            {"action": "dispatch", "target": "window", "type": "mouseup", "event": {"clientX": client_x_for(48), "clientY": 150}},
            {"action": "snapshot", "name": "two_ranges"},
            # Click chip text to zoom to second range
            {"action": "click_chip_zoom", "index": 1},
            {"action": "snapshot", "name": "after_chip_zoom"},
            # Remove first chip (9..30) -> original desat & pulse events return
            {"action": "click_chip_remove", "index": 0},
            {"action": "snapshot", "name": "after_remove_first"},
            # Clear all -> back to empty
            {"action": "dispatch", "target": "clearExcludedButton", "type": "click"},
            {"action": "snapshot", "name": "after_clear_all"},
        ]
        snaps = self._run_viewer(records, steps=steps)

        # Initial state: no exclusions
        self.assertEqual(snaps["initial"]["excludedEmptyDisplay"], "inline-flex")
        self.assertEqual(snaps["initial"]["clearExcludedDisplay"], "none")
        self.assertEqual(snaps["initial"]["excludedChips"], [])

        # Exclude mode activation & cancellation
        self.assertEqual(snaps["exclude_on"]["excludeModeButton"], {"active": True, "ariaPressed": "true", "disabled": False})
        self.assertEqual(snaps["exclude_on"]["canvasCursor"], "crosshair")
        self.assertEqual(snaps["after_esc"]["excludeModeButton"], {"active": False, "ariaPressed": "false", "disabled": False})
        self.assertEqual(snaps["after_esc"]["canvasCursor"], "default")
        self.assertEqual(snaps["after_second_click"]["excludeModeButton"]["active"], False)

        # Slate dashed selection box during exclude drag
        self.assertEqual(snaps["during_exclude_drag"]["selectionDiv"]["borderLeft"], "1px dashed #475569")

        # After excluding 9..27 (19 samples; overlaps 2 raw probe-out at 26..27):
        # Raw probe-out stays 7 (index 5, 26..29, 58..59) = 11.7%.
        # Excluded = 19s (31.7%, 1 range).
        # Union non-effective = 7 + 19 - 2 = 24s (40.0%).
        # Both the 4% desat event (9..21) and 6 bpm pulse event (11..21) are eliminated.
        first = snaps["after_first_exclude"]
        self.assertEqual(first["excludeModeButton"]["active"], False)
        self.assertEqual(first["canvasCursor"], "default")
        self.assertEqual(first["excludedEmptyDisplay"], "none")
        self.assertEqual(first["clearExcludedDisplay"], "inline-flex")
        self.assertEqual(first["excludedChips"], [{"text": "22:00:09\u201322:00:27 (0m 19s)"}])
        self.assertIn("<th>No-signal / probe-out</th><td>0m 7s (11.7%)</td>", first["statsHtml"])
        self.assertIn("<th>Excluded</th><td>0m 19s (31.7%, 1 range)</td>", first["statsHtml"])
        self.assertIn("<th>Non-effective (artifact)</th><td>0m 24s (40.0%)</td>", first["statsHtml"])
        self.assertIn("0 (red bands; fall of at least 4% over 10-180 s)", first["statsHtml"])
        self.assertIn("0 (amber bands; fall of at least 6 bpm over 8-180 s)", first["statsHtml"])
        self.assertEqual(len(_fill_rects(first["ops"], self.RED_BAND)), 0)
        self.assertEqual(len(_fill_rects(first["ops"], self.AMBER_BAND)), 0)

        # Excluded hatched overlay drawn behind SpO2 & HR curves
        excluded_rects = _fill_rects(first["ops"], self.EXCLUDED_PATTERN)
        self.assertEqual(len(excluded_rects), 1)
        last_excluded = max(i for i, op in enumerate(first["ops"]) if op.get("fillStyle") == self.EXCLUDED_PATTERN)
        first_spo2 = min(i for i, op in enumerate(first["ops"]) if op["op"] == "stroke" and op["strokeStyle"] == self.SPO2_COLOR)
        self.assertLess(last_excluded, first_spo2)

        # Tooltip shows (excluded) only inside excluded range
        self.assertIn("<br><em>(excluded)</em>", snaps["hover_excluded"]["tooltip"]["innerHTML"])
        self.assertNotIn("(excluded)", snaps["hover_normal"]["tooltip"]["innerHTML"])

        # Subsequent drag zoomed rather than adding a second exclusion
        self.assertEqual(snaps["after_zoom_drag"]["resetZoomDisplay"], "inline")
        self.assertEqual(len(snaps["after_zoom_drag"]["excludedChips"]), 1)

        # Adjacent merge (9..27 + 28..30 -> 9..30, 22s) + separate (45..48, 4s) = 26s, 2 ranges
        two = snaps["two_ranges"]
        self.assertEqual(two["excludedChips"], [
            {"text": "22:00:09\u201322:00:30 (0m 22s)"},
            {"text": "22:00:45\u201322:00:48 (0m 4s)"},
        ])
        self.assertIn("<th>Excluded</th><td>0m 26s (43.3%, 2 ranges)</td>", two["statsHtml"])

        # Chip zoom activates zoom window
        self.assertEqual(snaps["after_chip_zoom"]["resetZoomDisplay"], "inline")

        # Removing first chip restores both original events while keeping second chip
        after_remove = snaps["after_remove_first"]
        self.assertEqual(after_remove["excludedChips"], [{"text": "22:00:45\u201322:00:48 (0m 4s)"}])
        self.assertIn("1 (red bands; fall of at least 4% over 10-180 s)", after_remove["statsHtml"])
        self.assertIn("1 (amber bands; fall of at least 6 bpm over 8-180 s)", after_remove["statsHtml"])

        # Clear all restores empty state
        cleared = snaps["after_clear_all"]
        self.assertEqual(cleared["excludedChips"], [])
        self.assertEqual(cleared["excludedEmptyDisplay"], "inline-flex")
        self.assertEqual(cleared["clearExcludedDisplay"], "none")
        self.assertIn("<th>Excluded</th><td>0m 0s (0.0%)</td>", cleared["statsHtml"])

    def test_excluded_ranges_normalization_serialization_and_frozen_mode(self):
        records = _make_sample_recording()
        # Hydrate unsorted, reversed, out-of-bounds, overlapping, adjacent, and malformed ranges
        messy_state = {
            "version": 1,
            "state": "edited",
            "frozen": False,
            "device_id": "Alice",
            "excluded_ranges": [
                "bad",
                [None, 5],
                [50, 999],   # clamped to [50, 59]
                [21, 9],     # reversed -> [9, 21]
                [22, 24],    # adjacent to [9, 21] -> merges to [9, 24]
                [15, 20],    # contained in [9, 24]
                [-5, 2],     # clamped to [0, 2]
            ],
        }
        snaps = self._run_viewer(
            records,
            state_override=messy_state,
            steps=[
                {"action": "dispatch", "target": "excludeModeButton", "type": "click"},
                {"action": "dispatch", "target": "saveEditedButton", "type": "click"},
                {"action": "dispatch", "target": "saveReportButton", "type": "click"},
                {"action": "snapshot", "name": "after_saves"},
            ],
        )
        init = snaps["initial"]
        self.assertEqual(init["excludedChips"], [
            {"text": "22:00:00\u201322:00:02 (0m 3s)"},
            {"text": "22:00:09\u201322:00:24 (0m 16s)"},
            {"text": "22:00:50\u201322:00:59 (0m 10s)"},
        ])
        self.assertIn("0 (red bands; fall of at least 4% over 10-180 s)", init["statsHtml"])
        self.assertIn("0 (amber bands; fall of at least 6 bpm over 8-180 s)", init["statsHtml"])

        downloads = snaps["after_saves"]["savedDownloads"]
        self.assertEqual(len(downloads), 2)
        edited_html, report_html = downloads[0]["html"], downloads[1]["html"]
        self.assertIn('<span id="excludedChips"></span>', edited_html)
        self.assertIn('<button id="excludeModeButton" class="">Exclude</button>', edited_html)

        state_tag = '<script id="spo2-state" type="application/json">'
        edited_start = edited_html.index(state_tag) + len(state_tag)
        edited_state_json = edited_html[edited_start:edited_html.index("</script>", edited_start)]
        edited_state = json.loads(edited_state_json)
        self.assertEqual(edited_state["excluded_ranges"], [[0, 2], [9, 24], [50, 59]])

        report_start = report_html.index(state_tag) + len(state_tag)
        report_state_json = report_html[report_start:report_html.index("</script>", report_start)]
        report_state = json.loads(report_state_json)
        self.assertTrue(report_state["frozen"])
        self.assertEqual(report_state["excluded_ranges"], [[0, 2], [9, 24], [50, 59]])

        # Frozen report: read-only exclusions, chip zoom still works, remove/clear/exclude ignored
        frozen_snaps = self._run_viewer(
            records,
            state_override=report_state_json,
            steps=[
                {"action": "dispatch", "target": "excludeModeButton", "type": "click"},
                {"action": "click_chip_remove", "index": 0},
                {"action": "dispatch", "target": "clearExcludedButton", "type": "click"},
                {"action": "click_chip_zoom", "index": 1},
                {"action": "snapshot", "name": "after_frozen_attempts"},
            ],
        )
        frozen_init = frozen_snaps["initial"]
        self.assertTrue(frozen_init["excludeModeButton"]["disabled"])
        self.assertEqual(frozen_init["clearExcludedDisplay"], "none")
        self.assertEqual(len(frozen_init["excludedChips"]), 3)

        frozen_after = frozen_snaps["after_frozen_attempts"]
        self.assertFalse(frozen_after["excludeModeButton"]["active"])
        self.assertEqual(len(frozen_after["excludedChips"]), 3)
        self.assertEqual(frozen_after["resetZoomDisplay"], "inline")

        # Legacy #spo2-state without excluded_ranges hydrates cleanly to []
        legacy = self._run_viewer(
            records,
            state_override=json.dumps({"version": 1, "state": "edited", "frozen": False, "device_id": "Bob"}),
        )["initial"]
        self.assertEqual(legacy["excludedChips"], [])
        self.assertIn("<th>Excluded</th><td>0m 0s (0.0%)</td>", legacy["statsHtml"])

    def test_save_preserves_opened_filename_stem_and_updates_edited_id(self):
        records = _make_sample_recording()
        cases = [
            (
                "/home/user/Documents/fiedle400/user_2026-12-24T041937_2026-12-24T095634_3.html",
                None,
                "user_2026-12-24T041937_2026-12-24T095634_3_edited.html",
                "user_2026-12-24T041937_2026-12-24T095634_3_report.html",
            ),
            (
                "/home/user/Documents/fiedle400/user_2026-12-24T041937_2026-12-24T095634_3_edited.html",
                "alice",
                "alice_2026-12-24T041937_2026-12-24T095634_3_edited.html",
                "alice_2026-12-24T041937_2026-12-24T095634_3_report.html",
            ),
            (
                "/tmp/sleep_study_night1.html",
                None,
                "sleep_study_night1_edited.html",
                "sleep_study_night1_report.html",
            ),
        ]
        for pathname, new_id, expected_edited, expected_report in cases:
            steps = []
            if new_id is not None:
                steps.append({"action": "set_value", "id": "deviceIdInput", "value": new_id})
            steps.extend([
                {"action": "dispatch", "target": "saveEditedButton", "type": "click"},
                {"action": "dispatch", "target": "saveReportButton", "type": "click"},
                {"action": "snapshot", "name": "after"},
            ])
            snaps = self._run_viewer(
                records,
                device_id="user",
                options={"pickerMode": "ok", "locationPathname": pathname},
                steps=steps,
            )
            calls = snaps["after"]["pickerCalls"]
            self.assertEqual([call["suggestedName"] for call in calls], [expected_edited, expected_report])


if __name__ == "__main__":
    unittest.main()
