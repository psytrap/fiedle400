# P142: Integrate Arduino hardware emulator tests into pre-flight with detection prompt

## Scope
- **Goal:** Integrate the Arduino Uno hardware emulator suite (`hardware/serial-emulator/`, `G12(b)`) into the pre-flight workflow so pre-flight automatically checks whether an Arduino Uno is attached, prompts the user before flashing or running against it (never auto-flashing an unconfirmed board or touching unrelated serial devices like ESP32), and runs the hardware emulator checks when confirmed.
- **Non-Goals:**
  - No automatic flashing without explicit user confirmation (flashing overwrites whatever sketch is currently on the Arduino).
  - Never run `G12(b)` in CI or fail default `unittest` when no Arduino is attached.
  - Never touch non-Arduino serial devices (e.g., ESP32 `303a:1001`).
- **Files:**
  - `docs/RELEASE_PLAN.md` (§2 Pre-Flight Quality Gates, `G12(b)`, §6 Per-Release Runbook Checklist)
  - `.agents/supernature.md` (Verification Matrix)
  - `hardware/serial-emulator/README.md` (cross-reference pre-flight detection & gate scope)
  - `scripts/detect_arduino.py` *(optional small stdlib helper to list candidate Arduino Uno ports by USB VID/PID `2341:*` / `1A86:7523`, or inline command in `RELEASE_PLAN.md`)*
  - `tests/test_detect_arduino.py` *(if helper script is added)*

## Steps
1. **Define safe Arduino detection (read-only):**
   - Detect attached Arduino Uno serial ports via `arduino-cli board list` and/or Linux `/sys/class/tty/ttyACM*/device/..` (`idVendor=2341` for genuine Uno; ignore unrelated VIDs like `303a` ESP32).
   - Decide whether to keep this as a 1-line command in `docs/RELEASE_PLAN.md` or a small stdlib helper script (`scripts/detect_arduino.py`) with unit tests.
2. **Add conditional prompt & execution protocol to `docs/RELEASE_PLAN.md` (§2 & §6):**
   - During pre-flight, run the read-only Arduino detection check.
   - **If an Arduino is detected:** Ask the user explicitly whether to run the hardware emulator tests (`G12(b)`) — distinguishing between testing the *already-flashed* sketch read-only vs. flashing all 5 sketches (`po250`, `po300`, `cms50f`, `po300-long`, `po300-long-manual`).
   - **If no Arduino is detected:** Record `G12(b): skipped (no Arduino detected)` without blocking pre-flight (unless storage framing or serial engine logic changed).
   - Document the exact post-run cleanup (`output/emu_build/` and temporary CSVs removed so `git status --porcelain` stays clean).
3. **Sync `.agents/supernature.md` and `hardware/serial-emulator/README.md`:**
   - Add the `G12(b)` hardware emulator row to `.agents/supernature.md` Verification Matrix (marking it local-only, opt-in after Arduino detection + user confirmation).
   - Cross-reference the pre-flight gate from `hardware/serial-emulator/README.md`.

## Verification
- `python3 -m unittest discover -s tests -t .`
- `.venv/bin/python -m ruff check fiedle400 tests scripts`
- `.venv/bin/python -m mypy fiedle400`
- Dry-run the detection check with the local Arduino Uno (`/dev/ttyACM1`, `2341:0043`) and verify `/dev/ttyACM0` (ESP32 `303a:1001`) is excluded.
- Docs synced: `docs/RELEASE_PLAN.md`, `.agents/supernature.md`, `hardware/serial-emulator/README.md`.
