# P145: Unified HTML viewer state & Original / `_edited` / `_report` save model

Consolidates superseded plans `P023` (area exclusion), `P024` (settings persistence), `P056` (comment field), and `P058` (editable username) into one offline, self-contained HTML save model (`D-02`).

## Scope
- **Goal:** Add a unified `<script id="spo2-state" type="application/json">` state model and client-side `Blob` export to `fiedle400/viewer/` supporting three explicit file states — **Original** (immutable `fiedle400` output), **Edited** (`<stem>_edited.html`, re-editable working copy), and **Frozen** (`<stem>_report.html`, read-only shareable report + `Print / Save PDF`) — covering editable username, free-text comments, adjustable analysis parameters, and chart area-exclusion ranges.
- **Non-Goals:**
  - No backend server, no `localStorage`, no external CDN/npm dependencies, and no `.SpO2` binary format changes.
  - Raw `#spo2-data` is never modified in Edited or Frozen files; excluded ranges are never silently hidden from the chart or summary.
- **Files:**
  - `fiedle400/viewer/spo2_viewer.html`
  - `fiedle400/viewer/spo2_viewer.js`
  - `fiedle400/viewer/spo2_viewer.py`
  - `tests/test_spo2_viewer.py`
  - `tests/test_spo2_viewer_js.py`
  - `docs/DECISIONS.md` (append `D-10` if Original / `_edited` / `_report` contract is finalized)

## Steps
1. **Unified `#spo2-state` block & clean HTML serializer (`spo2_viewer.html`, `spo2_viewer.js`, `spo2_viewer.py`):**
   - Inject `<script id="spo2-state" type="application/json">` with `{ version: 1, frozen: false, username, comment: "", parameters, pulse_parameters, exclusions: [], show }` (escaping `<` as `\u003c`).
   - Hydrate all viewer controls and analysis state from `#spo2-state` on load (falling back cleanly to `#spo2-events` defaults).
   - Implement clean DOM-clone HTML serialization (clearing transient `#tooltip`, `#stats`, and selection overlay, updating `#spo2-state`, `<title>`, and `<h1>`) and `Blob` download for **`Save HTML`** (`<stem>_edited.html`, `frozen: false`) and **`Save Report`** (`<stem>_report.html`, `frozen: true`).
   - Relabel `#printButton` to **`Print / Save PDF`** and polish `@media print` (`@page { size: landscape; margin: 10mm; }`, clean static display of tables/inputs).
2. **Editable username (`P058`) & comment/notes field (`P056`):**
   - Allow editing the username in-page (live-updating `<h1>User: <name></h1>`, `<title>Recording - <name></title>`, and `state.username`).
   - Add a free-text comment/notes `<textarea>` persisted in `state.comment`.
3. **Area-exclusion selection (`P023`) & parameter persistence (`P024`):**
   - Add a drag-mode toggle (`Zoom` vs. `Exclude range`) so click-drag marks excluded intervals `[{start, end}]` with a visually distinct hatched/tinted overlay (distinct from grey no-signal, red desaturation, and amber pulse bands), with per-range remove and reset controls.
   - Apply `state.exclusions` when recomputing SpO2/pulse events and summary statistics, and explicitly display excluded duration/ranges in `#stats`.
   - Persist adjusted parameters (`#dropPercent`, `#minimumTime`, `#criteriaLevel`, `#pulseDropBpm`, `#pulseMinimumTime`), exclusions, toggles, username, and comment in `#spo2-state`.
4. **Frozen report mode (`_report.html`):**
   - When `state.frozen === true`, hide edit/save/exclude/parameter-input controls, render username, non-empty comment, parameter summary, and any excluded-range disclosure as read-only static text, while keeping read-only zoom and hover tooltip active.
5. **Automated tests:**
   - Add Node.js behavioral tests in `tests/test_spo2_viewer_js.py` covering `#spo2-state` hydration, live username/comment editing, exclusion-range selection + stats recomputation, `_edited.html` serialization & round-trip reload, and `_report.html` frozen read-only rendering.
   - Add HTML markup/escaping tests in `tests/test_spo2_viewer.py`.

## Verification
- `python3 -m unittest tests/test_spo2_viewer.py tests/test_spo2_viewer_js.py tests/test_desaturation_js_parity.py -v`
- `python3 -m unittest discover -s tests -t .`
- `.venv/bin/python -m ruff check fiedle400 tests scripts`
- `.venv/bin/python -m mypy fiedle400`
- PyInstaller smoke check: `.venv/bin/python -m PyInstaller --clean -y fiedle400.spec && ./dist/fiedle400 convert packaging/windows/demo.SpO2 -o /tmp/fiedle400-p145-smoke.html`
- Sync `docs/DECISIONS.md` if Original / `_edited` / `_report` is pinned as a standing contract.
