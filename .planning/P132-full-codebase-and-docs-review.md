# P132: Full codebase and docs review (multi-step audit)

## Question & Constraints
- **Question:** Where do code, tests, scripts, packaging/CI, or docs drift from `AGENTS.md`, `.agents/rules/code-review-standards.md`, `.agents/rules/coding-conventions.md`, and `.agents/supernature.md` after the `P040`/`P128`/`P129`/`P130`/`P131` changes?
- **Observed Context:** Version `0.6.1` (`206+` staged files since `0.5.15`); `fiedle400/` (`~7.4k` lines), `tests/` (`~10.5k` lines), `docs/` + root markdown (`~4.4k` lines). `.venv/bin/python -m pyflakes fiedle400 tests scripts` exits `0`, `python3 -m unittest discover -s tests -t .` passes (`620` tests), and `DISPLAY=:0` GUI tests pass (`32/32`).
- **Unknowns:**
  - Dead code, helper duplication, or subtle edge cases in newly added/refactored `wizard.py`, `wizard_gui.py`, `cli.py`, `browser.py`, `device_helpers.py`, and clockless `P130` paths.
  - Coverage proportionality, weak assertions, or environment-dependent tests across `tests/`.
  - Stale TUI/`read-time`/`detect`/`view --convert`/ticket references, broken links, or protocol/format doc drift across `README.md`, `CHANGELOG.md`, `docs/`, and `.agents/`.
  - Packaging, `fiedle400.spec`, `install.sh`, `fiedle400.iss`, and CI workflow discrepancies.
- **Safety Boundaries:**
  - Read-only research during passes (no speculative refactors mid-audit).
  - Never send destructive opcodes (`clear` / `AE` / `AA`) to attached hardware (`/dev/ttyUSB0`).
  - Add no runtime dependencies.
  - Preserve CRLF/NUL in `analysis/*.md`.

## Investigation Passes
1. **Pass 1 — UI, CLI & Config:** `fiedle400/cli.py`, `browser.py`, `device_helpers.py`, `console.py`, `wizard.py`, `wizard_gui.py`, `config.py`, `scripts/wizard_gui_mockup.py` + matching tests (`test_cli_*.py`, `test_wizard*.py`, `test_console.py`, `test_config.py`, `test_version.py`).
2. **Pass 2 — Export, Recording, Viewer & Desaturation:** `fiedle400/export.py`, `recording.py`, `desaturation.py`, `spo2_viewer.py` + matching tests (`test_export_*.py`, `test_recording.py`, `test_desaturation*.py`, `test_spo2_viewer.py`).
3. **Pass 3 — Engines & Protocol Decoders:** `fiedle400/engine/*.py`, `fiedle400/protocol/*.py`, `fiedle400/serial_engine.py` + matching tests (`test_engine_review_t112.py`, `test_decoder_review_t113.py`, `test_protocol*.py`, `test_manual_mode.py`, `test_serial_engine.py`, `test_clear.py`, `test_pcap_decoder.py`).
4. **Pass 4 — Transports, Simulator & Capture Tools:** `fiedle400/hid_driver.py`, `serial_port.py`, `tests/hwsim.py`, `tests/capture_tools/*.py` + matching tests (`test_hid_driver.py`, `test_serial_port.py`, `test_serial_emulator.py`, `test_transport_review_t114.py`, `test_hwsim_*.py`, `test_device_live.py`, `test_live_harness.py`, `test_preflight_long_t117.py`).
5. **Pass 5 — Packaging, Scripts & CI:** `pyproject.toml`, `fiedle400.spec`, `packaging/**`, `scripts/*.py`, `.github/workflows/*.yml` + matching tests (`test_install_script.py`, `test_setup_udev_script.py`, `test_check_spo2_assistant_report.py`).
6. **Pass 6 — User, Architecture, Process & Release Docs:** `README.md`, `CHANGELOG.md`, `AGENTS.md`, `docs/ARCHITECTURE.md`, `docs/WIZARD_UI.md`, `docs/PACKAGING.md`, `docs/RELEASE_PLAN.md`, `.agents/supernature.md`, `.agents/rules/*.md`.
7. **Pass 7 — Protocol/Format Specs & Cross-Check:** `docs/PROTOCOL.md`, `docs/PROTOCOL_B.md`, `docs/CMS50_COMPATIBILITY.md`, `docs/SPO2_FORMAT.md`, `docs/SPO2_ASSISTANT_CHECKS.md`, `.planning/README.md` (verify captures > docs > code hierarchy and hypothesis labels).

## Findings
*(To be populated during passes: confirmed evidence, file/line citations, severity-tiered findings [Blocker / Bug / Debt / Doc drift], and ruled-out concerns.)*

## Exit Condition
Complete severity-tiered findings register covering all 7 passes, triaged with user approval into:
- Small verified doc/code fixes (gated by `.venv/bin/python -m pyflakes fiedle400 tests scripts`, `python3 -m unittest discover -s tests -t .`, `DISPLAY=:0` GUI tests, and `FIEDLE400_PREFLIGHT=1`), or
- Follow-up `P<NNN>` plans for non-trivial items,

then archive `P132` into `.planning/archive.md`.
