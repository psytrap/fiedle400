# P135: Protocol & engine cleanup (P132 follow-up)

## Scope
- **Goal:** Clean up structural debt, dead protocol APIs, `decode_pcap.py` bugs, and identifier-naming violations surfaced by the `P132` audit across `fiedle400/engine/`, `fiedle400/protocol/`, `fiedle400/hid_driver.py`, `fiedle400/wizard.py`, `fiedle400/spo2_viewer.py`, and `tests/capture_tools/decode_pcap.py`.
- **Non-Goals:** No wire-protocol behavior changes on hardware, no changes to `D-01`–`D-08` backward-compatibility shims, and no destructive device commands in tests.
- **Files:**
  - `fiedle400/engine/device.py`
  - `fiedle400/engine/detector.py`
  - `fiedle400/engine/cms50f37.py`
  - `fiedle400/protocol/commands.py`
  - `fiedle400/protocol/parsers.py`
  - `fiedle400/protocol/checksums.py`
  - `fiedle400/protocol/models.py`
  - `fiedle400/protocol/hardware.py`
  - `fiedle400/protocol/cms50f37.py`
  - `fiedle400/hid_driver.py`
  - `fiedle400/wizard.py`
  - `fiedle400/spo2_viewer.py`
  - `tests/capture_tools/decode_pcap.py`
  - Matching unit tests in `tests/`

## Steps
1. Deduplicate the SpO2 and Pulse page-query loops in `fiedle400/engine/device.py` (~L410–575) into a shared helper, route remaining `time.sleep` calls through `self._sleep`, and fix the mis-indented `time.sleep(0.05)` at L703.
2. Remove dead protocol APIs and stale constants verified unused repo-wide: `SUBCOMMAND_STORAGE_FINALIZE` (including the 9-byte vs 8-byte `0x9D 0x7F` finalize mismatch, `P132` Bug #6) and unused command builders in `commands.py`; `parse_segment_metadata` (and audit test-only `parsers.py` helpers); unused `checksums.py` 14/28-bit helpers (or reuse `unpack_7bit_le_28bit` in `parsers.py`); unused `Framing` constants in `models.py`; unused `HARDWARE_PROFILES` in `hardware.py`; unused `REPLY_USER_COUNT` in `protocol/cms50f37.py`; and unused `ERASE_REFUSED` re-export in `wizard.py:20`.
3. Fix `Cms50F37Engine._ask` `want` type annotation (`fiedle400/engine/cms50f37.py:93`) and clean up minor smells in `detector.py` (redundant `block_id in (1, 3, 5, 7)` check, protocol-math comments on magic offsets/lengths).
4. Fix `tests/capture_tools/decode_pcap.py` (`P132` Bug #12): reset `SerialPacketDetector` state per decode, filter USB IN (`0x81`) separately from OUT (`0x01`), lift the 64 KB buffer truncation cap, and import `fiedle400.engine` directly instead of `fiedle400.serial_engine`.
5. Deduplicate shared helpers (`wizard.py:format_duration_clock` vs `export.py:format_elapsed_timestamp`, untested-model warning vs `device_helpers.py`, disconnected prompt string) and clarify or render `analysis["username"]` in `spo2_viewer.py`.
6. Complete the `.agents/rules/coding-conventions.md` naming sweep (`is_po`, `serial_no`, `v_min`, `except ... as e`, `prod*` / `manufacturer_handle` copy-paste in `hid_driver.py`).

## Verification
- `python3 -m unittest discover -s tests -t .`
- `.venv/bin/python -m pyflakes fiedle400 tests scripts`
- `FIEDLE400_PREFLIGHT=1 python3 -m unittest tests.test_preflight_long_t117`
- No docs affected unless public helper signatures change.
