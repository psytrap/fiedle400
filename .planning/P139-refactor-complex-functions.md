# P139: Refactor lengthy and high-complexity functions

## Scope
- **Goal:** Decompose the longest and most deeply nested functions in `fiedle400/` (led by `fiedle400/engine/device.py` with `download_session` at 245 lines / nesting depth 8) into small, focused private helpers within their existing modules so control flow is flat, readable, and easier to test without changing runtime behavior.
- **Non-Goals:**
  - No wire-protocol, timing, CLI/GUI UX, or public API changes.
  - No new files or unnecessary class hierarchies — keep helpers private inside their existing modules.
  - Leave already-short or low-branch functions (e.g. `wait_for_packet` at 25 lines, `download_manual` at 6 branches) alone.
- **Files:**
  - `fiedle400/engine/device.py`
  - `fiedle400/protocol/decompression.py`
  - `fiedle400/protocol/parsers.py`
  - `fiedle400/hid_driver.py`
  - `fiedle400/wizard.py`
  - `fiedle400/wizard_gui.py`
  - `fiedle400/export.py`

## Steps
1. **`fiedle400/engine/device.py` (primary hotspot):**
   - `download_session` (245 lines, `read_series_page` max nesting 8): promote nested `flush_block_buffers` and `read_series_page` to private methods (or a small internal per-session transfer state helper) and extract per-page packet dispatch (`STORED_BLOCK` / `CORRUPT_FRAME` / `FLASH_SENTINEL`) to flatten nesting.
   - `wait_for_eb_stream` (65 lines, nest 5): split into `_await_eb_count(...)` and `_drain_residual_eb_reports(...)`.
   - `read_device_info` (89 lines, 22 branches): extract `0x81`/`0xF1` model query and `0x8E` serial/profile 3-read loop into private helpers.
   - `_manual_series` (88 lines, nest 4): extract subframe batch reconciliation (`_consume_manual_batch`) from the retry/stall loop.
2. **Protocol decoders (`decompression.py`, `parsers.py`):**
   - `decode_ed_subframes` (86 lines, 29 branches, nest 5): extract escape/split-base state transitions (`pending_split`, `0xF_` base changes) and nibble-pair sample clamping into helpers.
   - `parse_session_index_table` (83 lines, 31 branches, nest 5): split `0xEC` single-segment parsing and `0xF0`/`0x7D` multi-session table parsing into two private helpers sharing a safe datetime builder.
3. **Transport (`hid_driver.py`):**
   - `HidBackend.connect` (76 lines, nest 5) & `get_descriptor_info` (64 lines, 29 branches): extract device-entry matching, `hid.Device` vs `hid.device` open helpers, and live string reading.
   - `LinuxHidrawBackend.get_descriptor_info` (42 lines, nest 7): extract `_parse_hidraw_uevent(...)`.
4. **Wizard & export (`wizard.py`, `wizard_gui.py`, `export.py`):**
   - `WizardController.download_sessions` (166 lines, nest 5): extract progress-adapter and partial-save recovery (`_finalize_partial_save`).
   - `WizardApp.apply_device_state` (174 lines): split widget assembly into `_build_device_panel`, `_build_recordings_tree`, and `_build_action_footer`.
   - `WizardApp.open_completed_dialog` (98 lines): separate layout assembly from close/browser-launch handler.
   - `export.py:build_spo2_binary` (92 lines): extract `_resolve_spo2_start_fields` and `_pack_spo2_payload`.

## Verification
- `python3 -m unittest discover -s tests -t .`
- `DISPLAY=:0 python3 -m unittest tests.test_wizard tests.test_wizard_gui tests.test_wizard_gui_mockup -v`
- `FIEDLE400_PREFLIGHT=1 python3 -m unittest tests.test_preflight_long_t117`
- `.venv/bin/python -m pyflakes fiedle400 tests scripts`
- No docs affected (internal in-module helper extraction only).
