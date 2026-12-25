# P154: Ship GitHub Release after `P023`, `P151`, and `P153` complete

## Scope
- **Goal:** Execute the full [docs/RELEASE_PLAN.md](../docs/RELEASE_PLAN.md) release pipeline (Rings 0–3) once `P023` (viewer area-exclusion), `P151` (default event parameters in CLI + GUI), and `P153` (10 h `spo2_assistant_check.spo2` confirmed in Windows `SpO2 Assistant`) are complete, publishing signed-checksum beta assets for Linux x64, Windows x64, and macOS arm64 on GitHub Releases.
- **Prerequisites (must be closed before starting):**
  - `P023` — Viewer area-exclusion evaluation & implementation
  - `P151` — Configure default event-detection parameters (`config` + GUI modal)
  - `P153` — 10 h `spo2_assistant_check.spo2` verified in Windows `SpO2 Assistant`
- **Non-Goals:**
  - Never erase device flash or run destructive opcodes against real hardware during release checks.
  - Never force-push or move an existing git tag.
- **Files:**
  - `pyproject.toml`, `fiedle400/__init__.py`, `CHANGELOG.md` (via `scripts/bump_version.py`)
  - `docs/RELEASE_PLAN.md`, `README.md` (freshness check `G10`)

## Steps
1. **Ring 0 — Final Pre-Flight Release Candidate:**
   - Run `python3 scripts/bump_version.py patch`, update `CHANGELOG.md`, verify `git diff --stat` (zero debris), and commit `chore(release): vX.Y.Z`.
   - Execute all gates in `docs/RELEASE_PLAN.md` §2: `G1`–`G4`, `ruff` + `mypy`, local `DISPLAY=:0` GUI, `G10` (`README.md` freshness), `G11` (`FIEDLE400_PREFLIGHT=1`), `G12` (Arduino Uno check after user prompt), `G14` (`/supernature` prompt), `G15` (optional `spo2_assistant_check.spo2` check), Linux `G5`/`G6`/`G7` on real PO-400, and Windows `G5`/`G6` via `ssh fiedle400-win` (`docs/WINDOWS_TESTING.md`).
   - Push commit and verify `G9` (`tests.yml`) green across Linux, Windows, and macOS.
   - Create local annotated tag: `git tag -a vX.Y.Z -m "Release vX.Y.Z"`.
2. **Ring 1 — CI Dry Run:**
   - Trigger `.github/workflows/build-release.yml` via `workflow_dispatch` on `master`.
   - Download built artifacts and smoke-test `--version`, `--help`, and `info` with real hardware on Linux and Windows.
3. **Ring 2 — Tagged GitHub Release:**
   - Push tag (`git push origin vX.Y.Z`) and verify `build-release.yml` publishes all 3 OS assets + SHA-256 checksums (`quarantine-macos` green).
4. **Ring 3 — Post-Shipment Audit & Phase 2 Minor Bump:**
   - Download published Release assets, verify SHA-256 and `--version`, run `python3 scripts/bump_version.py minor` after user review (commit without tag), and archive `P154`.

## Verification
- All `docs/RELEASE_PLAN.md` §6 runbook checkboxes green across Linux, Windows (`fiedle400-win`), and CI (`G9`, `build-release.yml`).
- Published GitHub Release assets match CI SHA-256 checksums and report expected `--version`.
