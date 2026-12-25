# P158: Verify HTML viewer Save As dialog on Windows and older browsers

## Scope
- **Goal:** Investigate why saving edited HTML or reports in the `file:///` HTML viewer falls back to the browser's Downloads section (`triggerBlobDownload` / `<a download>`) on Windows 8.1 (`v0.6.9`), verify `window.showSaveFilePicker()` behavior on modern Windows 10/11 (Chrome/Edge) vs. Chrome/Edge 109 (Windows 8.1) and Firefox, and decide whether to document browser settings or add a fallback/workaround.
- **Non-Goals:**
  - Do not break offline standalone `file:///` HTML viewer portability.
  - Do not add external JS or Python dependencies.
- **Files:**
  - `fiedle400/viewer/spo2_viewer.js`
  - `tests/test_spo2_viewer_js.py`
  - `README.md` (if documenting browser "Ask where to save each file" behavior)

## Steps
1. **Reproduce & inspect on Windows 8.1 and modern Windows 10/11:**
   - Log `typeof window.showSaveFilePicker`, `window.isSecureContext`, and any thrown error (`name` / `message`) on `file:///` in Chrome/Edge 109 (Windows 8.1), modern Chrome/Edge (Windows 10/11), and Firefox.
2. **Confirm root cause & evaluate options:**
   - If `file:///` is rejected only on older Chromium (109) / Firefox: document the browser *"Ask where to save each file before downloading"* setting in `README.md` and keep the `<a download>` fallback.
   - If modern Windows 10/11 Chromium also fails on `file:///`: inspect why `showSaveFilePicker()` rejects (e.g., `startIn`, `types`, or `file://` origin policy) and fix or evaluate an optional localhost (`http://127.0.0.1`) viewer mode.
3. **Update tests & docs:**
   - Add regression tests in `tests/test_spo2_viewer_js.py` if `spo2_viewer.js` changes, and sync `README.md` if user-facing behavior or guidance changes.

## Verification
- `python3 -m unittest discover -s tests -t .`
- `.venv/bin/python -m ruff check fiedle400 tests scripts && .venv/bin/python -m mypy fiedle400`
- Manual Save Edited HTML / Save Report check on target Windows browser(s).
