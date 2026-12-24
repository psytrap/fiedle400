# P069: Automated test coverage for the viewer's interactive JS behavior

## Scope
- **Goal:** Execute the standalone `fiedle400/viewer/spo2_viewer.js` interactive code paths under Node.js (already used by `tests/test_desaturation_js_parity.py`, zero new shipped or npm dependencies) using a lightweight stub DOM + Canvas 2D recording harness so chart drawing, grey no-signal bands (`P067`), channel and event-band checkbox toggles (`P076`), click-drag zoom + Reset zoom, hover tooltip, and live parameter recomputation (`recomputeEvents` / `recomputePulse`) are verified behaviorally rather than only by HTML substring assertions.
- **Non-Goals:** Adding headless browser / Playwright / npm dependencies, pixel-diff visual regression testing, or changing viewer features/behavior.
- **Files:**
  - `fiedle400/viewer/spo2_viewer.js` (read-only target; keep browser compatibility unchanged)
  - `tests/test_spo2_viewer_js.py` (new Node.js behavioral test suite, skipped when `node` is not installed)
  - `tests/test_spo2_viewer.py` (keep HTML assembly / markup tests; avoid duplicating behavioral checks)

## Steps
1. Build a minimal zero-dependency Node.js stub DOM + Canvas 2D context harness (inline in `tests/test_spo2_viewer_js.py` or a small test helper) that loads `fiedle400/viewer/spo2_viewer.js` with injected `spo2-data` / `spo2-events` JSON from `spo2_viewer.build_viewer_html(...)`, records `fillRect`/`beginPath`/`moveTo`/`lineTo`/`stroke`/`fillText`/`setTransform` calls with active `fillStyle`/`strokeStyle`, and dispatches DOM/window events (`change`, `input`, `mousedown`, `mousemove`, `mouseup`, `mouseleave`, `click`, `resize`, `beforeprint`, `afterprint`).
2. Add behavioral tests for initial `render()` and `stats()` on populated and empty recordings, verifying DPR canvas scaling, `#meta` text, `#stats` table rows, and grey no-signal / probe-out bands (`rgba(160,160,160,0.22)`, drawn behind red/amber event bands and series lines, including 1-sample minimum width `>= 2`).
3. Add behavioral tests for legend checkbox toggles (`#showSpo2`, `#showHeartRate`, `#showDesaturationEvents`, `#showPulseEvents`), verifying that unchecking each hides the corresponding series/labels/bands on redraw and that event bands stay gated on their parent channel (`show.spo2 && show.desaturation_events`, `show.heart_rate && show.pulse_events`).
4. Add behavioral tests for click-drag zoom (`mousedown` -> `mousemove` -> `mouseup`), ignoring tiny accidental drags (`<= 6 px`), showing `#resetZoom` when zoomed, and restoring the full visible range and hiding `#resetZoom` on `#resetZoom` `click`.
5. Add behavioral tests for hover tooltip (`mousemove` / `mouseleave`), verifying tooltip visibility, nearest-sample timestamp/SpO2/HR formatting, null `--` display, and channel-toggle filtering.
6. Add behavioral tests for live parameter recomputation (`recomputeEvents` on `#dropPercent`/`#minimumTime`/`#criteriaLevel` `input`, `recomputePulse` on `#pulseDropBpm`/`#pulseMinimumTime` `input`), verifying updated `#stats` rows, red/amber band counts, and out-of-range input guards.
7. Review coverage proportionality across `tests/test_spo2_viewer.py`, `tests/test_spo2_viewer_js.py`, and `tests/test_desaturation_js_parity.py` (per `.agents/rules/code-review-standards.md`), trimming redundant HTML substring checks once superseded by real Node behavioral tests and flagging any remaining uncovered JS/HTML paths.

## Verification
- `python3 -m unittest tests/test_spo2_viewer.py tests/test_spo2_viewer_js.py tests/test_desaturation_js_parity.py -v`
- `python3 -m unittest discover -s tests -t .`
- `.venv/bin/python -m ruff check fiedle400 tests scripts && .venv/bin/python -m mypy fiedle400`
- No docs affected (or update `docs/ARCHITECTURE.md` §4 test column if `tests/test_spo2_viewer_js.py` becomes a primary viewer test reference).
