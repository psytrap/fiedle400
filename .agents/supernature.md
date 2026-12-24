# 🧭 Engineering Practices (`fiedle400`)

On-demand practices and verification index for `/supernature` sanity checks and diff review. References canonical configs and rules without duplicating them.

## 🛡️ Core Contract & Rules
- **Project invariants & source of truth:** [AGENTS.md](../AGENTS.md) (recordings > `docs/PROTOCOL.md` > `docs/ARCHITECTURE.md` / `docs/RELEASE_PLAN.md` > code; never erase device flash in tests/tooling).
- **Architecture & product decisions:** [docs/DECISIONS.md](../docs/DECISIONS.md).
- **Naming & style:** [.agents/rules/coding-conventions.md](rules/coding-conventions.md).
- **Periodic code/test review rubric:** [.agents/rules/code-review-standards.md](rules/code-review-standards.md).
- **Oximetry data reporting:** [.agents/rules/implausible_data_warning.md](rules/implausible_data_warning.md).
- **Planning:** [.planning/README.md](../.planning/README.md) (`Compact` stateless plans, minimal archive in `.planning/archive.md`).

## 🧪 Verification Matrix

| Tier | Command | Scope / Gate |
| :--- | :--- | :--- |
| **Unit & Simulator** | `python3 -m unittest discover -s tests -t .` | Default suite (system `python3`, no hardware, stdlib only on Linux — enforces Gate G4); enforced in CI across Linux/Windows/macOS ([tests.yml](../.github/workflows/tests.yml)). |
| **Static Check** | `.venv/bin/python -m ruff check fiedle400 tests scripts && .venv/bin/python -m mypy fiedle400` | Zero warnings/errors, exit code `0` (Windows: `.venv\Scripts\python -m ruff ...` / `mypy ...`); configured in `pyproject.toml` and enforced on Linux in CI ([tests.yml](../.github/workflows/tests.yml)). |
| **Pre-flight Long Sim (G11)** | `FIEDLE400_PREFLIGHT=1 python3 -m unittest tests.test_preflight_long tests.test_serial_emulator` | Opt-in long simulated downloads & C++ host-sim long runs (release gate G11; system `python3`, no hardware). |
| **Arduino Uno Emulator (G12)** | Read-only Uno check (`idVendor=2341` / `arduino-cli board list`), then prompt before running `hardware/serial-emulator/` sketches | Local-only, opt-in hardware serial emulator (release gate G12; prompt required before touching/flashing board; clean up `output/emu_build/` and temporary CSVs afterward). |
| **Binary Build (G5)** | `.venv/bin/python -m PyInstaller --clean -y fiedle400.spec` | Local standalone binary build (bundles `hidapi` + `tkinter`); verify `./dist/fiedle400 --version` and live device `info`. |
| **Hardware Selftest** | `python3 -m fiedle400 selftest` (or `.venv/bin/python -m fiedle400 selftest` to include `hid`) | Local-only, read-only real-device check (detection, handshake, clock, sessions). |
| **Live Hardware Suite** | `FIEDLE400_LIVE=1 .venv/bin/python -m unittest tests.test_device_live -v` | Local-only, opt-in real-device tests across both `hidraw` and `hid` backends (serialized via lock file). |
| **Version Check** | `python3 scripts/bump_version.py show` | Verifies version alignment across manifests (also checked on `v*` tags in CI). |

## 🔧 Test-Harness Standards
- Every behavior change includes a test that fails without it; prefer [tests/hwsim.py](../tests/hwsim.py) and real-trace fixtures (`tests/fixtures/*.trace.json`) over hand-built bytes and mocks.
- Tests must be machine-independent: never touch real `/dev`, `/sys`, user config, attached hardware, or `FIEDLE400_*` / `PO400_*` env vars (use `hwsim.scrub_env`).
- Patch `fiedle400.engine.device.time` with `VirtualClock` in tests so engine sleeps remain real on hardware.
- Record new fixtures with `tests/capture_tools/record_exchange.py` (read-only) and review for personal data before committing.

## 🚀 Delivery & Definition of Done
- **Build & dependencies:** [pyproject.toml](../pyproject.toml) (Python >=3.11; `hidapi` on Windows/macOS only; Linux `hidraw` is stdlib-only).
- **Dev toolchain (`.venv`):** Bootstrap via `python3 -m venv --clear .venv && .venv/bin/python -m pip install -e ".[dev]"` (Windows: `py -3 -m venv --clear .venv && .venv\Scripts\python -m pip install -e ".[dev]"`). Keep default `unittest` runs on system `python3` so Gate G4 stays enforced locally.
- **CI & releases:** [tests.yml](../.github/workflows/tests.yml), [build-release.yml](../.github/workflows/build-release.yml), [docs/PACKAGING.md](../docs/PACKAGING.md), and [docs/RELEASE_PLAN.md](../docs/RELEASE_PLAN.md) (§1 versioning, §2 release gates).
- **Version bumps:** Only via `scripts/bump_version.py` per `docs/RELEASE_PLAN.md` §1 (once when a plan/release closes, or when explicitly asked).
- **Definition of Done:** `unittest` green, `ruff` + `mypy` clean, affected docs synced (`README.md`, `docs/PROTOCOL.md`, `docs/RELEASE_PLAN.md`, plus checking moved paths and rewritten doc cross-references via `git grep`), code/doc disagreements resolved (never left in both), no leftover debug prints, names per `coding-conventions.md`, and `analysis/*.md` CRLF/NUL preserved (`open(p, newline="")`).
