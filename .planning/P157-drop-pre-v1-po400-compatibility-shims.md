# P157: Drop pre-v1 `po400` backward-compatibility shims (supersede `D-08`)

## Scope
- **Goal:** Remove pre-`v1.0` backward-compatibility shims from the `po400` → `fiedle400` rename and `engine/` split (`PO400_*` environment variable fallbacks, `po400/config.json` auto-migration, and the `fiedle400/serial_engine.py` re-export module) and record the policy in `docs/DECISIONS.md` (backward-compatibility guarantees begin at `v1.0`).
- **Non-Goals:**
  - Do not drop hardware support for the Pulox PO-400 device itself (`protocol="po400"` / `PO400` model names stay intact).
  - Do not drop HTML viewer `#spo2-state` hydration for already-exported `.html` files unless explicitly requested.
- **Files:**
  - `fiedle400/config.py` (remove `LEGACY_ENVIRONMENT_PREFIX`, `legacy_config_path()`, `migrate_legacy_config()`, and `PO400_*` fallback in `read_environment()`/`environment_source()`)
  - `fiedle400/serial_engine.py` *(delete)*
  - `fiedle400/cli.py`, `fiedle400/wizard.py` (import `fiedle400.engine` directly instead of `fiedle400.serial_engine`)
  - `tests/test_config.py`, `tests/test_serial_engine.py`, `tests/test_cli_graceful.py`, `tests/test_version.py`, `tests/test_protocol_b.py`, `tests/test_preflight_long.py`, `tests/test_serial_emulator.py`, `tests/test_wizard.py`, `tests/hwsim.py`
  - `docs/DECISIONS.md` (mark `D-08` superseded and append `D-11`: no pre-v1 compatibility shims; backward-compatibility guarantees start at `v1.0`)
  - `docs/ARCHITECTURE.md`

## Steps
1. **Remove `PO400_*` & `po400/config.json` migration (`fiedle400/config.py`):**
   - Delete `LEGACY_ENVIRONMENT_PREFIX`, `legacy_config_path()`, and `migrate_legacy_config()`.
   - Simplify `read_environment()` / `environment_source()` to check `FIEDLE400_*` only.
2. **Remove `fiedle400/serial_engine.py` re-export shim:**
   - Switch `fiedle400/cli.py`, `fiedle400/wizard.py`, and all test modules to import directly from `fiedle400.engine`, then delete `fiedle400/serial_engine.py`.
3. **Update tests & docs:**
   - Remove legacy `PO400_*` / `po400/config.json` shim tests and clean up `PO400_` env scrubbing references.
   - In `docs/DECISIONS.md`, mark `D-08` `*(Superseded by D-11)*` and append `D-11` stating that backward-compatibility guarantees begin at `v1.0`.
   - Sync `docs/ARCHITECTURE.md`.

## Verification
- `python3 -m unittest discover -s tests -t .`
- `.venv/bin/python -m ruff check fiedle400 tests scripts && .venv/bin/python -m mypy fiedle400`
- `grep -rn "PO400_\|serial_engine" fiedle400/ tests/` returns zero shim references.
