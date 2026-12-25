# P160: Clean up GitHub Release notes body in `build-release.yml`

## Scope
- **Goal:** Remove the outdated `**Device clock:** ... set-time is unverified` paragraph and the `sudo ./fiedle400_setup-udev.sh` instruction from the GitHub Release body template in `.github/workflows/build-release.yml`, keeping the release notes concise and aligned with `README.md` (verified PO-400 + PO-250 support).
- **Non-Goals:**
  - Do not remove `packaging/linux/fiedle400_setup-udev.sh` itself or drop it from `fiedle400-linux-x64.tar.gz` / `README.md`.
  - Do not alter build, test, or upload steps in `build-release.yml`.
- **Files:**
  - `.github/workflows/build-release.yml`

## Steps
1. **Update `Publish GitHub Release` `body:` in `.github/workflows/build-release.yml`:**
   - Remove the `**Device clock:**` paragraph (`set-time` is verified and device clock details belong in `README.md` / `docs/PROTOCOL.md`, not release notes).
   - Remove the `sudo ./fiedle400_setup-udev.sh` / `fiedle400 selftest` setup details from the Linux bullet (keep the Linux bullet concise: extract `fiedle400-linux-x64.tar.gz` and run `./install.sh`, referring to `README.md` for device access setup if needed).
   - Update the release heading/copy to reflect Pulox PO-400 & PO-250 support consistently with `README.md`.
2. **Validate YAML:**
   - Confirm `.github/workflows/build-release.yml` parses cleanly via Python `yaml` / `unittest`.

## Verification
- `python3 -m unittest discover -s tests -t .`
- `.venv/bin/python -m ruff check fiedle400 tests scripts && .venv/bin/python -m mypy fiedle400`
- Visual inspection of the `body:` block in `.github/workflows/build-release.yml`.
