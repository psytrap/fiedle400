# P159: Re-enable macOS CI tests and release asset

## Scope
- **Goal:** Restore `macos-latest` in `.github/workflows/tests.yml` and `.github/workflows/build-release.yml` (build matrix, `quarantine-macos`, `release.needs`, and Release notes bullet) once GitHub's hosted macOS runner pool stabilizes.
- **Non-Goals:**
  - Do not change Linux or Windows build, installer, or smoke-test steps.
  - Do not add Apple code signing or notarization (`RELEASE_PLAN.md` standing decision `D1`).
- **Files:**
  - `.github/workflows/tests.yml`
  - `.github/workflows/build-release.yml`

## Steps
1. **Restore macOS in `.github/workflows/tests.yml`:**
   - Re-add `macos-latest` to `jobs.test.strategy.matrix.runner` (`[ubuntu-latest, windows-latest, macos-latest]`) and remove the `P159` comment.
2. **Restore macOS in `.github/workflows/build-release.yml`:**
   - Re-add `{"os":"macos","runner":"macos-latest","arch":"arm64","asset_name":"fiedle400-macos-arm64"}` to `jobs.build.strategy.matrix.include`.
   - Restore `quarantine-macos` `if: ${{ !inputs.windows_only }}` and re-add `quarantine-macos` to `jobs.release.needs`.
   - Restore the `fiedle400-macos-arm64` download and `xattr -d com.apple.quarantine` instructions in `jobs.release` body.
3. **Verify on GitHub Actions:**
   - Push to `master` and confirm `tests.yml` passes on `macos-latest`.
   - Trigger `build-release.yml` via `workflow_dispatch` (`windows_only: false`) and confirm `Build macos (arm64)` and `macOS Quarantine Check` succeed.
4. **Ship macOS in GitHub Release:**
   - Tag and publish the next release (`v0.6.12`, or attach the verified `fiedle400-macos-arm64` asset to the active release if no code changed) so all three OS assets (`linux-x64`, `windows-x64` + `setup.exe`, `macos-arm64`) are published together, verify SHA-256 in Ring 3, and run the Phase 2 minor bump (`0.7.0`).

## Verification
- `python3 -m unittest discover -s tests -t .`
- `.venv/bin/python -m ruff check fiedle400 tests scripts && .venv/bin/python -m mypy fiedle400`
- GitHub Actions `tests.yml` (`macos-latest`) and `build-release.yml` (`Build macos (arm64)` + `macOS Quarantine Check`) green.
- No docs affected (`docs/RELEASE_PLAN.md` and `README.md` already document macOS).
