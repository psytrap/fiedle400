(function () {
  var records = JSON.parse(document.getElementById('spo2-data').textContent);
  // {events, summary, parameters, pulse: {events, summary, parameters}}, computed in Python (desaturation.py) for the page's initial
  // load; re-derived here in JS (detectEvents/summarizeEvents, a 1:1 port of
  // desaturation.py's detect_events/summarize) whenever the event parameters below change,
  // so the page recomputes without a server round-trip (T-025).
  var analysis = JSON.parse(document.getElementById('spo2-events').textContent);
  var initialState = {};
  var stateElement = document.getElementById('spo2-state');
  if (stateElement && stateElement.textContent) {
    try { initialState = JSON.parse(stateElement.textContent) || {}; } catch (_error) { initialState = {}; }
  }
  var resolvedDeviceId = '';
  if (typeof initialState.device_id === 'string') {
    resolvedDeviceId = initialState.device_id;
  } else if (typeof initialState.user_name === 'string') {
    resolvedDeviceId = initialState.user_name;
  } else if (typeof analysis.device_id === 'string') {
    resolvedDeviceId = analysis.device_id;
  } else if (typeof analysis.username === 'string') {
    resolvedDeviceId = analysis.username;
  }
  var state = {
    version: 1,
    state: initialState.state || 'original',
    frozen: Boolean(initialState.frozen),
    device_id: resolvedDeviceId,
    comment: typeof initialState.comment === 'string' ? initialState.comment : '',
    parameters: Object.assign({}, analysis.parameters, initialState.parameters || {}),
    pulse_parameters: Object.assign({}, analysis.pulse.parameters, initialState.pulse_parameters || {}),
    show: Object.assign(
      { spo2: true, heart_rate: true, desaturation_events: true, pulse_events: true },
      initialState.show || {}
    ),
    excluded_ranges: Array.isArray(initialState.excluded_ranges) ? initialState.excluded_ranges : [],
  };

  var deviceIdInput = document.getElementById('deviceIdInput');
  var deviceIdStatic = document.getElementById('deviceIdStatic');
  function syncDeviceId(rawId) {
    var trimmed = String(rawId || '').trim();
    state.device_id = trimmed;
    document.title = trimmed ? ('Recording - ' + trimmed) : 'fiedle400 recording';
    if (deviceIdStatic) deviceIdStatic.textContent = trimmed || 'fiedle400 recording';
  }
  if (deviceIdInput) {
    deviceIdInput.value = state.device_id;
    deviceIdInput.addEventListener('input', function (inputEvent) {
      if (state.frozen) return;
      syncDeviceId(inputEvent.target.value);
    });
  }
  syncDeviceId(state.device_id);

  var commentInput = document.getElementById('commentInput');
  var commentStatic = document.getElementById('commentStatic');
  function syncComment(rawText) {
    var text = typeof rawText === 'string' ? rawText : '';
    state.comment = text;
    if (commentInput && commentInput.value !== text) commentInput.value = text;
    if (commentStatic) {
      if (text.trim()) {
        commentStatic.textContent = text;
        if (commentStatic.classList) commentStatic.classList.remove('emptyComment');
      } else {
        commentStatic.textContent = 'None';
        if (commentStatic.classList) commentStatic.classList.add('emptyComment');
      }
    }
  }
  if (commentInput) {
    commentInput.value = state.comment;
    commentInput.addEventListener('input', function (inputEvent) {
      if (state.frozen) return;
      syncComment(inputEvent.target.value);
    });
  }
  syncComment(state.comment);

  var meta = document.getElementById('meta');
  var recordCount = records.length;
  if (recordCount === 0) {
    meta.textContent = 'No records in this recording.';
    if (state.frozen) {
      if (document.body && document.body.classList) document.body.classList.add('frozen');
      if (deviceIdInput) deviceIdInput.disabled = true;
      if (commentInput) commentInput.disabled = true;
    }
    return;
  }
  function formatTimestamp(timestamp) { return timestamp == null ? timestamp : String(timestamp).replace('T', ' '); }
  function formatSeconds(totalSeconds) {
    var minutes = Math.floor(totalSeconds / 60), seconds = totalSeconds % 60;
    return minutes + 'm ' + seconds + 's';
  }
  meta.textContent = formatTimestamp(records[0].timestamp) + ' to ' + formatTimestamp(records[recordCount - 1].timestamp) + ' -- duration ' + formatSeconds(recordCount);
  // Recorded series (spo2Series/pulseSeries) stay immutable and feed chart plotting,
  // hover tooltips, and raw No-signal / probe-out counts; effective series
  // (effectiveSpo2/effectivePulse) null-mask excluded_ranges for event detection and stats.
  var spo2Series = records.map(function (record) { return record.spo2; });
  var pulseSeries = records.map(function (record) { return record.heart_rate; });
  var rawValidSpo2Count = 0;
  for (var i = 0; i < spo2Series.length; i++) {
    var rawSpo2 = spo2Series[i];
    if (rawSpo2 !== null && rawSpo2 !== undefined && rawSpo2 >= 1 && rawSpo2 <= 100) rawValidSpo2Count++;
  }

  function normalizeExcludedRanges(ranges) {
    if (!Array.isArray(ranges) || !recordCount) return [];
    var cleaned = [];
    for (var i = 0; i < ranges.length; i++) {
      var item = ranges[i];
      if (!Array.isArray(item) || item.length !== 2) continue;
      var firstIndex = parseInt(item[0], 10), secondIndex = parseInt(item[1], 10);
      if (isNaN(firstIndex) || isNaN(secondIndex)) continue;
      var rangeStart = Math.max(0, Math.min(recordCount - 1, Math.min(firstIndex, secondIndex)));
      var rangeEnd = Math.max(0, Math.min(recordCount - 1, Math.max(firstIndex, secondIndex)));
      cleaned.push([rangeStart, rangeEnd]);
    }
    cleaned.sort(function (first, second) { return first[0] - second[0] || first[1] - second[1]; });
    var merged = [];
    for (var j = 0; j < cleaned.length; j++) {
      var currentRange = cleaned[j];
      if (merged.length && currentRange[0] <= merged[merged.length - 1][1] + 1) {
        merged[merged.length - 1][1] = Math.max(merged[merged.length - 1][1], currentRange[1]);
      } else {
        merged.push([currentRange[0], currentRange[1]]);
      }
    }
    return merged;
  }

  state.excluded_ranges = normalizeExcludedRanges(state.excluded_ranges);
  var effectiveSpo2 = spo2Series.slice();
  var effectivePulse = pulseSeries.slice();
  var excludedMask = new Uint8Array(recordCount);

  function rebuildEffectiveSeries() {
    excludedMask.fill(0);
    for (var i = 0; i < recordCount; i++) {
      effectiveSpo2[i] = spo2Series[i];
      effectivePulse[i] = pulseSeries[i];
    }
    for (var rangeIndex = 0; rangeIndex < state.excluded_ranges.length; rangeIndex++) {
      var range = state.excluded_ranges[rangeIndex];
      for (var k = range[0]; k <= range[1]; k++) {
        excludedMask[k] = 1;
        effectiveSpo2[k] = null;
        effectivePulse[k] = null;
      }
    }
  }
  rebuildEffectiveSeries();

  // BEGIN desaturation-port (extracted and run under Node by tests/test_desaturation_js_parity.py, T-027)
  // Desaturation-event detection, ported from fiedle400/desaturation.py (SPO2_FORMAT.md
  // §7.2). max_time/max_avg/oscillation stay fixed, matching SpO2 Assistant's own
  // Analyseparameter dialog, which doesn't expose them either (T-019 screenshot).
  var EVENT_MAX_TIME = 180, EVENT_MAX_AVERAGE = 2, EVENT_OSCILLATION = 1, EVENT_LOW = 0, EVENT_HIGH = 100, EVENT_INVALID = 127;

  // The pulse-rate detector is the same code on the pulse series (SPO2_FORMAT.md §7.3):
  // valid range 0..254, probe-out 255, only falls count.
  var PULSE_HIGH = 254, PULSE_INVALID = 255;

  function detectEvents(spo2, drop, minTime, high, invalid) {
    if (high === undefined) high = EVENT_HIGH;
    if (invalid === undefined) invalid = EVENT_INVALID;
    var series = spo2.map(function (value) { return (value === null || value === undefined) ? invalid : value; });
    var candidates = [];
    var fallStart = 0, fallEnd = 0;
    function finish() {
      if (fallStart && fallEnd && fallEnd - fallStart > 0) candidates.push([fallStart, fallEnd, series[fallStart], series[fallEnd]]);
      fallStart = 0; fallEnd = 0;
    }
    for (var i = 0; i < series.length; i++) {
      var value = series[i];
      if (value > high || value < EVENT_LOW) { finish(); continue; }
      if (i === 0) continue;
      var previous = series[i - 1];
      if (value > previous) {
        finish();
      } else if (value === previous) {
        if (fallStart) fallEnd = i;
      } else if (fallStart) {
        fallEnd = i;
      } else if (previous > EVENT_LOW && previous < high) {
        fallStart = i - 1; fallEnd = i;
      }
    }
    finish();

    function accepted(candidate) {
      var duration = candidate[1] - candidate[0], depth = candidate[2] - candidate[3];
      if (!duration || depth < drop || duration < minTime || duration > EVENT_MAX_TIME) return false;
      if (!(Math.floor(depth / duration) < EVENT_MAX_AVERAGE)) return false;
      for (var k = candidate[0]; k <= candidate[1]; k++) { if (!(series[k] >= EVENT_LOW && series[k] <= high)) return false; }
      return true;
    }

    var events = [];
    if (!candidates.length) return events;
    var current = candidates[0].slice();
    for (var j = 1; j < candidates.length; j++) {
      var next = candidates[j];
      if (next[2] - current[3] <= EVENT_OSCILLATION && next[3] < current[3] && next[2] < current[2] && next[0] - current[1] <= minTime) {
        current[1] = next[1]; current[3] = next[3];
      } else {
        if (accepted(current)) events.push(current);
        current = next.slice();
      }
    }
    if (accepted(current)) events.push(current);
    return events.map(function (event) { return { start: event[0], nadir: event[1], from_percent: event[2], to_percent: event[3] }; });
  }

  // Python's round(x, n): nearest, exact ties to even (Math.round is half-up and
  // value * 100 is inexact). toFixed is exact; a tie is a value whose exact decimal
  // expansion is the kept digits, a 5 and nothing else.
  function pyRound(value, digits) {
    var fixedText = Math.abs(value).toFixed(digits + 40);
    var cutIndex = fixedText.length - 40;
    var roundedDown = Number(fixedText.slice(0, cutIndex)), roundedUp = Number(Math.abs(value).toFixed(digits));
    var result = roundedUp;
    if (fixedText.slice(cutIndex) === '5' + new Array(40).join('0') && Number(fixedText.slice(cutIndex - 1, cutIndex)) % 2 === 0) result = roundedDown;
    return value < 0 ? -result : result;
  }
  function round2(value) { return pyRound(value, 2); }
  function round1(value) { return pyRound(value, 1); }
  function sum(items, valueOf) { return items.reduce(function (total, item) { return total + valueOf(item); }, 0); }

  function summarizeEvents(spo2, events, criteria) {
    var valid = [];
    for (var i = 0; i < spo2.length; i++) {
      var value = spo2[i];
      if (value !== null && value !== undefined && value >= 1 && value <= 100) valid.push(i);
    }
    var out = { samples: spo2.length, valid_samples: valid.length, total_event: events.length };
    if (!spo2.length) return out;
    var hours = spo2.length / 3600.0;
    out.index_per_hour = round2(events.length / hours);
    out.adjusted_index_per_hour = valid.length ? round2(events.length / (valid.length / 3600.0)) : null;
    out.artifact_percent = round2(100.0 * (spo2.length - valid.length) / spo2.length);
    out.average_low_spo2 = events.length ? round2(sum(events, function (event) { return event.to_percent; }) / events.length) : null;
    var low = events.filter(function (event) { return event.to_percent < criteria; });
    out.events_below_criteria = low.length;
    out.average_low_spo2_below_criteria = low.length ? round2(sum(low, function (event) { return event.to_percent; }) / low.length) : null;
    // "Time (min) <criteria" (SPO2_FORMAT.md Sec7.1), same valid samples as the rest of
    // this report -- not a separately-filtered count (T-044).
    out.time_below_criteria_seconds = valid.filter(function (i) { return spo2[i] < criteria; }).length;
    out.average_event_duration_seconds = events.length ? round1(sum(events, function (event) { return event.nadir - event.start; }) / events.length) : null;
    var inside = {};
    events.forEach(function (event) { for (var k = event.start; k <= event.nadir; k++) inside[k] = true; });
    var basal = valid.filter(function (i) { return !inside[i]; }).map(function (i) { return spo2[i]; });
    out.basal_spo2 = basal.length ? round2(sum(basal, function (value) { return value; }) / basal.length) : null;
    return out;
  }

  // Pulse-channel report values, ported from desaturation.summarize_pulse (valid pulse 1..250).
  function summarizePulse(pulse, events) {
    var valid = 0;
    for (var i = 0; i < pulse.length; i++) {
      var value = pulse[i];
      if (value !== null && value !== undefined && value >= 1 && value <= 250) valid++;
    }
    var out = { samples: pulse.length, valid_samples: valid, total_event: events.length };
    if (!pulse.length) return out;
    out.index_per_hour = round2(events.length / (pulse.length / 3600.0));
    out.adjusted_index_per_hour = valid ? round2(events.length / (valid / 3600.0)) : null;
    out.artifact_percent = round2(100.0 * (pulse.length - valid) / pulse.length);
    out.average_event_duration_seconds = events.length ? round1(sum(events, function (event) { return event.nadir - event.start; }) / events.length) : null;
    return out;
  }
  // END desaturation-port

  function renderFrozenParameters() {
    var summaryElement = document.getElementById('frozenParametersSummary');
    if (!summaryElement) return;
    summaryElement.textContent =
      'Analysis parameters \u2014 Desaturation: fall \u2265 ' + analysis.parameters.drop + '% over ' +
      analysis.parameters.min_time + '\u2013' + analysis.parameters.max_time + ' s (severe < ' +
      analysis.parameters.criteria + '%); Pulse-rate: fall \u2265 ' + analysis.pulse.parameters.drop +
      ' bpm over ' + analysis.pulse.parameters.min_time + '\u2013' + analysis.pulse.parameters.max_time + ' s.';
  }

  function recomputeEvents() {
    if (state.frozen) return;
    var drop = parseFloat(document.getElementById('dropPercent').value);
    var minTime = parseInt(document.getElementById('minimumTime').value, 10);
    var criteria = parseFloat(document.getElementById('criteriaLevel').value);
    if (isNaN(drop) || drop < 1 || drop > 20) return;
    if (isNaN(minTime) || minTime < 1 || minTime > EVENT_MAX_TIME) return;
    if (isNaN(criteria) || criteria < 1 || criteria > 99) return;
    var events = detectEvents(effectiveSpo2, drop, minTime);
    analysis.events = events;
    analysis.summary = summarizeEvents(effectiveSpo2, events, criteria);
    analysis.parameters = { drop: drop, min_time: minTime, max_time: EVENT_MAX_TIME, criteria: criteria };
    state.parameters = analysis.parameters;
    renderFrozenParameters();
    stats(); render();
  }

  function recomputePulse() {
    if (state.frozen) return;
    var drop = parseFloat(document.getElementById('pulseDropBpm').value);
    var minTime = parseInt(document.getElementById('pulseMinimumTime').value, 10);
    if (isNaN(drop) || drop < 2 || drop > 20) return;
    if (isNaN(minTime) || minTime < 1 || minTime > EVENT_MAX_TIME) return;
    var events = detectEvents(effectivePulse, drop, minTime, PULSE_HIGH, PULSE_INVALID);
    analysis.pulse = {
      events: events,
      summary: summarizePulse(effectivePulse, events),
      parameters: { drop: drop, min_time: minTime, max_time: EVENT_MAX_TIME },
    };
    state.pulse_parameters = analysis.pulse.parameters;
    renderFrozenParameters();
    stats(); render();
  }

  // Hydrate analysis parameters and exclusions from #spo2-state; recompute if they differ from #spo2-events.
  if (
    state.excluded_ranges.length > 0 ||
    state.parameters.drop !== analysis.parameters.drop ||
    state.parameters.min_time !== analysis.parameters.min_time ||
    state.parameters.criteria !== analysis.parameters.criteria
  ) {
    var hydratedEvents = detectEvents(effectiveSpo2, state.parameters.drop, state.parameters.min_time);
    analysis.events = hydratedEvents;
    analysis.summary = summarizeEvents(effectiveSpo2, hydratedEvents, state.parameters.criteria);
    analysis.parameters = {
      drop: state.parameters.drop,
      min_time: state.parameters.min_time,
      max_time: EVENT_MAX_TIME,
      criteria: state.parameters.criteria,
    };
  }
  state.parameters = analysis.parameters;

  if (
    state.excluded_ranges.length > 0 ||
    state.pulse_parameters.drop !== analysis.pulse.parameters.drop ||
    state.pulse_parameters.min_time !== analysis.pulse.parameters.min_time
  ) {
    var hydratedPulseEvents = detectEvents(
      effectivePulse, state.pulse_parameters.drop, state.pulse_parameters.min_time, PULSE_HIGH, PULSE_INVALID
    );
    analysis.pulse = {
      events: hydratedPulseEvents,
      summary: summarizePulse(effectivePulse, hydratedPulseEvents),
      parameters: {
        drop: state.pulse_parameters.drop,
        min_time: state.pulse_parameters.min_time,
        max_time: EVENT_MAX_TIME,
      },
    };
  }
  state.pulse_parameters = analysis.pulse.parameters;

  document.getElementById('dropPercent').value = analysis.parameters.drop;
  document.getElementById('minimumTime').value = analysis.parameters.min_time;
  document.getElementById('criteriaLevel').value = analysis.parameters.criteria;
  document.getElementById('pulseDropBpm').value = analysis.pulse.parameters.drop;
  document.getElementById('pulseMinimumTime').value = analysis.pulse.parameters.min_time;
  ['dropPercent', 'minimumTime', 'criteriaLevel'].forEach(function (id) {
    document.getElementById(id).addEventListener('input', recomputeEvents);
  });
  ['pulseDropBpm', 'pulseMinimumTime'].forEach(function (id) {
    document.getElementById(id).addEventListener('input', recomputePulse);
  });
  renderFrozenParameters();

  // Fixed ranges so different recordings are visually comparable, not
  // auto-scaled per file. SpO2 50-100% (below 50 is clamped, not expected
  // in practice); heart rate 30-220 bpm, a generic pulse-oximeter display
  // range covering rest through heavy exertion.
  var SPO2_LOW = 50, SPO2_HIGH = 100;
  var HEART_RATE_LOW = 30, HEART_RATE_HIGH = 220;
  var show = {
    spo2: state.show.spo2 !== false,
    heart_rate: state.show.heart_rate !== false,
    desaturation_events: state.show.desaturation_events !== false,
    pulse_events: state.show.pulse_events !== false,
  };
  state.show = show;
  document.getElementById('showSpo2').checked = show.spo2;
  document.getElementById('showHeartRate').checked = show.heart_rate;
  document.getElementById('showDesaturationEvents').checked = show.desaturation_events;
  document.getElementById('showPulseEvents').checked = show.pulse_events;

  var canvas = document.getElementById('chart');
  var context = canvas.getContext('2d');
  var tooltip = document.getElementById('tooltip');
  var resetButton = document.getElementById('resetZoom');
  var excludedHatchPattern = null;
  var excludeActive = false;
  var excludeModeButton = document.getElementById('excludeModeButton');
  var excludedEmpty = document.getElementById('excludedEmpty');
  var excludedChips = document.getElementById('excludedChips');
  var clearExcludedButton = document.getElementById('clearExcludedButton');

  function setExcludeActive(active) {
    excludeActive = Boolean(active) && !state.frozen;
    if (excludeModeButton) {
      if (excludeModeButton.classList) {
        if (excludeActive) excludeModeButton.classList.add('active');
        else excludeModeButton.classList.remove('active');
      }
      excludeModeButton.setAttribute('aria-pressed', excludeActive ? 'true' : 'false');
    }
    canvas.style.cursor = excludeActive ? 'crosshair' : 'default';
  }
  if (excludeModeButton) {
    excludeModeButton.addEventListener('click', function () { setExcludeActive(!excludeActive); });
  }
  window.addEventListener('keydown', function (keyEvent) {
    if (keyEvent.key === 'Escape' && excludeActive) setExcludeActive(false);
  });

  function applyExcludedChanges() {
    state.excluded_ranges = normalizeExcludedRanges(state.excluded_ranges);
    rebuildEffectiveSeries();
    var events = detectEvents(effectiveSpo2, analysis.parameters.drop, analysis.parameters.min_time);
    analysis.events = events;
    analysis.summary = summarizeEvents(effectiveSpo2, events, analysis.parameters.criteria);
    var pulseEvents = detectEvents(
      effectivePulse, analysis.pulse.parameters.drop, analysis.pulse.parameters.min_time, PULSE_HIGH, PULSE_INVALID
    );
    analysis.pulse.events = pulseEvents;
    analysis.pulse.summary = summarizePulse(effectivePulse, pulseEvents);
    renderExcludedChips();
    renderFrozenParameters();
    stats();
    render();
  }

  function renderExcludedChips() {
    var ranges = state.excluded_ranges;
    if (excludedEmpty) excludedEmpty.style.display = ranges.length ? 'none' : 'inline-flex';
    if (clearExcludedButton) clearExcludedButton.style.display = (!state.frozen && ranges.length) ? 'inline-flex' : 'none';
    if (!excludedChips) return;
    excludedChips.innerHTML = '';
    if (Array.isArray(excludedChips.children)) excludedChips.children.length = 0;
    ranges.forEach(function (range, rangeIndex) {
      var chip = document.createElement('span');
      chip.className = 'excludedChip';
      var zoomButton = document.createElement('button');
      zoomButton.type = 'button';
      zoomButton.className = 'chipZoom';
      zoomButton.title = 'Zoom to this excluded range';
      var durationSeconds = range[1] - range[0] + 1;
      zoomButton.textContent =
        formatTime(records[range[0]].timestamp) + '\u2013' +
        formatTime(records[range[1]].timestamp) + ' (' + formatSeconds(durationSeconds) + ')';
      zoomButton.addEventListener('click', function () {
        var paddingSeconds = Math.max(30, Math.round(durationSeconds * 0.25));
        viewStart = Math.max(0, range[0] - paddingSeconds);
        viewEnd = Math.min(recordCount - 1, range[1] + paddingSeconds);
        render();
      });
      chip.appendChild(zoomButton);
      var removeButton = document.createElement('button');
      removeButton.type = 'button';
      removeButton.className = 'chipRemove';
      removeButton.setAttribute('aria-label', 'Remove excluded range');
      removeButton.textContent = '\u00d7';
      removeButton.addEventListener('click', function () {
        if (state.frozen) return;
        state.excluded_ranges.splice(rangeIndex, 1);
        applyExcludedChanges();
      });
      chip.appendChild(removeButton);
      excludedChips.appendChild(chip);
    });
  }
  if (clearExcludedButton) {
    clearExcludedButton.addEventListener('click', function () {
      if (state.frozen) return;
      state.excluded_ranges = [];
      applyExcludedChanges();
    });
  }
  var paddingLeft = 50, paddingRight = 55, paddingTop = 20, paddingBottom = 34;

  // Zoom window: [viewStart, viewEnd] indices into `records`, inclusive.
  // Horizontal-only responsiveness: canvas width follows the container;
  // height is fixed (set via the height="420" attribute), never stretched.
  var viewStart = 0, viewEnd = recordCount - 1;
  var layout = null; // recomputed by render(): {cssWidth, plotWidth, plotHeight, paddingLeft, paddingTop, paddingBottom, xPosition, visibleStart, visibleEnd, count}

  function clamp(value, low, high) { return Math.max(low, Math.min(high, value)); }

  function formatTime(timestamp) {
    var separator = String(timestamp).indexOf('T');
    return separator === -1 ? String(timestamp) : String(timestamp).slice(separator + 1);
  }

  var CSS_HEIGHT = canvas.height; // fixed CSS height, read once; never changed by resize
                                   // (horizontal-only stretch) -- must not be re-read from
                                   // canvas.height after the first render, since that attribute
                                   // gets overwritten with the DPR-scaled pixel buffer size below.
  function render() {
    var cssWidth = canvas.parentElement.clientWidth;
    var cssHeight = CSS_HEIGHT;
    var pixelRatio = window.devicePixelRatio || 1;
    // Both the pixel buffer (canvas.width/height) and the CSS display size
    // must be set for a sharp, correctly-clipped render at any DPR -- scaling
    // only the width here previously left the buffer too short vertically,
    // silently clipping anything below CSS y ~= cssHeight / pixelRatio (the x-axis
    // time labels included).
    canvas.width = cssWidth * pixelRatio;
    canvas.height = cssHeight * pixelRatio;
    canvas.style.width = cssWidth + 'px';
    canvas.style.height = cssHeight + 'px';
    context.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
    context.clearRect(0, 0, cssWidth, cssHeight);

    var plotWidth = cssWidth - paddingLeft - paddingRight, plotHeight = cssHeight - paddingTop - paddingBottom;
    var visibleStart = viewStart, visibleEnd = viewEnd, count = visibleEnd - visibleStart + 1;

    function xPosition(index) { return paddingLeft + (count <= 1 ? 0 : ((index - visibleStart) / (count - 1)) * plotWidth); }
    function ySpo2(value) { return paddingTop + (1 - (clamp(value, SPO2_LOW, SPO2_HIGH) - SPO2_LOW) / (SPO2_HIGH - SPO2_LOW)) * plotHeight; }
    function yHeartRate(value) { return paddingTop + (1 - (clamp(value, HEART_RATE_LOW, HEART_RATE_HIGH) - HEART_RATE_LOW) / (HEART_RATE_HIGH - HEART_RATE_LOW)) * plotHeight; }

    layout = { cssWidth: cssWidth, plotWidth: plotWidth, plotHeight: plotHeight, paddingLeft: paddingLeft, paddingTop: paddingTop, paddingBottom: paddingBottom, xPosition: xPosition, visibleStart: visibleStart, visibleEnd: visibleEnd, count: count };

    // Axes
    context.strokeStyle = '#ccc';
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(paddingLeft, paddingTop); context.lineTo(paddingLeft, paddingTop + plotHeight); context.lineTo(paddingLeft + plotWidth, paddingTop + plotHeight);
    context.stroke();

    // Horizontal gridlines + SpO2 labels (left)
    context.font = '11px sans-serif';
    context.strokeStyle = '#eee';
    context.fillStyle = '#2b6cb0';
    for (var spo2Tick = SPO2_LOW; spo2Tick <= SPO2_HIGH; spo2Tick += 10) {
      var spo2TickY = ySpo2(spo2Tick);
      context.beginPath(); context.moveTo(paddingLeft, spo2TickY); context.lineTo(paddingLeft + plotWidth, spo2TickY); context.stroke();
      if (show.spo2) context.fillText(spo2Tick + '%', 4, spo2TickY + 4);
    }

    // Heart-rate labels (right), skipping any that would overlap
    context.fillStyle = '#c05621';
    var lastLabelY = null;
    for (var heartRateTick = HEART_RATE_LOW; show.heart_rate && heartRateTick <= HEART_RATE_HIGH; heartRateTick += 40) {
      var heartRateTickY = yHeartRate(heartRateTick);
      if (lastLabelY !== null && Math.abs(heartRateTickY - lastLabelY) < 14) continue;
      context.fillText(Math.round(heartRateTick) + '', paddingLeft + plotWidth + 6, heartRateTickY + 4);
      lastLabelY = heartRateTickY;
    }

    // X-axis time ticks: ~6 evenly spaced across the visible range
    var tickCount = Math.min(6, count);
    context.fillStyle = '#666';
    context.textAlign = 'center';
    for (var tick = 0; tick < tickCount; tick++) {
      var tickIndex = visibleStart + Math.round((tick / Math.max(1, tickCount - 1)) * (count - 1));
      var tickX = xPosition(tickIndex);
      context.strokeStyle = '#f2f2f2';
      context.beginPath(); context.moveTo(tickX, paddingTop); context.lineTo(tickX, paddingTop + plotHeight); context.stroke();
      context.fillText(formatTime(records[tickIndex].timestamp), tickX, paddingTop + plotHeight + 16);
    }
    context.textAlign = 'left';

    function drawSeries(key, color, yPosition) {
      context.strokeStyle = color;
      context.lineWidth = 1.5;
      context.beginPath();
      var drawing = false;
      for (var i = visibleStart; i <= visibleEnd; i++) {
        var value = records[i][key];
        if (value === null || value === undefined) { drawing = false; continue; }
        var pointX = xPosition(i), pointY = yPosition(value);
        if (!drawing) { context.moveTo(pointX, pointY); drawing = true; } else { context.lineTo(pointX, pointY); }
      }
      context.stroke();
    }

    // No-signal / probe-out periods: subtle grey bands behind event bands and series lines,
    // using the same 1..100 SpO2 validity rule as summarizeEvents (P067).
    context.fillStyle = 'rgba(160,160,160,0.22)';
    var noSignalStart = null;
    for (var i = visibleStart; i <= visibleEnd; i++) {
      var spo2Value = records[i].spo2;
      var isNoSignal = spo2Value === null || spo2Value === undefined || spo2Value < 1 || spo2Value > 100;
      if (isNoSignal) {
        if (noSignalStart === null) noSignalStart = i;
      } else if (noSignalStart !== null) {
        var gapStart = xPosition(noSignalStart), gapEnd = xPosition(i - 1);
        context.fillRect(gapStart, paddingTop, Math.max(2, gapEnd - gapStart), plotHeight);
        noSignalStart = null;
      }
    }
    if (noSignalStart !== null) {
      var trailingStart = xPosition(noSignalStart), trailingEnd = xPosition(visibleEnd);
      context.fillRect(trailingStart, paddingTop, Math.max(2, trailingEnd - trailingStart), plotHeight);
    }

    // Desaturation events (SpO2 Assistant's method): shaded from the start of the fall to the nadir.
    if (show.spo2 && show.desaturation_events) {
      context.fillStyle = 'rgba(197,48,48,0.18)';
      analysis.events.forEach(function (event) {
        if (event.nadir < visibleStart || event.start > visibleEnd) return;
        var bandStart = xPosition(Math.max(event.start, visibleStart)), bandEnd = xPosition(Math.min(event.nadir, visibleEnd));
        context.fillRect(bandStart, paddingTop, Math.max(2, bandEnd - bandStart), plotHeight);
      });
    }

    // Pulse-rate events (falls only): amber bands, drawn with the heart-rate series.
    if (show.heart_rate && show.pulse_events) {
      context.fillStyle = 'rgba(214,158,46,0.28)';
      analysis.pulse.events.forEach(function (event) {
        if (event.nadir < visibleStart || event.start > visibleEnd) return;
        var bandStart = xPosition(Math.max(event.start, visibleStart)), bandEnd = xPosition(Math.min(event.nadir, visibleEnd));
        context.fillRect(bandStart, paddingTop, Math.max(2, bandEnd - bandStart), plotHeight);
      });
    }

    // User-excluded ranges (P023): hatched slate-grey overlay drawn behind raw series curves.
    if (state.excluded_ranges.length) {
      if (!excludedHatchPattern && typeof context.createPattern === 'function') {
        var tile = document.createElement('canvas');
        tile.width = 10; tile.height = 10;
        var tileContext = tile.getContext && tile.getContext('2d');
        if (tileContext) {
          tileContext.fillStyle = 'rgba(100,116,139,0.16)';
          tileContext.fillRect(0, 0, 10, 10);
          tileContext.strokeStyle = 'rgba(71,85,105,0.42)';
          tileContext.lineWidth = 1.25;
          tileContext.beginPath();
          tileContext.moveTo(-2, 10); tileContext.lineTo(10, -2);
          tileContext.moveTo(0, 12); tileContext.lineTo(12, 0);
          tileContext.stroke();
          excludedHatchPattern = context.createPattern(tile, 'repeat');
        }
      }
      state.excluded_ranges.forEach(function (range) {
        if (range[1] < visibleStart || range[0] > visibleEnd) return;
        var bandStart = xPosition(Math.max(range[0], visibleStart));
        var bandEnd = xPosition(Math.min(range[1], visibleEnd));
        var bandWidth = Math.max(3, bandEnd - bandStart);
        context.fillStyle = excludedHatchPattern || 'rgba(100,116,139,0.28)';
        context.fillRect(bandStart, paddingTop, bandWidth, plotHeight);
        context.strokeStyle = 'rgba(71,85,105,0.65)';
        context.lineWidth = 1;
        context.beginPath();
        context.moveTo(bandStart, paddingTop); context.lineTo(bandStart, paddingTop + plotHeight);
        context.moveTo(bandStart + bandWidth, paddingTop); context.lineTo(bandStart + bandWidth, paddingTop + plotHeight);
        context.stroke();
      });
    }

    if (show.spo2) drawSeries('spo2', '#2b6cb0', ySpo2);
    if (show.heart_rate) drawSeries('heart_rate', '#c05621', yHeartRate);

    resetButton.style.display = (visibleStart === 0 && visibleEnd === recordCount - 1) ? 'none' : 'inline';
  }

  function nearestIndex(mouseX) {
    if (!layout) return null;
    var fraction = clamp((mouseX - layout.paddingLeft) / layout.plotWidth, 0, 1);
    return clamp(layout.visibleStart + Math.round(fraction * (layout.count - 1)), layout.visibleStart, layout.visibleEnd);
  }

  // Hover tooltip: shows the exact reading at the nearest point.
  canvas.addEventListener('mousemove', function (mouseEvent) {
    if (dragStartX !== null) { handleDrag(mouseEvent); return; }
    var rect = canvas.getBoundingClientRect();
    var pointerX = mouseEvent.clientX - rect.left;
    var index = nearestIndex(pointerX);
    if (index === null) return;
    var record = records[index];
    tooltip.style.display = 'block';
    tooltip.style.left = (pointerX + 12) + 'px';
    tooltip.style.top = (mouseEvent.clientY - rect.top - 10) + 'px';
    tooltip.innerHTML = formatTime(record.timestamp) +
      (show.spo2 ? '<br>SpO2: ' + (record.spo2 === null ? '--' : record.spo2 + '%') : '') +
      (show.heart_rate ? '<br>HR: ' + (record.heart_rate === null ? '--' : record.heart_rate + ' bpm') : '') +
      (excludedMask[index] ? '<br><em>(excluded)</em>' : '');
  });
  canvas.addEventListener('mouseleave', function () { tooltip.style.display = 'none'; });

  // Click-drag to zoom into a horizontal range; reset link restores the full view.
  var dragStartX = null, dragStartIndex = null;
  var selectionDiv = document.createElement('div');
  selectionDiv.id = 'zoomSelection';
  selectionDiv.style.cssText = 'position:absolute;top:0;bottom:0;background:rgba(43,108,176,0.12);border-left:1px solid #2b6cb0;border-right:1px solid #2b6cb0;display:none;pointer-events:none;';
  document.getElementById('chartWrapper').appendChild(selectionDiv);

  canvas.addEventListener('mousedown', function (mouseEvent) {
    var rect = canvas.getBoundingClientRect();
    dragStartX = mouseEvent.clientX - rect.left;
    dragStartIndex = nearestIndex(dragStartX);
    if (excludeActive && !state.frozen) {
      selectionDiv.style.background = 'rgba(71,85,105,0.22)';
      selectionDiv.style.borderLeft = '1px dashed #475569';
      selectionDiv.style.borderRight = '1px dashed #475569';
    } else {
      selectionDiv.style.background = 'rgba(43,108,176,0.12)';
      selectionDiv.style.borderLeft = '1px solid #2b6cb0';
      selectionDiv.style.borderRight = '1px solid #2b6cb0';
    }
    selectionDiv.style.display = 'block';
    selectionDiv.style.left = dragStartX + 'px';
    selectionDiv.style.width = '0px';
  });

  function handleDrag(mouseEvent) {
    var rect = canvas.getBoundingClientRect();
    var pointerX = mouseEvent.clientX - rect.left;
    var left = Math.min(dragStartX, pointerX), width = Math.abs(pointerX - dragStartX);
    selectionDiv.style.left = left + 'px';
    selectionDiv.style.width = width + 'px';
  }

  window.addEventListener('mouseup', function (mouseEvent) {
    if (dragStartX === null) return;
    var rect = canvas.getBoundingClientRect();
    var pointerX = clamp(mouseEvent.clientX - rect.left, 0, rect.width);
    var endIndex = nearestIndex(pointerX);
    selectionDiv.style.display = 'none';
    var dragged = Math.abs(pointerX - dragStartX) > 6; // ignore accidental tiny drags (treat as a click)
    dragStartX = null;
    if (dragged && endIndex !== null && dragStartIndex !== null && endIndex !== dragStartIndex) {
      var rangeStart = Math.min(dragStartIndex, endIndex);
      var rangeEnd = Math.max(dragStartIndex, endIndex);
      if (excludeActive && !state.frozen) {
        state.excluded_ranges.push([rangeStart, rangeEnd]);
        setExcludeActive(false);
        applyExcludedChanges();
      } else {
        viewStart = rangeStart;
        viewEnd = rangeEnd;
        render();
      }
    }
  });

  resetButton.addEventListener('click', function () {
    viewStart = 0; viewEnd = recordCount - 1;
    render();
  });

  window.addEventListener('resize', render); // horizontal-only: render() keeps height fixed

  // Session statistics, computed over the whole recording regardless of zoom.
  function stats() {
    // effectiveSpo2 / effectivePulse reflect user exclusions while leaving raw series intact.
    // Min and max are a loop: spreading 125k+ values into one call throws RangeError (T-115 #1).
    function present(value) { return value !== null && value !== undefined; }
    var spo2Readings = effectiveSpo2.filter(present);
    var heartRateReadings = effectivePulse.filter(present);
    var summary = analysis.summary;
    function average(values) { return values.length ? (values.reduce(function (total, value) { return total + value; }, 0) / values.length) : null; }
    function lowest(values) { return values.reduce(function (low, value) { return value < low ? value : low; }, Infinity); }
    function highest(values) { return values.reduce(function (high, value) { return value > high ? value : high; }, -Infinity); }
    var excludedSeconds = state.excluded_ranges.reduce(function (total, range) { return total + (range[1] - range[0] + 1); }, 0);
    var excludedText = formatSeconds(excludedSeconds) + ' (' + (100 * excludedSeconds / recordCount).toFixed(1) + '%' +
      (state.excluded_ranges.length ? (', ' + state.excluded_ranges.length + (state.excluded_ranges.length === 1 ? ' range' : ' ranges')) : '') + ')';
    // Raw "No-signal / probe-out" counts only raw invalid SpO2 samples (1..100);
    // "Non-effective (artifact)" comes from analysis.summary (union of probe-out and excluded).
    var rows = [
      ['__group__', 'Recording'],
      ['Duration', formatSeconds(recordCount) + ' (' + recordCount + ' records)'],
      ['SpO2 min / avg / max', spo2Readings.length ? lowest(spo2Readings) + '% / ' + average(spo2Readings).toFixed(1) + '% / ' + highest(spo2Readings) + '%' : 'n/a'],
      ['Heart rate min / avg / max', heartRateReadings.length ? lowest(heartRateReadings) + ' / ' + average(heartRateReadings).toFixed(1) + ' / ' + highest(heartRateReadings) + ' bpm' : 'n/a'],
      ['No-signal / probe-out', formatSeconds(recordCount - rawValidSpo2Count) + ' (' + (100 * (recordCount - rawValidSpo2Count) / recordCount).toFixed(1) + '%)'],
      ['Excluded', excludedText],
      ['Non-effective (artifact)', formatSeconds(recordCount - summary.valid_samples) + ' (' + summary.artifact_percent.toFixed(1) + '%)'],
    ];
    function formatOneDecimal(value, unit) { return value === null || value === undefined ? 'n/a' : value.toFixed(1) + unit; }
    rows.push(
      ['__group__', 'Desaturation analysis'],
      ['Event index', formatOneDecimal(summary.index_per_hour, ' /hr') + ' (adjusted ' + formatOneDecimal(summary.adjusted_index_per_hour, ' /hr') + ')'],
      ['Desaturation events', summary.total_event + ' (red bands; fall of at least ' + analysis.parameters.drop + '% over ' + analysis.parameters.min_time + '-' + analysis.parameters.max_time + ' s)'],
      ['Events below ' + analysis.parameters.criteria + '%', summary.events_below_criteria + (summary.average_low_spo2_below_criteria === null ? '' : ' (average low ' + formatOneDecimal(summary.average_low_spo2_below_criteria, '%') + ')')],
      ['Average lowest SpO2 of events', formatOneDecimal(summary.average_low_spo2, '%')],
      ['Basal SpO2', formatOneDecimal(summary.basal_spo2, '%') + ' (mean outside the event falls, as SpO2 Assistant computes it)'],
      ['Time below ' + analysis.parameters.criteria + '% SpO2', formatSeconds(summary.time_below_criteria_seconds) + (summary.valid_samples ? ' (' + (100 * summary.time_below_criteria_seconds / summary.valid_samples).toFixed(1) + '% of valid readings)' : '')]
    );
    var pulseSummary = analysis.pulse.summary, pulseParameters = analysis.pulse.parameters;
    rows.push(
      ['__group__', 'Pulse-rate analysis'],
      ['Event index', formatOneDecimal(pulseSummary.index_per_hour, ' /hr') + ' (adjusted ' + formatOneDecimal(pulseSummary.adjusted_index_per_hour, ' /hr') + ')'],
      ['Pulse-rate events', pulseSummary.total_event + ' (amber bands; fall of at least ' + pulseParameters.drop + ' bpm over ' + pulseParameters.min_time + '-' + pulseParameters.max_time + ' s)'],
      ['Average event duration', formatOneDecimal(pulseSummary.average_event_duration_seconds, ' s')]
    );
    var table = document.getElementById('stats');
    table.innerHTML = rows.map(function (row) {
      if (row[0] === '__group__') return '<tr><th colspan="2" class="statsGroup">' + row[1] + '</th></tr>';
      return '<tr><th>' + row[0] + '</th><td>' + row[1] + '</td></tr>';
    }).join('');
  }

  document.getElementById('showSpo2').addEventListener('change', function (changeEvent) {
    show.spo2 = changeEvent.target.checked; render();
  });
  document.getElementById('showHeartRate').addEventListener('change', function (changeEvent) {
    show.heart_rate = changeEvent.target.checked; render();
  });
  document.getElementById('showDesaturationEvents').addEventListener('change', function (changeEvent) {
    show.desaturation_events = changeEvent.target.checked; render();
  });
  document.getElementById('showPulseEvents').addEventListener('change', function (changeEvent) {
    show.pulse_events = changeEvent.target.checked; render();
  });
  // Print uses the browser's own dialog; the canvas is redrawn at the print
  // width first (see the @media print rules above).
  document.getElementById('printButton').addEventListener('click', function () { window.print(); });
  window.addEventListener('beforeprint', render);
  window.addEventListener('afterprint', render);

  // Clean HTML serialization & client-side save (Original / _edited / _report, P145).
  function sanitizeFilenamePrefix(name) {
    var cleaned = String(name || '').trim()
      .replace(/[\\/:*?"<>|\s]+/g, '_')
      .replace(/^[_ .]+|[_ .]+$/g, '');
    return cleaned || 'fiedle400';
  }

  function pad2(number) { return (number < 10 ? '0' : '') + number; }

  function formatIsoStamp(timestamp) {
    if (typeof timestamp !== 'string') return null;
    var match = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2}):(\d{2})/.exec(timestamp.trim());
    return match ? (match[1] + 'T' + match[2] + match[3] + match[4]) : null;
  }

  function recordingTimestampSpan() {
    var firstStamp = null;
    var lastStamp = null;
    for (var i = 0; i < records.length; i++) {
      var stamp = formatIsoStamp(records[i] && records[i].timestamp);
      if (stamp) {
        if (!firstStamp) firstStamp = stamp;
        lastStamp = stamp;
      }
    }
    if (firstStamp && lastStamp) return firstStamp + '_' + lastStamp;
    var now = new Date();
    return 'download_' + now.getFullYear() + '-' + pad2(now.getMonth() + 1) + '-' + pad2(now.getDate()) +
      'T' + pad2(now.getHours()) + pad2(now.getMinutes()) + pad2(now.getSeconds());
  }

  var initialDeviceIdPrefix = sanitizeFilenamePrefix(state.device_id);

  function openedFileBaseStem() {
    var pathname = (typeof window !== 'undefined' && window.location && window.location.pathname) ? String(window.location.pathname) : '';
    if (!pathname) return '';
    var basename = pathname.replace(/^.*[\\/]/, '');
    try { basename = decodeURIComponent(basename); } catch (_error) {}
    if (!/\.html?$/i.test(basename)) return '';
    return basename.replace(/\.html?$/i, '').replace(/(?:_edited|_report)$/i, '');
  }

  function suggestedFilename(frozen) {
    var suffix = (frozen ? '_report' : '_edited') + '.html';
    var currentPrefix = sanitizeFilenamePrefix(state.device_id);
    var stem = openedFileBaseStem();
    if (stem) {
      if (currentPrefix !== initialDeviceIdPrefix && stem.indexOf(initialDeviceIdPrefix + '_') === 0) {
        stem = currentPrefix + stem.slice(initialDeviceIdPrefix.length);
      }
      return stem + suffix;
    }
    return currentPrefix + '_' + recordingTimestampSpan() + suffix;
  }

  function buildNextState(frozen) {
    return {
      version: 1,
      state: frozen ? 'report' : 'edited',
      frozen: Boolean(frozen),
      device_id: state.device_id,
      comment: state.comment,
      parameters: {
        drop: analysis.parameters.drop,
        min_time: analysis.parameters.min_time,
        max_time: analysis.parameters.max_time,
        criteria: analysis.parameters.criteria,
      },
      pulse_parameters: {
        drop: analysis.pulse.parameters.drop,
        min_time: analysis.pulse.parameters.min_time,
        max_time: analysis.pulse.parameters.max_time,
      },
      show: {
        spo2: Boolean(show.spo2),
        heart_rate: Boolean(show.heart_rate),
        desaturation_events: Boolean(show.desaturation_events),
        pulse_events: Boolean(show.pulse_events),
      },
      excluded_ranges: state.excluded_ranges.map(function (range) { return [range[0], range[1]]; }),
    };
  }

  function serializeDocument(frozen) {
    var nextState = buildNextState(frozen);
    var clone = document.documentElement.cloneNode(true);
    var clonedBody = clone.querySelector('body');
    if (clonedBody && clonedBody.classList) clonedBody.classList.remove('frozen');
    var clonedTooltip = clone.querySelector('#tooltip');
    if (clonedTooltip) {
      clonedTooltip.innerHTML = '';
      if (clonedTooltip.style) clonedTooltip.style.display = 'none';
    }
    var clonedStats = clone.querySelector('#stats');
    if (clonedStats) clonedStats.innerHTML = '';
    var clonedChips = clone.querySelector('#excludedChips');
    if (clonedChips) clonedChips.innerHTML = '';
    var clonedExcludeButton = clone.querySelector('#excludeModeButton');
    if (clonedExcludeButton) {
      if (clonedExcludeButton.classList) clonedExcludeButton.classList.remove('active');
      if (typeof clonedExcludeButton.setAttribute === 'function') clonedExcludeButton.setAttribute('aria-pressed', 'false');
    }
    var clonedSelection = clone.querySelector('#zoomSelection');
    if (clonedSelection && clonedSelection.parentNode) clonedSelection.parentNode.removeChild(clonedSelection);
    var clonedReset = clone.querySelector('#resetZoom');
    if (clonedReset && clonedReset.style) clonedReset.style.display = 'none';
    var clonedMeta = clone.querySelector('#meta');
    if (clonedMeta) clonedMeta.textContent = '';
    var clonedFrozenSummary = clone.querySelector('#frozenParametersSummary');
    if (clonedFrozenSummary) clonedFrozenSummary.textContent = '';
    var clonedInput = clone.querySelector('#deviceIdInput');
    if (clonedInput && typeof clonedInput.setAttribute === 'function') {
      clonedInput.setAttribute('value', nextState.device_id);
    }
    var clonedStatic = clone.querySelector('#deviceIdStatic');
    if (clonedStatic) clonedStatic.textContent = nextState.device_id || 'fiedle400 recording';
    var clonedCommentInput = clone.querySelector('#commentInput');
    if (clonedCommentInput) clonedCommentInput.textContent = nextState.comment;
    var clonedCommentStatic = clone.querySelector('#commentStatic');
    if (clonedCommentStatic) {
      if (nextState.comment.trim()) {
        clonedCommentStatic.textContent = nextState.comment;
        if (clonedCommentStatic.classList) clonedCommentStatic.classList.remove('emptyComment');
      } else {
        clonedCommentStatic.textContent = 'None';
        if (clonedCommentStatic.classList) clonedCommentStatic.classList.add('emptyComment');
      }
    }
    var clonedTitle = clone.querySelector('title');
    if (clonedTitle) {
      clonedTitle.textContent = nextState.device_id ? ('Recording - ' + nextState.device_id) : 'fiedle400 recording';
    }
    var clonedState = clone.querySelector('#spo2-state');
    if (clonedState) {
      clonedState.textContent = JSON.stringify(nextState).replace(/</g, '\\u003c');
    }
    return '<!doctype html>\n' + clone.outerHTML;
  }

  var lastSavedHandle = null;

  function triggerBlobDownload(htmlText, filename) {
    var blob = new Blob([htmlText], { type: 'text/html;charset=utf-8' });
    var url = URL.createObjectURL(blob);
    var link = document.createElement('a');
    link.href = url;
    link.download = filename;
    if (document.body) document.body.appendChild(link);
    if (typeof link.click === 'function') link.click();
    if (link.parentNode) link.parentNode.removeChild(link);
    if (typeof setTimeout === 'function') {
      setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    } else {
      URL.revokeObjectURL(url);
    }
  }

  function saveHtml(frozen) {
    var filename = suggestedFilename(frozen);
    if (typeof window.showSaveFilePicker === 'function') {
      var pickerOptions = {
        suggestedName: filename,
        types: [{ description: 'HTML Viewer', accept: { 'text/html': ['.html'] } }],
      };
      if (lastSavedHandle) pickerOptions.startIn = lastSavedHandle;
      var pickerPromise;
      try {
        // Call showSaveFilePicker synchronously inside the click handler before
        // serializing large DOMs so transient user-gesture activation never expires.
        pickerPromise = window.showSaveFilePicker(pickerOptions);
      } catch (syncError) {
        if (syncError && syncError.name === 'AbortError') return Promise.resolve();
        triggerBlobDownload(serializeDocument(frozen), filename);
        return Promise.resolve();
      }
      return Promise.resolve(pickerPromise)
        .then(function (handle) {
          lastSavedHandle = handle;
          var htmlText = serializeDocument(frozen);
          return handle.createWritable().then(function (writable) {
            return writable.write(htmlText).then(function () {
              return writable.close();
            });
          });
        })
        .catch(function (error) {
          if (error && error.name === 'AbortError') return;
          triggerBlobDownload(serializeDocument(frozen), filename);
        });
    }
    triggerBlobDownload(serializeDocument(frozen), filename);
    return Promise.resolve();
  }

  var saveEditedButton = document.getElementById('saveEditedButton');
  if (saveEditedButton) saveEditedButton.addEventListener('click', function () { saveHtml(false); });
  var saveReportButton = document.getElementById('saveReportButton');
  if (saveReportButton) saveReportButton.addEventListener('click', function () { saveHtml(true); });

  if (state.frozen) {
    if (document.body && document.body.classList) document.body.classList.add('frozen');
    if (deviceIdInput) deviceIdInput.disabled = true;
    if (commentInput) commentInput.disabled = true;
    if (excludeModeButton) excludeModeButton.disabled = true;
    ['dropPercent', 'minimumTime', 'criteriaLevel', 'pulseDropBpm', 'pulseMinimumTime'].forEach(function (id) {
      var input = document.getElementById(id);
      if (input) input.disabled = true;
    });
  }

  renderExcludedChips();
  stats();
  render();
})();
