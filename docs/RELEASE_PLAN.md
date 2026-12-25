# 🚀 fiedle400: Test & Release Plan

- **Scope:** Tagged GitHub Releases of `fiedle400` (standalone Linux x64 tarball, Windows x64 installer + portable EXE, macOS arm64 binary).
- **Release Channel:** Beta (`prerelease: false` in [build-release.yml](../.github/workflows/build-release.yml)).
- **Source of Truth:** Current version lives in `pyproject.toml` and `fiedle400/__init__.py`; shipped release history lives in [CHANGELOG.md](../CHANGELOG.md) and git tags.

---

## 1. 🏷️ Version Strategy

| Phase | When | Command | Effect |
| :--- | :--- | :--- | :--- |
| **Phase 1 — Pre-Flight (Patch)** | Start of a release candidate | `python3 scripts/bump_version.py patch` | Produces the RC version to test, tag, and ship (`X.Y.Z` → `X.Y.(Z+1)`). |
| **Phase 2 — Post-Shipment (Minor / Major)** | After Ring 3 verification and user review | `python3 scripts/bump_version.py minor` *(or `major`)* | Opens the next milestone on `master` (no tag). |

**Rules**
- **Single source of truth:** `scripts/bump_version.py` updates both `pyproject.toml` (`[project].version`) and `fiedle400/__init__.py` (`__version__`); `G3` enforces parity.
- **Patch-bump freely:** Bump patch whenever a change produces a different artifact so distinct builds never share a version.
- **`major` vs. `minor`:** Use `major` only for breaking CLI changes (renamed subcommands/flags, changed default format or output location); use `minor` for everything else.
- **Diff audit before every tag:** `git diff --stat v<prev>..HEAD && git diff v<prev>..HEAD` must show zero debris (no `output/`, `.dump`/`.spo2` captures, `egg-info`, or scratch archives).

---

## 2. ✅ Pre-Flight Quality Gates

Pre-flight mandates a clean, committed working tree (`git status --porcelain` empty) before running `G5`/`G6`/`G9` or tagging, and is complete only after that exact commit is pushed and `G9` ([tests.yml](../.github/workflows/tests.yml)) has reported back.

```bash
python3 scripts/bump_version.py patch                                                              # Phase 1
git diff --stat && git diff                                                                        # diff audit
python3 -m unittest discover -s tests -t . -v                                                      # G1 / G2 / G3
.venv/bin/python -m ruff check fiedle400 tests scripts && .venv/bin/python -m mypy fiedle400        # static check
DISPLAY=:0 python3 -m unittest tests.test_wizard tests.test_wizard_gui tests.test_wizard_gui_mockup -v  # local GUI
python3 -m fiedle400 --version && python3 -m fiedle400 --help                                      # G4 smoke
FIEDLE400_PREFLIGHT=1 python3 -m unittest tests.test_preflight_long tests.test_serial_emulator -v  # G11
for d in /sys/class/tty/ttyACM*; do [ -e "$d" ] && [ "$(cat "$d/device/../idVendor" 2>/dev/null)" = "2341" ] && echo "/dev/$(basename "$d") (2341:$(cat "$d/device/../idProduct" 2>/dev/null))"; done  # G12 read-only Uno check (or: arduino-cli board list)
git commit -m "chore(release): vX.Y.Z" && git status --porcelain                                   # clean committed tree required before G5/G6/G9
.venv/bin/python -m PyInstaller --clean -y fiedle400.spec && ./dist/fiedle400 --version && ./dist/fiedle400 info && ./dist/fiedle400 sessions  # G5
FIEDLE400_LIVE=1 .venv/bin/python -m unittest tests.test_device_live -v                            # G6
fiedle400 selftest                                                                                 # read-only quick check
fiedle400 download && fiedle400 view                                                               # G7 (no -s filter)
git push                                                                                           # triggers G9
```

| Gate | Requirement | Blocking? |
| :--- | :--- | :--- |
| **G1 Mock & simulator suite** | `python3 -m unittest discover -s tests -t .` passes with `0` failures/errors on system `python3` (includes `tests/test_serial_engine.py` mock long Auto/Manual tests). Only opt-in live/pre-flight tests and headless GUI tests (when no display is available) may skip; skip count must not vary with attached hardware. | Blocking |
| **G2 Capture regression** | `tests/test_pcap_decoder.py` runs (never skips) against `analysis/bum400_20260906_100516.pcap`. | Blocking |
| **G3 Version sync** | `tests/test_version.py` confirms `pyproject.toml`, `fiedle400.__version__`, and `fiedle400 --version` match. | Blocking |
| **G4 Zero-dependency Linux** | `python3 -m fiedle400 --help`, `info`, `sessions`, `download`, `view --help`, and `convert --help` run using Python stdlib only (no third-party packages). | Blocking |
| **G5 Frozen binary (local)** | PyInstaller binary (`dist/fiedle400` on Linux; installed binary on Windows) executes `info` and `sessions` against a real PO-400 holding stored data (not an empty device; `--version`/`--help` alone do not prove the `hid` extension loads). | Blocking for tags |
| **G6 Live hardware (local)** | `FIEDLE400_LIVE=1 .venv/bin/python -m unittest tests.test_device_live -v` passes with a real PO-400 attached (Linux: `hidraw` and `hid`; Windows: `hid`; serialized via lock file). | Blocking for tags |
| **G7 Visual & data check (local)** | Download all sessions (no `-s` filter) from a real finger-on-probe recording to `.html` (default) plus `.spo2`/`.csv`/`.json`, inspect via `fiedle400 view`, and confirm physiologically plausible SpO2/HR values per [implausible_data_warning.md](../.agents/rules/implausible_data_warning.md). | Blocking for tags |
| **G8 Output location** | Default exports write to cwd or configured `--workdir`, never a hard-coded `output/`; help text matches. | Blocking |
| **G9 GitHub CI** | Working tree must be clean and committed (`git status --porcelain` empty) so local gates, CI, and tags verify the exact same commit. [tests.yml](../.github/workflows/tests.yml) (`ubuntu-latest` with `xvfb-run` + `ruff` + `mypy`, `windows-latest`, `macos-latest`, Python `3.11`) checked on the exact commit being tagged. | Required for pre-flight; non-blocking if external runner flake is verified |
| **G10 README freshness** | Re-read [README.md](../README.md) end to end against current GUI/CLI behavior, device support matrix, and install/uninstall instructions before tagging. | Blocking |
| **G11 Pre-flight long simulation** | `FIEDLE400_PREFLIGHT=1 python3 -m unittest tests.test_preflight_long tests.test_serial_emulator -v` passes on system `python3` (no hardware): rough-framing PO-400 HID, PO-250 serial, and C++ host-sim long runs. | Blocking |
| **G12 Arduino Uno hardware emulator (local)** | Run the read-only Uno detection check (`arduino-cli board list` and/or Linux `/sys/class/tty/ttyACM*` `idVendor=2341`, explicitly ignoring unrelated boards like ESP32 `303a:1001`). If an Uno is detected, **prompt the user before touching or flashing the board** (choose between read-only testing of the already-flashed sketch vs. flashing all 5 sketches in [hardware/serial-emulator/](../hardware/serial-emulator/): `po250`, `po300`, `cms50f`, `po300-long`, `po300-long-manual`), then remove `output/emu_build/` and temporary CSVs so `git status --porcelain` stays empty. If no Uno is detected, record `G12: skipped (no Arduino detected)`. | Conditional (prompt when Uno attached; required only when serial transport or storage framing changed) |
| **G13 Real PO-400 long recording** | Real PO-400 recording `> 16,383 s` (`4h 33m`) verified complete with no wrap-around (passed in `P118`, 2026-12-24: `20,175` samples / `5h 36m 15s`, `sub_top` confirmed). | Regression-only (re-run only when `9D 04` offset math or Auto-mode storage framing changes) |
| **G14 Supernature check** | Prompt the user whether to run a `/supernature` audit against [supernature.md](../.agents/supernature.md) before tagging. | Prompt required; execution optional |
| **G15 SpO2 Assistant check** | Run `python3 scripts/make_spo2_assistant_check.py output/spo2-assistant-check`, open `spo2_assistant_check.spo2` in Windows `SpO2 Assistant`, and confirm readability + event triggers match `expected_summary.json` / `spo2_assistant_check.html`. | Optional (recommended when `.SpO2` export or event-detection logic changes) |

---

## 3. 🎯 Release Policies & Open Findings

### 3a. Standing Decisions (`D1`–`D4`)

| ID | Policy | Details |
| :--- | :--- | :--- |
| **D1 Code signing** | Unsigned binaries | Release notes document Windows SmartScreen, macOS `xattr -d com.apple.quarantine`, and SHA-256 verification. |
| **D2 macOS verification** | CI-only gate | No local Mac hardware; [tests.yml](../.github/workflows/tests.yml) (`macos-latest`) plus [build-release.yml](../.github/workflows/build-release.yml) smoke test and `quarantine-macos` job are the sole gates. |
| **D3 Python & OS floors** | Python `3.11+` | Enforced via `pyproject.toml`; Linux binaries build on `ubuntu-22.04` (glibc `2.35+`). |
| **D4 Windows floor & cadence** | Windows `8.1+` x64 | Stock HID driver (no Zadig). CI runs mock/simulator tests (`FakeHidDevice`) on every push; real-hardware `G5`/`G6` run on a physical Windows machine at release candidates only (see [WINDOWS_TESTING.md](WINDOWS_TESTING.md)). |

### 3b. Open Findings

- **`T8` (won't-fix):** Linux `hid` (libusb) backend intermittently drops unlock/clock replies (`hidraw` is supported on Linux; not a release blocker).
- **Open hardware follow-ups:** See [.planning/README.md](../.planning/README.md) (`P072`–`P074`, `P078`, `P085`, `P102`, `P108`, `P119`).

---

## 4. 🚦 Rollout Rings

1. **Ring 0 — Local Release Candidate:** Run Phase 1 (`scripts/bump_version.py patch`), diff audit, `G1`–`G8` and `G10`–`G14`, push commit, confirm `G9`, and create a local annotated tag: `git tag -a vX.Y.Z -m "Release vX.Y.Z"`.
2. **Ring 1 — CI Dry Run:** Trigger [build-release.yml](../.github/workflows/build-release.yml) via `workflow_dispatch` on `master` (release job skipped). Download built artifacts and smoke-test `--version`, `--help`, and `info` with real hardware on Linux and Windows.
3. **Ring 2 — Tagged GitHub Release:** Push tag (`git push origin vX.Y.Z`). [build-release.yml](../.github/workflows/build-release.yml) runs `tests.yml` (verifying tag matches `fiedle400.__version__`), builds all three OS assets, runs `quarantine-macos`, and publishes the GitHub Release (`prerelease: false`). See [PACKAGING.md](PACKAGING.md) for asset details.
4. **Ring 3 — Post-Shipment Audit & Feature Bump:** Download published assets from the Release page, verify SHA-256 against CI artifacts, and confirm `--version`. After user review, run Phase 2 (`python3 scripts/bump_version.py minor`, commit without tag).

---

## 5. ↩️ Rollback

- **P0 (crash, data corruption, unintended erase):** Mark the GitHub Release as pre-release or remove broken assets, `git revert` the offending commit, and ship a new patch release (`vX.Y.(Z+1)`). Never move or force-push an existing tag.
- **P1 (decode edge case, UI/cosmetic):** Fix forward in the next cycle (`download` is read-only, so users can re-download).

---

## 6. 📋 Per-Release Runbook Checklist

- [ ] Phase 1: `python3 scripts/bump_version.py patch`
- [ ] Diff audit: `git diff --stat && git diff` (zero debris)
- [ ] `G1`–`G4`, `ruff` + `mypy`, and GUI tests green locally
- [ ] `G10`: [README.md](../README.md) reviewed against current behavior
- [ ] `G11`: `FIEDLE400_PREFLIGHT=1` long simulation green (`tests.test_preflight_long` + `tests.test_serial_emulator`)
- [ ] `G12`: Read-only Uno detection run; if detected, user prompted and run/cleanup completed (or recorded skipped if no Uno attached)
- [ ] `G13`: Real PO-400 long recording verified (`P118` baseline; re-run only if `9D 04` offset math or Auto framing changed)
- [ ] `G14`: User prompted on `/supernature` check
- [ ] `G15` *(optional)*: `python3 scripts/make_spo2_assistant_check.py output/spo2-assistant-check` → open `spo2_assistant_check.spo2` in Windows `SpO2 Assistant` and confirm readability + event triggers match `expected_summary.json` / `spo2_assistant_check.html` (recommended when `.SpO2` export or event-detection logic changes)
- [ ] All changes committed & working tree clean (`git status --porcelain` empty) before `G5`/`G6`/`G9`
- [ ] Commit pushed & `G9` verified green across Linux, Windows, and macOS
- [ ] `G5`: Built binary runs `info`/`sessions` against real stored data (Linux & Windows)
- [ ] `G6`: `FIEDLE400_LIVE=1` suite passes (Linux `hidraw` + `hid`, Windows `hid`)
- [ ] `G7`: Full download (no `-s` filter) visually acknowledged via `fiedle400 view`
- [ ] Ring 0: Local annotated tag `vX.Y.Z`
- [ ] Ring 1: `workflow_dispatch` dry run & artifact smoke tests passed
- [ ] Ring 2: Tag pushed & GitHub Release published
- [ ] Ring 3: Published asset SHA-256 and `--version` verified
- [ ] Phase 2: `python3 scripts/bump_version.py minor` after user review
