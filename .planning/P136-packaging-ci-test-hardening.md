# P136: Packaging, CI & test hardening (P132 follow-up)

## Scope
- **Goal:** Close the packaging, CI smoke-test, and unit-test debt surfaced by the `P132` audit so frozen binaries and shell scripts are properly verified and tests are fast, isolated, and non-redundant.
- **Non-Goals:** No changes to runtime protocol or CLI/GUI features; no new runtime dependencies.
- **Files:**
  - `fiedle400.spec`
  - `.github/workflows/build-release.yml`
  - `tests/test_install_script.py`
  - `tests/test_setup_udev_script.py`
  - `tests/test_wizard.py`
  - `tests/test_wizard_gui.py`
  - `tests/test_cli_interactive.py`
  - `tests/test_export_spo2.py`
  - `tests/test_serial_engine.py`
  - `tests/test_clear.py`
  - `tests/test_manual_mode.py`
  - `tests/test_config.py`, `tests/test_cli_graceful.py`, `tests/test_recording.py`, `tests/test_spo2_viewer.py`, `tests/test_desaturation_js_parity.py`

## Steps
1. Sync `fiedle400.spec` `hiddenimports` with `fiedle400.config`, `fiedle400.console`, `fiedle400.recording`, `fiedle400.spo2_viewer`, and `fiedle400.desaturation` (per `docs/PACKAGING.md`).
2. Strengthen `.github/workflows/build-release.yml` binary smoke tests to exercise `recording`/`spo2_viewer` (e.g. `convert`) and `tkinter` import inside the frozen binary, and escape the version regex at L325 (`[regex]::Escape(...)`).
3. Expand `tests/test_install_script.py` to cover the full install path (`~/.local/bin/fiedle400`, `.desktop` `Terminal=false`, `WORK_DIR`) and `tests/test_setup_udev_script.py` to assert rule file contents (`28e9`/`028a`/`TAG+="uaccess"`) and `[y/N]` overwrite prompts.
4. Harden wizard and export tests: add GUI test coverage for `open_set_time_dialog` and assert post-delete `sessions == []` with a mutating `FakeEngine` in `test_wizard.py`/`test_wizard_gui.py`; remove the duplicate headless-hint test between `test_wizard.py` and `test_cli_interactive.py`; isolate `test_export_spo2.py:test_export_records_default_filename` in a `TemporaryDirectory` instead of writing to repo root `cwd`.
5. Harden engine/protocol tests: patch `VirtualClock` in `test_serial_engine.py` and `test_clear.py` (removing real wall-clock sleeps), fix `test_clear_memory_engine_mock` so it tests a non-empty session list, drop duplicate `test_a1_04_is_never_sent`, and clean up `test_manual_mode.py:77` (`spo2_values`) plus minor short-identifier names in test files per `.agents/rules/coding-conventions.md`.

## Verification
- `python3 -m unittest discover -s tests -t .`
- `DISPLAY=:0 python3 -m unittest tests.test_wizard tests.test_wizard_gui tests.test_wizard_gui_mockup -v`
- `.venv/bin/python -m pyflakes fiedle400 tests scripts`
- Sync `docs/PACKAGING.md` if smoke-test scope changes.
