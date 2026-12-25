# P151: Configure default event-detection parameters

## Scope
- **Goal:** Allow users to configure and persist default desaturation-event (`drop` %, `min_time` s, `criteria` %) and pulse-rate-event (`drop` bpm, `min_time` s) parameters in `~/.config/fiedle400/config.json` via both `fiedle400 config` and a desktop GUI **Event defaults** dialog (`fiedle400/wizard_gui.py`), and apply them automatically when generating HTML viewer exports (`download`, `view`, `convert`, and wizard exports).
- **Non-Goals:**
  - Do not change the fixed `180 s` `max_time` cap (`SPO2_FORMAT.md` §7.2/§7.3).
  - Do not change `.SpO2` binary export format (`.SpO2` stores raw samples, not analysis parameters).
  - Keep `build_viewer_html()` / `export_records()` machine-independent when `event_parameters` is omitted (defaults remain `desaturation.py`'s constants so unit tests never read real user config).
- **Files:**
  - `fiedle400/config.py`
  - `fiedle400/cli.py`
  - `fiedle400/export.py`
  - `fiedle400/browser.py`
  - `fiedle400/wizard.py`, `fiedle400/wizard_gui.py`
  - `fiedle400/viewer/spo2_viewer.py`
  - `tests/test_config.py`, `tests/test_cli_graceful.py`, `tests/test_spo2_viewer.py`, `tests/test_wizard.py`, `tests/test_wizard_gui.py`
  - `README.md`, `docs/WIZARD_UI.md`

## Steps
1. **Config persistence & validation (`fiedle400/config.py`):**
   - Add `EVENT_PARAMETERS_KEY = "event_parameters"` with `get_event_parameters()`, `set_event_parameters(...)`, and `reset_event_parameters()`.
   - Validate bounds matching the HTML viewer inputs:
     - Desaturation: `drop` (`1..20` %, default `4`), `min_time` (`1..180` s, default `10`), `criteria` (`1..99` %, default `88`).
     - Pulse-rate: `pulse_drop` (`2..20` bpm, default `6`), `pulse_min_time` (`1..180` s, default `8`).
   - Gracefully fall back per-field to `desaturation.py` defaults if a key is missing or corrupt in `config.json`.
2. **CLI `config` subcommand (`fiedle400/cli.py`):**
   - Add `--desat-drop`, `--desat-min-time`, `--desat-criteria`, `--pulse-drop`, `--pulse-min-time`, and `--reset-event-defaults` to `fiedle400 config`, printing clear validation errors on out-of-range values and displaying active event defaults in `fiedle400 config` output.
   - Pass `event_parameters=config.get_event_parameters()` in `download`, `view`, and `convert`.
3. **Viewer & export wiring (`spo2_viewer.py`, `export.py`, `browser.py`, `wizard.py`):**
   - Accept optional `event_parameters` in `build_viewer_html()`, `export_records()`, and `open_spo2_viewer()`.
   - Use those parameters when computing `desaturation.detect_events()`, `summarize()`, `detect_pulse_events()`, `summarize_pulse()`, and seeding `#spo2-events` and `#spo2-state` so exported HTML opens with the user's configured defaults pre-applied and editable.
   - Pass `config.get_event_parameters()` from `WizardController` on download/convert exports (`get_event_parameters`, `set_event_parameters`, `reset_event_parameters` on `WizardController`).
4. **Desktop GUI `Event defaults` dialog (`fiedle400/wizard_gui.py`):**
   - Add an **`Event defaults`** button in the wizard footer (enabled even when disconnected, since defaults are local config).
   - Opens a modal `tk.Toplevel` dialog (`Event defaults`) with inputs for Desaturation (`drop` `1–20%`, `min_time` `1–180 s`, `criteria` `1–99%`) and Pulse-rate (`drop` `2–20 bpm`, `min_time` `1–180 s`), showing fixed `180 s` max time, plus **`Reset defaults`**, **`Save`**, and **`Cancel`** buttons.
   - Validates all 5 fields before saving (showing a clear error on invalid/out-of-range values) and preserves deferred hotplug scan handling while open.
5. **Tests & docs:**
   - Add unit tests for config validation/persistence/reset, CLI `config` flags, viewer HTML generation with custom defaults, and the `Event defaults` GUI modal (`tests/test_wizard_gui.py`).
   - Update `README.md` (`config` flags) and `docs/WIZARD_UI.md` (document `Event defaults` modal).

## Verification
- `python3 -m unittest tests/test_config.py tests/test_cli_graceful.py tests/test_spo2_viewer.py tests/test_spo2_viewer_js.py -v`
- `python3 -m unittest discover -s tests -t .`
- `.venv/bin/python -m ruff check fiedle400 tests scripts && .venv/bin/python -m mypy fiedle400`
- Sync `README.md` and `.planning/`.
