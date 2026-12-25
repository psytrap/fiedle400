# P023: Evaluate viewer area-exclusion design & produce implementation plan

## Scope
- **Goal:** Evaluate the interaction, visual, analysis, and `#spo2-state` persistence design for marking excluded/blocked time ranges in `fiedle400/viewer/`, resolve all open UX/analysis trade-offs with the user, and produce a concrete, ready-to-execute implementation plan for the chosen solution.
- **Non-Goals:**
  - No product code changes to `fiedle400/viewer/` or `fiedle400/desaturation.py` during this evaluation phase (interactive HTML mockup in `output/` is allowed for browser trial).
  - Never silently delete or mutate raw `#spo2-data` samples — excluded ranges must stay explicitly marked on the chart.
  - No `.SpO2` binary format changes.
- **Files:**
  - `fiedle400/viewer/spo2_viewer.html`, `fiedle400/viewer/spo2_viewer.js`, `fiedle400/viewer/spo2_viewer.py` *(read-only during evaluation)*
  - `fiedle400/desaturation.py` & `docs/SPO2_FORMAT.md` §7 *(read-only reference for SpO2 Assistant's "Exclude data" / Artifact % rule)*
  - `output/p023-exclusion-mockup.html` *(optional browser trial mockup)*
  - `.planning/P023-viewer-blocked-areas-and-exportable-settings.md` or new `.planning/P<NNN>-*.md` *(resulting implementation plan)*

## Steps
1. **Evaluate interaction UX (coexistence with drag-to-zoom):**
   - Compare concrete options for adding, resizing/overlapping, and removing excluded ranges alongside existing drag-to-zoom (e.g., explicit `Zoom` / `Exclude` mode toggle vs. modifier-key drag; click-on-band or list-chip delete + "Clear exclusions" button; behavior in frozen `_report.html`).
2. **Evaluate visual marking:**
   - Define an overlay style clearly distinct from red desaturation bands, amber pulse-rate bands, and grey no-signal/probe-out gaps (e.g., hatched/striped overlay + legend swatch/toggle) that prints cleanly in `@media print` and never hides the underlying curve.
3. **Evaluate analysis & statistics semantics:**
   - Check `docs/SPO2_FORMAT.md` §7 and `fiedle400/desaturation.py` to compare:
     - **Option A (Analysis-affecting):** Excluded ranges are treated as invalid/artifact during JS `recomputeEvents()` / `recomputePulse()` / `stats()` (updating event counts, Basal SpO2, time-below-threshold, and Artifact %), while keeping `desaturation.py` parity tested.
     - **Option B (Display-only):** Excluded ranges are visual annotations only (stats stay unchanged).
   - Recommend one option with clear trade-offs and confirm with the user.
4. **Define `#spo2-state` persistence & frozen report contract:**
   - Specify the JSON schema in `#spo2-state` (e.g. `"excluded_ranges": [[startIdx, endIdx], ...]`), merging/sorting rules, `_edited.html` round-trip, and `_report.html` read-only summary (total excluded duration / count).
5. **Write the implementation plan:**
   - Record the user-approved choices in a concrete implementation plan (exact files, steps, Node.js + Python test plan, and `docs/DECISIONS.md` / `docs/SPO2_FORMAT.md` updates) ready for execution.

## Verification
- All 4 design areas (interaction, visuals, analysis effect, `#spo2-state` schema) settled with explicit user confirmation.
- Resulting implementation plan matches the `.planning/README.md` template and is ready to execute without open questions.
