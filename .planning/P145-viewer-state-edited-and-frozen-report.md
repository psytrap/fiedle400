# P145: Unified HTML viewer state & Original / `_edited` / `_report` save model

## Scope
- **Goal:** Add a unified `<script id="spo2-state" type="application/json">` state model and client-side `Blob` export to `fiedle400/viewer/` supporting three explicit file states — **Original** (immutable `fiedle400` output), **Edited** (`<stem>_edited.html`, re-editable working copy), and **Frozen** (`<stem>_report.html`, read-only shareable report + `Print / Save PDF`) — persisting existing analysis parameters and legend toggle states.
- **Non-Goals:**
  - No editable username UI, no comment/notes field, and no chart area-exclusion selection in this plan.
  - No backend server, no `localStorage`, no external CDN/npm dependencies, and no `.SpO2` binary format changes.
  - Raw `#spo2-data` is never modified in Edited or Frozen files.
- **Files:**
  - `fiedle400/viewer/spo2_viewer.html`
  - `fiedle400/viewer/spo2_viewer.js`
  - `fiedle400/viewer/spo2_viewer.py`
  - `tests/test_spo2_viewer.py`
  - `tests/test_spo2_viewer_js.py`
  - `docs/DECISIONS.md` (append `D-10` if Original / `_edited` / `_report` contract is finalized)

## Steps
1. **Unified `#spo2-state` block & clean HTML serializer (`spo2_viewer.html`, `spo2_viewer.js`, `spo2_viewer.py`):**
   - Inject `<script id="spo2-state" type="application/json">` with `{ version: 1, frozen: false, parameters, pulse_parameters, show }` (escaping `<` as `\u003c`).
   - Hydrate parameter inputs (`#dropPercent`, `#minimumTime`, `#criteriaLevel`, `#pulseDropBpm`, `#pulseMinimumTime`) and legend toggles (`show`) from `#spo2-state` on load (falling back cleanly to `#spo2-events` defaults on original files).
   - Implement clean DOM-clone HTML serialization (clearing transient `#tooltip`, `#stats`, and drag-selection overlay, updating `#spo2-state`) and `Blob` download for **`Save HTML`** (`<stem>_edited.html`, `frozen: false`) and **`Save Report`** (`<stem>_report.html`, `frozen: true`).
   - Relabel `#printButton` to **`Print / Save PDF`** and polish `@media print` (`@page { size: landscape; margin: 10mm; }`, clean static display of tables/inputs).
2. **Frozen report mode (`_report.html`):**
   - When `state.frozen === true`, hide Save/Edit and parameter-input controls, render the active analysis parameters as read-only static text, and keep read-only zoom and hover tooltip active.
3. **Automated tests:**
   - Add Node.js behavioral tests in `tests/test_spo2_viewer_js.py` covering `#spo2-state` hydration, `_edited.html` serialization & round-trip reload (preserving modified parameters and toggle states), and `_report.html` frozen read-only rendering.
   - Add HTML markup/escaping tests in `tests/test_spo2_viewer.py`.

## Verification
- `python3 -m unittest tests/test_spo2_viewer.py tests/test_spo2_viewer_js.py tests/test_desaturation_js_parity.py -v`
- `python3 -m unittest discover -s tests -t .`
- `.venv/bin/python -m ruff check fiedle400 tests scripts`
- `.venv/bin/python -m mypy fiedle400`
- PyInstaller smoke check: `.venv/bin/python -m PyInstaller --clean -y fiedle400.spec && ./dist/fiedle400 convert packaging/windows/demo.SpO2 -o /tmp/fiedle400-p145-smoke.html`
- Sync `docs/DECISIONS.md` if Original / `_edited` / `_report` is pinned as a standing contract.
