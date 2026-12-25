# P153: 10 h `spo2_assistant_check.spo2` generator & optional pre-flight gate

## Scope
- **Goal:** Generate a deterministic **10-hour** (`36,000` samples at 1 Hz) synthetic recording (`spo2_assistant_check.spo2`) strictly through `fiedle400`'s production export pipeline (`fiedle400.export.export_records`) containing distinct desaturation, severe `<88%`, pulse-rate fall, non-triggering control, and probe-out scenarios, open it in Windows `SpO2 Assistant` to confirm readability and matching event triggers against `fiedle400`'s HTML viewer, and document it as an **optional pre-flight gate** in `docs/RELEASE_PLAN.md`.
- **Non-Goals:**
  - Do not commit generated `.spo2`/`.html` files to git (write to gitignored `output/spo2-assistant-check/`).
  - Do not touch any real oximeter hardware.
- **Files:**
  - `scripts/make_spo2_assistant_check.py` *(reproducible 10 h generator calling `fiedle400.export.export_records`)*
  - `output/spo2-assistant-check/` *(gitignored outputs: `spo2_assistant_check.spo2`, `spo2_assistant_check.html`, `expected_summary.json`)*
  - `docs/RELEASE_PLAN.md` *(add optional pre-flight gate for `spo2_assistant_check.spo2` in `SpO2 Assistant`)*
  - `docs/SPO2_FORMAT.md` *(record confirmation result)*

## Steps
1. **Generate the 10-hour check recording (`scripts/make_spo2_assistant_check.py`):**
   - Construct a **10-hour** (`36,000` s at 1 Hz) recording (baseline SpO2 `97%`, HR `72 bpm`) with clearly separated scenarios distributed across the recording:
     - **Mild desaturation event:** `97% → 92%` (`-5%` over `18 s`, triggers default `4% / 10 s`, stays `>= 88%`).
     - **Severe desaturation event (`<88%`):** `97% → 84%` (`-13%` over `30 s`, stays `< 88%` for `25 s`, triggers Total Event, Severe `<88%`, and Time `<88%`).
     - **Short dip control (non-event):** `97% → 92%` over `6 s` (`< 10 s`, must not trigger).
     - **Pulse-rate fall event:** `74 → 64 bpm` (`-10 bpm` over `14 s`, triggers default `6 bpm / 8 s`).
     - **Pulse-rate rise control (non-event):** `70 → 84 bpm` over `12 s` (must not trigger).
     - **Probe-out gap:** `30 s` of `spo2=None, heart_rate=None, flags="probe-out"` (`0x7F`/`0xFF` sentinels, exercises Artifact % and chart gap shading).
   - Export through `fiedle400.export.export_records(..., format="spo2")` (`spo2_assistant_check.spo2`) and `format="html"` (`spo2_assistant_check.html`), verify round-trip with `fiedle400.recording.read_spo2_file()`, and save/print `expected_summary.json`.
2. **Add optional pre-flight gate in `docs/RELEASE_PLAN.md`:**
   - Document generating `output/spo2-assistant-check/spo2_assistant_check.spo2` and opening it in Windows `SpO2 Assistant` as an **optional** pre-flight gate (recommended when `.SpO2` binary export or event-detection logic changes).
3. **Open `spo2_assistant_check.spo2` in Windows `SpO2 Assistant` (manual / `fiedle400-win`):**
   - Confirm clean readability (10 h duration, start timestamp, SpO2/HR curves, probe-out gap) and compare `SpO2 Assistant`'s Report (`Bericht`) event triggers and summary metrics against `fiedle400`'s `spo2_assistant_check.html`.
4. **Record result & archive `P153`.**

## Verification
- `python3 scripts/make_spo2_assistant_check.py output/spo2-assistant-check` runs cleanly and passes `read_spo2_file()` round-trip parity (`36,000` samples).
- `.venv/bin/python -m ruff check fiedle400 tests scripts`.
- `spo2_assistant_check.spo2` opens cleanly in Windows `SpO2 Assistant` with matching event triggers and report metrics.
