# 📦 Planning Archive

Minimal archive of completed plans (and historical `T-NNN` tickets migrated from `.ticket/DONE.md`), grouped by ISO week (`%G-W%V`, Monday start). Plan files are deleted on close; add a one-line summary here and remove the row from `.planning/README.md`.

## Completed Plans & Historical Tickets

### 2026-W52 (Mon 2026-12-21 to Sun 2026-12-27)

| Plan | Summary |
| :---: | :--- |
| `P154` | Shipped GitHub Release `v0.6.11` (https://github.com/psytrap/fiedle400/releases/tag/v0.6.11) after completing `P023`, `P151`, and `P153`, executing full pre-flight gates (`G1`–`G14`, Linux PO-400 + Windows PO-250 + Arduino Uno 5/5 sketches), verifying Ring 2 CI (`build-release.yml` Run `51810155782`, Linux x64 + Windows x64 + Windows Installer; macOS temporarily omitted via `P159` due to GitHub runner queue backlog) and Ring 3 byte-for-byte SHA-256 + unpacked binary `--version` audit, and bumped `master` to `0.6.12` (patch bump pending macOS `P159`) |
| `P023` | Implemented HTML viewer area-exclusion selection and `#spo2-state.excluded_ranges` persistence (`fiedle400/viewer/`): added static hatched `Excluded` swatch and one-shot `Exclude` button in `#legend`, always-visible `#excludedBar` with clickable range chips (zoom + single `×` removal) and `Clear all`, `normalizeExcludedRanges()` clamping/sorting/merging, in-memory `null`-masking (`effectiveSpo2`/`effectivePulse`) matching `SpO2.exe`'s verified "Exclude data" semantics while keeping raw `#spo2-data` immutable, hatched slate-grey `<canvas>` overlay behind curves + `(excluded)` hover tooltip, always-visible `No-signal / probe-out` + `Excluded` + `Non-effective (artifact)` union rows and `Pulse-rate analysis` group header in `stats()`, clean `_edited.html` / frozen `_report.html` serialization and print rules, Python/Node.js tests, and `docs/SPO2_FORMAT.md` §7.1–§7.2 + `docs/DECISIONS.md` `D-10` sync |
| `P151` | Added configurable default desaturation (`drop` 1–20%, `min_time` 1–180 s, `criteria` 1–99%) and pulse-rate (`drop` 2–20 bpm, `min_time` 1–180 s) event parameters in `fiedle400/config.py` (`event_parameters` key with per-field fallback, validation, and reset), wired `fiedle400 config` (`--desat-*`, `--pulse-*`, `--reset-event-defaults`) plus `download`/`view`/`convert` in `cli.py`, threaded optional `event_parameters` through `spo2_viewer.py`/`export.py`/`browser.py`/`wizard.py` (keeping `build_viewer_html()` machine-independent when omitted), updated `wizard_gui.py` to the 4-row footer with the modal **Event defaults** dialog (`2.10`), added unit/GUI tests, and synced `README.md` and `docs/WIZARD_UI.md` |
| `P153` | Created 10 h (`36,000` s) `scripts/make_spo2_assistant_check.py` generator (`spo2_assistant_check.{spo2,html}`, `expected_summary.json`), added optional pre-flight Gate `G15` in `docs/RELEASE_PLAN.md`, and validated `spo2_assistant_check.spo2` end-to-end in real Windows 8.1 `SpO2 Assistant` (`19/19` XML report metrics exact match + full 10 h overview chart and event ticks confirmed; logged in `docs/SPO2_ASSISTANT_CHECKS.md`) |
| `P085` | Closed as completed: resolved via `ERASE_SETTLE_SECONDS = 3.0` + `list_sessions()` 3× empty retry, with the remaining silent-device false-positive path closed in `P147` (`P082` archived) |
| `P073` | Closed as completed: all criteria verified on real PO-400 hardware (`A1 00` → `D1 00 00`, `A1 01` → `D1 01 00`, recording erased cleanly and `sessions` empty afterward) |
| `P072` | Closed as completed: `SpO2.exe` static analysis (`A1 00`/`A1 01`), `_clear_manual()`, `TestClearManual`, `docs/PROTOCOL.md` §3.14 G, and real PO-400 confirmation (`P073`) complete |
| `P152` | Independently verified Basal SpO2 (`0x54ced1..0x54d059`, inclusive `start..nadir`, no `criteria` dependency) and pulse-rate events (`0x532b39..0x532c20`, all 7 args + XML `0x4fd8e1..0x4fdb63`, `0x4c2200` valid check) via `SpO2.exe` disassembly with 1:1 parity to `desaturation.py`/`spo2_viewer.js`, audited all 3 real `.SpO2` captures in `archive/captures/po400/` cleanly through `read_spo2_file`, updated `docs/SPO2_FORMAT.md` §7.1/§7.3, and closed `P021`/`P035`/`P070` |
| `P070` | Closed after `P152` triage: `SpO2.exe` is a frozen legacy binary already runtime-validated across 3 parameter runs in `T-019`, and `tests/test_desaturation_js_parity.py` locks Python and JS parity continuously |
| `P035` | Closed after `P152` static verification: `SpO2.exe` disassembly proved Basal SpO2 (`0x54ced1..0x54d059`) and pulse-rate event detection/reporting (`0x532b39..0x532c20`, shared detector class runtime-validated in `T-019`) with zero bugs found; proof recorded in `docs/SPO2_FORMAT.md` §7.1/§7.3 |
| `P021` | Closed after `P152` audit: all 3 real `.SpO2` captures in `archive/captures/po400/` (including a 94% probe-out 12,205-sample file) decoded cleanly via `read_spo2_file`, and automated tests cover clocked, clockless PO-250, probe-out, malformed/truncated files, and 12h gap padding |
| `P150` | Consolidated flat protocol wire, storage, series, and decompression constants into grouped `IntEnum` namespaces in `fiedle400/protocol/models.py` (re-exported via `fiedle400/protocol/__init__.py`): extended `Framing` (`SEVEN_BIT_MASK`, `SEVEN_BIT_SHIFT`, `MSB_BIT`), moved/extended `StorageSubcommand` (`INIT`, `READ_BLOCK`, `DELETE`), added `Series` (`SPO2`, `PULSE`) and `Decompression` (`ED_SUBFRAME_*`, `ED_STORED_SUBTYPE`, `NIBBLE_*`, `DYNAMIC_BASE_ESCAPE`, `EOF_TERMINATOR_BYTE`); migrated all callers across `fiedle400/` and `tests/`, removed redundant flat definitions/re-exports, and synced `.agents/rules/coding-conventions.md` §2 |
| `P149` | Added bounded boot-settle retry (`SCAN_BOOT_RETRY_ATTEMPTS = 2`, `SCAN_BOOT_RETRY_DELAY_SECONDS = 0.9`, injectable `sleep_function`) to `WizardController.scan()` (`fiedle400/wizard.py`) so hot-plugged PO-400 devices that open USB HID before finishing MCU boot (`hardware_id is None`, non-`cms50f37`) re-probe metadata and sessions cleanly instead of sticking on `"PO-x00 family device (model not reported)"`, with unit tests in `tests/test_wizard.py` |
| `P148` | Replaced raw protocol opcodes, bitmasks/shifts (`0x7F`/`0x80`/`<< 7`/`>> 7`), frame/report lengths (`64`/`30`/`27`/`21`), and sentinel bytes across `tests/` (`hwsim.py`, `test_protocol_b.py`, `test_clear.py`, `test_manual_mode.py`, `test_protocol.py`, `test_serial_engine.py`, `test_hwsim_realtrace.py`, `test_hwsim_linux.py`, `test_hwsim_hidbackend.py`, `test_serial_port.py`, `test_serial_emulator.py`, `test_preflight_long.py`, `test_cli_graceful.py`, `test_hid_driver.py`) with canonical `fiedle400.protocol` constants while preserving recorded wire-capture golden checks |
| `P147` | Hardened `SerialDeviceEngine._clear_auto()` and `_clear_manual()` (`fiedle400/engine/device.py`) against false-positive empty re-lists on silent/powered-off devices: `_clear_auto_all()` now returns its `ED 7F` status byte, non-zero `ED 7F` / `D1` statuses fail immediately, and an empty post-erase listing without an explicit status `0` ACK requires a read-only liveness probe (`_device_is_responsive()` via `read_rtc_time()` / `read_device_id()`); added 8 unit tests in `tests/test_clear.py` (`TestClearLivenessGuard`) |
| `P082` | Closed as not reproducible from the pre-`P085`/`P091` codebase (clean across repeated real-hardware wizard runs including the messy multi-session precondition); its remaining silent-device false-positive path is closed by `P147` |
| `P071` | Fixed Manual-mode subframe MSB reassembly (`fiedle400/protocol/manual.py` `decode_subframe`) by restoring bit 7 of payload bytes `5..18` from bytes `3..4` (`SpO2.exe` `0x4e8ac9..0x4e8b4d`), synced 7-bit-safe Manual-mode encoders in `tests/hwsim.py` (`manual_data_subframe`) and `hardware/serial-emulator/emulator.h` (`send_manual_series`), updated `tests/test_manual_mode.py` for true decoded capture values plus negative high-nibble delta / Pulse `>= 128` bpm / all-`0xFF` Pulse / `D0` kind `0/1/4` tests, and documented all three findings (`bytes 3..4`, `D0` kind, `D0` bytes `8..9` millisecond hypothesis) in `docs/PROTOCOL.md` §3.14 |
| `P091` | Replaced the racy snapshot-and-drain in `SerialDeviceEngine._flush_before_command()` (`fiedle400/engine/device.py`) with a generation-stamped condition-variable barrier (`_sync_cond`, `_flush_gen`, `_flushing`, `_last_empty_gen`, `FLUSH_BARRIER_TIMEOUT = 0.2`) that wakes the idle background HID reader immediately, discards in-flight and pre-flush reports until an empty read at the new generation, and wakes immediately on disconnect/stop; added deterministic concurrency and stress tests (`TestBackgroundReaderFlushBarrier`) in `tests/test_serial_engine.py` |
| `P056` | Added full-width `13.5em` free-text **Comment** field (`#commentSection`, `#commentInput`, `#commentStatic`) at the end of the HTML viewer (`fiedle400/viewer/`), persisted in `#spo2-state.comment` across Original / `_edited.html` / `_report.html` (escaping `<` as `\u003c`), disabled/rendered as static box in `body.frozen` and always printed in `@media print` (showing muted italic `None` when empty), with Python/Node.js tests and `docs/DECISIONS.md` `D-10` sync |
| `P146` | Implemented PO-400 Device ID read/write (`8E 03 11` → `0xFE 03` and `0x8F 0x03` → `0xFF 00 7F` ACK per `SpO2.exe` static analysis, validated against `^[A-Za-z0-9 _+-]{1,7}$` with non-space requirement; refused on Protocol B `Cms50F37Engine`) and replaced "username" with **ID** / **Device ID** across `protocol/`, `engine/`, `config.py` (with legacy `"username"` fallback), `cli.py` (`set-id`, `config --device-id`, `info`, `download`/`view`/`convert`), `wizard.py` / `wizard_gui.py` (**ID** row + **Set ID** dialog), `export.py` / `browser.py`, and `viewer/` (`ID:`, `#deviceIdInput`/`#deviceIdStatic` with free UTF-8 text, `#spo2-state.device_id` with legacy `user_name`/`username` hydration); synced `docs/PROTOCOL.md`, `docs/DECISIONS.md` (`D-07`, `D-10`), `docs/ARCHITECTURE.md`, `README.md`, and unit/Node.js tests |
| `P145` | Implemented unified `<script id="spo2-state" type="application/json">` viewer state, inline editable `#userNameInput` + static `#userNameStatic` mirror with live `document.title` sync, `.actionBar` (`Save as edited HTML`, `Save as Report`, `Print`) above `#legend`, clean DOM-clone serializer with `showSaveFilePicker` (`AbortError` + `startIn` reuse) and `<a download>` `Blob` fallback, frozen `_report.html` read-only mode (`Report (read-only)` badge + `#frozenParametersSummary`), landscape `@media print` polish, sanitized `<username>_<timestamp>.<ext>` default filenames across all export formats (`.html`, `.spo2`, `.csv`, `.json`) with `fiedle400` fallback, Node.js/unit tests, and `docs/DECISIONS.md` `D-10` |
| `P058` | Consolidated into `P145` (inline editable username in HTML viewer with `#spo2-state` persistence and `<title>` sync) |
| `P024` | Consolidated into `P145` (parameter/toggle persistence via unified `#spo2-state` JSON and Original / `_edited.html` / `_report.html` save model) |
| `P069` | Added zero-dependency Node.js behavioral test suite (`tests/test_spo2_viewer_js.py`) with a stub DOM + Canvas 2D recording harness covering initial `render()`/`stats()` (DPR scaling, axes, series gaps, grey no-signal `P067` + red/amber event band draw order), channel & event-band checkbox toggles (`P076`), click-drag zoom + jitter guard + `#resetZoom`, hover tooltip + `mouseleave`, live `recomputeEvents`/`recomputePulse` + invalid-input guards, and `resize`/`beforeprint`/`afterprint` fixed `CSS_HEIGHT` preservation; trimmed superseded JS source-substring checks in `tests/test_spo2_viewer.py` and synced `docs/ARCHITECTURE.md` §4 |
| `P060` | Moved `spo2_viewer.py` into `fiedle400/viewer/` (`__init__.py`, `spo2_viewer.py`, `spo2_viewer.html`, `spo2_viewer.js`) with assets loaded via `importlib.resources` and inlined at export time into one self-contained HTML file (`D-02`), updated callers/tests, wired `pyproject.toml` package-data and `fiedle400.spec` `datas`/`hiddenimports` (verified with PyInstaller offline smoke), and synced `docs/DECISIONS.md` and `docs/ARCHITECTURE.md` |
| `P076` | Added independent `#showDesaturationEvents` (red `.dot` swatch) and `#showPulseEvents` (amber `.dot` swatch) legend checkboxes in `fiedle400/spo2_viewer.py`, gated red/amber event bands on `show.spo2 && show.desaturation_events` and `show.heart_rate && show.pulse_events`, wired `change` listeners, and added unit tests in `tests/test_spo2_viewer.py` |
| `P067` | Shaded contiguous no-signal/probe-out runs (`spo2` null/undefined or outside `1..100`) on the HTML viewer chart in `fiedle400/spo2_viewer.py` with subtle grey bands (`rgba(160,160,160,0.22)`, `Math.max(2, ...)` width for 1-sample runs) drawn behind event bands and series lines, with unit tests in `tests/test_spo2_viewer.py` |
| `P045` | Fixed pulse-rate `max_time` ownership in `fiedle400/spo2_viewer.py` (`analysis["pulse"]["parameters"]["max_time"]`, `recomputePulse()`, and `stats()` using `pulseParameters.max_time`), kept the SpO2 Assistant `descent_start = 0` falsy-sentinel behavior in `desaturation.py` and JS, and pinned both in `tests/test_spo2_viewer.py` and `tests/test_desaturation_js_parity.py` |
| `P144` | Dissolved all 6 ticket/plan-named test files (`test_p132_fixes.py`, `test_cli_review_t111.py`, `test_engine_review_t112.py`, `test_decoder_review_t113.py`, `test_transport_review_t114.py`, `test_export_review_t115.py`) into canonical subsystem test modules (`test_clear.py`, `test_protocol.py`, `test_serial_engine.py`, `test_hid_driver.py`, `test_serial_port.py`, `test_cli_graceful.py`, `test_export_spo2.py`, `test_recording.py`), renamed `test_preflight_long_t117.py` → `test_preflight_long.py`, and synced all active references (`docs/RELEASE_PLAN.md`, `.agents/supernature.md`, `tests/hwsim.py`) with exact 649/649 test parity |
| `P140` | Fixed `has_active_series` block-switch state-ordering regression in `SerialPacketDetector._decode_stored_subframe` (`fiedle400/engine/detector.py`) by gating carried series state and resets on `same_block = cls.last_block_id == block_id and cls.last_block_type == is_spo2_block` (covering both cross-channel `1 -> 2` and same-parity `1 -> 3` block switches while preserving checksum-before-mutation on corrupt frames), and added regression tests in `tests/test_p132_fixes.py` |
| `P107` | Cleaned and reorganized `archive/` (346 MB → 254 MB under `archive/captures/{po400,po300,cms50f37-2014}` + `archive/vendor/`, `bum400_download.pcapng` compressed in `captures/po400/raw/`); decision recorded to keep `archive/` as-is |
| `P059` | Added `LICENSE` (THE BEER-WARE LICENSE, Revision 42), wired `license = { file = "LICENSE" }` in `pyproject.toml`, and added `## License & Support` to `README.md` explaining hardware testing contributions |
| `P053` | Configured `Host fiedle400-win` SSH alias in `~/.ssh/config` and updated `~/.ssh/fiedle400_win_ed25519.pub` comment; verified live SSH access to Windows 8.1 x64 (`py -3.11` 3.11.9, `%USERPROFILE%\fiedle400-repo` git clone, `.venv` with `hid` + `PyInstaller`); documented repeatable SSH/cmd/TLS1.2/`G5`/`G6` procedure in `docs/WINDOWS_TESTING.md` and linked from `docs/RELEASE_PLAN.md` and `docs/ARCHITECTURE.md` |
| `P142` | Integrated Arduino Uno hardware emulator (`hardware/serial-emulator/`) into release pre-flight with read-only Uno detection (`idVendor=2341` / `arduino-cli board list`, excluding unrelated boards like ESP32 `303a:1001`), mandatory user prompt before touching/flashing, and post-run cleanup (`output/emu_build/` and temporary CSVs); renumbered `docs/RELEASE_PLAN.md` gates sequentially `G1`–`G14` (eliminating the `G9` gap and splitting long-recording sub-levels into `G11`/`G12`/`G13`) and synced `.agents/supernature.md`, `hardware/serial-emulator/README.md`, `tests/test_preflight_long_t117.py`, and `tests/test_serial_emulator.py` |
| `P061` | Closed as completed: PO-250/PO-300 USB-serial and Protocol B/C download implementation finished and verified on real PO-250 (`P130`/`P133`/`P109`) and Arduino Uno emulator, narrowed to CP210x (`P143`); remaining real PO-300 run (`P102`) and Bluetooth (`P108`) tracked independently |
| `P143` | Narrowed PO-300 transport/model assumptions to CP210x (`10C4:EA60`) USB-serial: registered confirmed PO-250 protocol-B string `"50D(A)+"` in `PROTOCOL_B_MODEL_STRINGS` (`hardware.py`) with neutral `Pulox PO-x00` labeling for unknown protocol-B strings, kept default `115200 8N1` C→B auto-probe unchanged, added read-only `19200 8O1` Protocol A diagnostic helpers (`has_protocol_a_frame`, `probe_legacy_protocol_a`, `probe_cp210x_port`) in `serial_port.py` with unit tests, and synced `docs/ARCHITECTURE.md`, `docs/CMS50_COMPATIBILITY.md`, `docs/PROTOCOL_B.md`, and `P102` |
| `P109` | Closed as completed (superseded by `P130`/`P133`): real PO-250 (`10C4:EA60`, `"50D(A)+"`, Protocol B, clockless) confirmed with `info`/`sessions`/`download` against SpO2 Assistant, and `README.md` updated to verified read-only |
| `P141` | Upgraded static analysis from `pyflakes`-only to `ruff` (`F`, `E`, `W`, `B`, `I`, `UP`, ignoring `E501`) across `fiedle400/`, `tests/`, and `scripts/` plus `mypy` (`check_untyped_defs`, `warn_unused_ignores`, `warn_redundant_casts`, `no_implicit_optional`) across `fiedle400/` with zero `# noqa` and zero `# type: ignore`; fixed all 694 `ruff` findings and 60 `mypy` errors across 14 source modules, enforced both in `.github/workflows/tests.yml`, and synced `.agents/supernature.md`, `.agents/rules/coding-conventions.md`, `README.md`, `docs/RELEASE_PLAN.md`, and `.planning/README.md` |
| `P139` | Refactored lengthy and deeply nested functions into private in-module helpers with zero behavior changes across `device.py` (`download_session` 249→123 L with `_SessionTransferState`, `wait_for_eb_stream` 71→20 L, `read_device_info` 92→52 L, `_manual_series` 88→75 L), `decompression.py` (`decode_ed_subframes` 90→59 L), `parsers.py` (`parse_session_index_table` 87→9 L), `hid_driver.py` (`HidBackend.connect` 76→20 L, `get_descriptor_info` 64→38 L, `LinuxHidrawBackend.get_descriptor_info` 42→32 L), `wizard.py` (`download_sessions` 166→107 L), `wizard_gui.py` (`apply_device_state` 174→27 L, `open_completed_dialog` 98→42 L), and `export.py` (`build_spo2_binary` 92→33 L) |
| `P138` | Replaced unnamed protocol, wire-framing, physiological-bound, binary-header, and pacing/timeout magic numbers across `fiedle400/` with shared named constants (`SEVEN_BIT_MASK`/`SEVEN_BIT_SHIFT`/`MSB_BIT` in `checksums.py`, `ResponseHeader` + `SPO2_*`/`HEART_RATE_*` bounds in `models.py`, reused `Opcode`/`StorageSubcommand`/`Framing.REPORT_LENGTH`, and module constants in decoders, engine, transports, export, recording, desaturation, `wizard_gui.py`, and `browser.py`) with zero runtime behavior changes |
| `P137` | Harmonized Protocol A / B / C nomenclature across `README.md`, `docs/ARCHITECTURE.md`, `docs/PROTOCOL.md`, `docs/PROTOCOL_B.md`, and `docs/CMS50_COMPATIBILITY.md` (zero collisions) and pinned the canonical scheme in `docs/DECISIONS.md` (`D-09`) |
| `P136` | Hardened packaging, CI, and tests: synced `fiedle400.spec` `hiddenimports`, added `convert demo.SpO2` + headless `tkinter`/`wizard_gui` smoke checks and `[regex]::Escape(...)` in `build-release.yml` (synced `docs/PACKAGING.md`), expanded `test_install_script.py` and `test_setup_udev_script.py`, fixed `FakeEngine` mutation + `set_time` tests + duplicate removal in `test_wizard*.py`, isolated `test_export_spo2.py` in `TemporaryDirectory`, patched `VirtualClock` in `test_serial_engine.py`/`test_clear.py`, and cleaned short test identifiers |
| `P135` | Cleaned up protocol, engine, wizard, and tooling debt: deduplicated SpO2/Pulse page-query loops into `read_series_page()` and routed sleeps via `self._sleep` in `device.py`; removed dead protocol APIs/constants (`commands.py` incl. `P132` Bug #6, `parsers.py`, `checksums.py`, `models.py`, `hardware.py`, `cms50f37.py`); fixed `Cms50F37Engine._ask` type annotation, `decode_pcap.py` (`P132` Bug #12), and `coding-conventions.md` naming; deduplicated `wizard.py`/`wizard_gui.py` helpers and documented `spo2_viewer.py` `username` metadata (`P058`) |
| `P132` | Completed 7-pass codebase, tests, packaging/CI, and docs audit (`1` Blocker, `12` Bugs, `19` Debt, `15` Doc drift); landed immediate fixes (fail-closed HID VID/PID & `clear_memory` erase guard, `HidBackend.connect` multi-VID fix, `detector.py`/`decompression.py`/`device.py` frame fixes, `wizard.py`/`wizard_gui.py` handle/cancel/refresh/modal fixes, `install.sh` `FIEDLE400_BIN` & quoted `Exec`, `build-release.yml`/`pyproject.toml`, and Pass 6–7 doc/rule sync) and split follow-ups into `P135`, `P136`, and `P137` |
| `P126` | Adopted Option A (`docs/DECISIONS.md`) as the append-only home for non-obvious "why" constraints (`D-01`–`D-08`), linked it in `docs/ARCHITECTURE.md` §4, and added a decision-log check to `.planning/README.md` archival rules |
| `P134` | Cleaned up `CHANGELOG.md` from `889` lines (`69.8 KB`) to a concise beta (`0.x`) changelog covering `0.6.1 (Unreleased)` and tagged releases `v0.5.0`–`v0.2.1`; removed unreleased micro-patch headings and all three log appendices (`T1`–`T8`, Manual-mode diary, G5/G6 gate log), and cleaned stale `CHANGELOG.md` pointers across `docs/PROTOCOL.md`, `docs/RELEASE_PLAN.md`, `tests/capture_tools/README.md`, and `.agents/rules/` |
| `P133` | Rewrote `README.md` for end-user clarity: GUI + CLI positioning, verified PO-400/PO-250 device matrix, per-OS install/uninstall, 9-command CLI reference, short Development & Testing section, complete docs links, stripped internal ticket IDs; synced PO-250 status and Linux `hid`/libusb note in `docs/ARCHITECTURE.md` |
| `P118` | Completed real PO-400 long-recording capture & offset probe (`28E9:028A`, `50F`, Session #2: `20,175` samples / `5h 36m 15s`, `archive/capture/po400-long-20261224.trace.json` and `po400-long-offsets-20261224.trace.json`, gitignored): passed Gate `G12(c)`, confirmed 3rd `9D 04` offset byte (`sub_top = 0x01` at SpO2 `16384..20175` & Pulse `16384, 20175`), single-reply capacity `>= 20,175`, zero-padded tight 64-byte `hidraw` framing, and past-end `20176` USB reset quirk; removed obsolete `16383 s` warning (`device.py`), widened `record_exchange.py` `parse_offsets`, synced `commands.py`, `hwsim.py`, `emulator.h`, `PROTOCOL.md`, `RELEASE_PLAN.md`, and `test_engine_review_t112.py` |
| `P041` | Closed as Won't Do after real PO-400 (`28E9:028A`, `50F`) hardware check: on-device System menu `ID user` is read-only (long-press does nothing), no PC opcode switches users, and live `0xEC` headers only ever emit `user_id = 1`; documented in `docs/PROTOCOL.md` §3.2 |
| `P131` | Refactored CLI subcommands and helpers: removed `read-time`, `detect`, `download -a/--all/--debug`, and partial `Ctrl+C` saves (`exit 130`); split `view` / `convert`; kept `set-time [TIMESTAMP]` (default system time) and `clear -s` (marked future/unsupported); fixed serial `selftest` HID sysfs skip & `-v` forwarding; embedded `username` and record-based default filenames in CLI exports; extracted `fiedle400/browser.py` and `fiedle400/device_helpers.py` (zero `wizard.py -> cli.py` imports); updated `fiedle400.spec`, `fiedle400.iss`, tests, `README.md`, and `docs/ARCHITECTURE.md` |
| `P128` | Retired the interactive terminal wizard (`run_interactive_wizard`, TUI prompt helpers, `readline`, `--tui`/`--gui` flags), TUI-only `console.py` shims (`enlarge_owned_console`, `pause_before_exit_if_owned`), and `RUNNING_FIEDLE400_TESTS`; switched `install.sh` desktop entry to `Terminal=false`, replaced TUI tests with GUI-launch/headless-hint tests, and synced `README.md`, `docs/ARCHITECTURE.md`, and `docs/PACKAGING.md` |
| `P048` | Retired (superseded by `P128`): the interactive terminal `input()` wizard and `builtins.input` mocking tests were removed |
| `P130` | Aligned clockless PO-250 recordings (`session.timestamp is None`) with SpO2 Assistant: `00:00:00` session start display, elapsed `HH:MM:SS` sample timestamps, zero-date `.SpO2` header `(0, 0, 0, hour, minute, second)` two-way round-trip (`export.py`/`recording.py`), `fiedle400_download_<YYYY-MM-DDTHHMMSS>.<ext>` default filenames, tests, and `PROTOCOL_B.md`/`SPO2_FORMAT.md` sync |
| `P129` | Standardized split dev `.venv` toolchain (`pyproject.toml` `[dev]`, `.venv/bin/python -m`), zero-exception `pyflakes` (`cli.py` `_ = readline`), CI `pyflakes` step in `tests.yml`, and two-interpreter docs |
| `P054` | Embedded static `tkinter` wizard screenshot (`docs/images/wizard-screen-device.png`) in `README.md` |
| `P040` | Implemented headless `fiedle400/wizard.py`, `tkinter.ttk` `fiedle400/wizard_gui.py`, engine progress/cancel hooks, `--gui`/`--tui` fallback, Windows owned-console `FreeConsole()`, `fiedle400.spec` hidden imports, CI `xvfb-run -a`, and tests |
| `P093` | Added local User #1 username persistence in `fiedle400/config.py`, `config --username`, HTML viewer export metadata, wizard `Set username` dialog, and `docs/PROTOCOL.md` §3.2 note |
| `P057` | Consolidated `generate_iso_filename` and `get_next_available_filename` in `fiedle400/export.py` (with `YYYYMMDD_HHMMSS` guard) and auto-postfixed colliding filenames in `export_records` |
| `P127` | Settled tkinter wizard UI spec (`docs/WIZARD_UI.md` + rendered `docs/images/wizard-screen-*.png`), updated clickable prototype `scripts/wizard_gui_mockup.py` + `tests/test_wizard_gui_mockup.py`, and synced `P040` |
| `P120` | Added pre-flight gate G13 in `docs/RELEASE_PLAN.md` §2 prompting user to run `/supernature` comprehensive check before tagging |
| `P125` | Slimmed root `AGENTS.md` from 97 lines to ~28 lines of always-on guardrails and routing pointers |
| `P124` | Anchored remaining CLI contracts in `docs/ARCHITECTURE.md` and removed stale cloud-workflow banner from `docs/RELEASE_PLAN.md` |
| `P121` | Merged `docs/AGENTS.md` into root `AGENTS.md`; remaining refactor split into `P123` (done), `P124`, and `P125` |
| `P123` | Created `.agents/supernature.md` on-demand practices and verification index |
| `P122` | Removed cloud/local split, patch-sync workflow (`scripts/sync_patch.py`, `tests/test_sync_patch.py`), `to_local/`, and `handoff/` |

### 2026-W45 (Mon 2026-11-02 to Sun 2026-11-08)

| Ticket | Title | Owner |
| :---: | :--- | :---: |
| `T-110` | Fix the code-review findings in the PO-250 protocol-B engine | Cloud |
| `T-117` | Long-recording pre-flight tests on the hardware simulator (PO-400 over HID, PO-250 over serial) | Cloud |
| `T-116` | Arduino emulator accepts an erase and reports no recordings until the model string is read again | Cloud |
| `T-115` | Fix the code-review findings in export, viewer, recording and config | Cloud |
| `T-114` | Fix the code-review findings in the HID and serial transports | Cloud |
| `T-113` | Fix the code-review findings in the frame detector and protocol decoders | Cloud |
| `T-112` | Fix the code-review findings in the PO-400 download engine | Cloud |
| `T-111` | Fix the code-review findings in the CLI | Cloud |
| `T-097` | Verify the real Windows installer upgrades a pre-existing install cleanly | Local |
| `T-077` | Check why the Linux release asset is `tar.gz.zip` | Either |
| `T-049` | CI/release-workflow debt (Ubuntu 26, Actions Node 20 warnings, macOS Gatekeeper) | Either |
| `T-095` | Beta rollout -- advertise `fiedle400` and find users | Local |
| `T-065` | Installer should only offer English, not German | Either |
| `T-050` | Check the Linux binary against an older Ubuntu LTS in CI (minimum: 22.04) | Either |
| `T-043` | Write down coding conventions, starting with identifier names | Either |
| `T-106` | Rename short identifiers that break the naming rule | Cloud |
| `T-046` | Repo clean-up -- deep pass (decisions needed) | Either |
| `T-105` | PO-250 download (protocol B) -- ships marked experimental | Cloud |

### 2026-W44 (Mon 2026-10-26 to Sun 2026-11-01)

| Ticket | Title | Owner |
| :---: | :--- | :---: |
| `T-084` | Checksum-failed frames dropped silently on long session downloads, no retry | Local |
| `T-088` | Evaluate a continuously-running background reader thread for the serial engine | Local |
| `T-089` | Finish cleaning up request/response sequencing (remaining single-shot reads, erase status, flush/watermark race) | Local |
| `T-090` | Unify the "flush stale reports" idiom into `_flush_before_command()` | Local |
| `T-092` | `clear_memory()` should not early-return when nothing matches the erase target | Local |
| `T-083` | Arduino + servo mechanical test fixture for the PO-400 sensor | Local |
| `T-068` | Legend entry for desaturation/pulse event markers in the HTML viewer (Won't Do -- superseded by T-076) | Either |
| `T-081` | Group backlog tickets by AI judgment | Either |
| `T-094` | Manual-mode download of a long recording loses almost all samples -- resume budget exhausted | Local |
| `T-079` | Final beta testing before Phase 2 (the minor version bump) | Local |
| `T-096` | Ship the next release (v0.5.x) -- re-run the Runbook Checklist | Local |
| `T-098` | Identify the PO-250 / PO-300 hardware and their PC software | Either |
| `T-100` | Map `SpO2.exe`'s device table and its serial path | Cloud |
| `T-099` | Read the other vendor oximetry files (Won't Do -- psytrap: download from the device is the task) | Cloud |
| `T-104` | Detect PO-250 / PO-300 / PO-400 for the wizard and `info` | Either |
| `T-101` | Download stored recordings from PO-250/PO-300 (no live/realtime mode) | Either |
| `T-103` | CMS50 family download compatibility matrix (SpO2 Review installer unavailable) | Either |

### 2026-W43 (Mon 2026-10-19 to Sun 2026-10-25)

| Ticket | Title | Owner |
| :---: | :--- | :---: |
| `T-001` | Adopt a ticket strategy to replace `handoff/` | Local |
| `T-002` | Standing code-review checklist | Local |
| `T-003` | Worked example -- one real download, start to finish | Local |
| `T-004` | Synchronize SpO2/Pulse sentinels in `.spo2` export | Local |
| `T-005` | HTML viewer for `.spo2` files, offered from the wizard | Cloud |
| `T-007` | Evaluate further features for the HTML `.spo2` viewer | Cloud |
| `T-008` | HTML viewer extras adopted from the T-007 evaluation | Cloud |
| `T-009` | Evaluate making the HTML viewer the default output | Cloud |
| `T-010` | Group `.ticket/done/` by ISO week; project timeline in `DONE.md` | Local |
| `T-014` | Script to apply and generate the local/cloud sync patches | Local |
| `T-015` | Context-hygiene hint and model check as an advisory rule | Local |
| `T-017` | Research the vendor's desaturation-event and "Basal SpO2" definitions | Cloud |
| `T-018` | Show desaturation events, event index and Basal SpO2 in the HTML viewer | Cloud |
| `T-019` | Validate the decoded desaturation algorithm in SpO2 Assistant | Local |
| `T-020` | Multi-session `.spo2` export silently discards the gap between sessions | Cloud |
| `T-011` | Check `.spo2` export compatibility against the real SpO2 Assistant | Local |
| `T-016` | Add save-as-PNG and a smooth trend overlay to the HTML viewer | Cloud *(Won't Do)* |
| `T-022` | HTML viewer draws a false desaturation event across a multi-session gap | Cloud |
| `T-025` | Configurable desaturation analysis parameters in the viewer | Local |
| `T-026` | HTML viewer design and format feedback | Local |
| `T-006` | Remove `fiedle400 plot` once the HTML viewer supersedes it | Cloud |
| `T-012` | Make the HTML viewer the default download output | Cloud |
| `T-013` | `fiedle400 view FILE` opens the HTML viewer for an existing recording | Cloud |
| `T-027` | Automated test coverage for the viewer's ported JS detection logic | Cloud |
| `T-029` | Decode and validate the pulse-rate desaturation detector | Cloud |
| `T-031` | Confirm the exact Basal SpO2 calculation rule | Cloud |
| `T-030` | Implement the pulse-rate desaturation detector | Cloud |
| `T-036` | Reusable procedure for confirming a decoded algorithm in SpO2 Assistant | Cloud |
| `T-033` | Evaluate migrating the interactive wizard from a terminal TUI to tkinter | Cloud |
| `T-039` | Clarify "User" vs "Session" in the device protocol | Cloud |
| `T-042` | Download Manual-mode recordings | Cloud |
| `T-038` | fiedle400 and the vendor SpO2 Assistant differ on auto-erase after download | Either |
| `T-037` | `fiedle400 clear` sends the vendor's erase commands | Either |
| `T-032` | Review the desaturation-event algorithm against the decoded spec | Local or Cloud |
| `T-044` | Viewer shows a different "artifact"/"time below" than it computes | Cloud |
| `T-034` | Repo clean-up -- basic pass (duplicate file, launcher wording, stale build artifacts) | Either |
| `T-052` | Re-check findings T1-T8 against this release's hardware testing | Local |
| `T-055` | Ship a synthetic demo recording in the Windows installer | Local |
| `T-062` | `TestViewerTmpDir` fails on real Windows -- tests mock the wrong thing | Local |
| `T-063` | `pyproject.toml` declares the wrong `hid`-family package | Local |
| `T-064` | Windows installer UX fixes found during manual install testing | Local |
| `T-051` | Local inspection -- G7 visual confirmation and Manual-mode protocol questions | Local |
| `T-066` | Decode `0xEC` byte 1, bits 0..3 (third data series; `clear -s` sends the whole delete sequence) | Cloud |
| `T-075` | Auto-mode session duration/record count reads ~half the real recording time (the count is seconds; T3 reversed) | Either |
| `T-047` | Ship the next release (v0.4.x) -- re-run the Runbook Checklist | Local |
| `T-086` | Clean up `fiedle400/desat.py` | Either |
| `T-087` | Device's on-unit "51 Seg" display vs. `fiedle400 sessions` listing only 31 | Local |

Tickets closed before W44 all fall in W43, giving it one folder. The week of each was taken from
the commit that closed it (the commit subjects in the git reflog), not guessed; check with
`git log --follow --format=%ad --date=format:%G-W%V -- <path>` if in doubt.

## Project timeline, reconstructed from the git history

One-time digest of the 121 reflog entries from the first commit (2026-09-03) to 2026-10-20, in UTC.
It lists what each week did, not every commit; `CHANGELOG.md` stays the live record. Weeks without a
commit (W38, W39, W41) are left out. Built from commit subjects only, so it says what a commit
announced, not everything it touched.

### 2026-W36 (09-03 to 09-06): protocol library and first CLI
- Protocol library split into Commands and Parsers, with RTC set-time.
- Protocol and engine packages modularised; `PROTOCOL.md` made byte-accurate (storage command layout
  tables, MSB framing, 7-to-8 bit reassembly, delta-nibble envelope).
- CLI streamlined: download warmup removed, duration decoding fixed; interactive wizard added.

### 2026-W37 (09-07 to 09-11): drivers and packaging
- Packaging strategy documented, live sub-frame framing clarified, capture artifacts tracked.
- Two HID backends (hidraw and hid) with cross-platform packaging and USB descriptor handling;
  invented fallback values purged.

### 2026-W40 (09-30): recordings you can open
- Native `.SpO2` binary export, the first plotting tool and a better interactive CLI.

### 2026-W42 (10-15 to 10-17): the big week, 0.1.1 to 0.4.4
- **10-15, from testing to a release candidate.** Live tests made opt-in and serialised;
  plotting made an optional extra that fails gracefully; cloud/local division of labour and the
  `handoff/` briefs introduced. Windows bring-up (console encoding, hidapi bundled, installer with
  Inno Setup, remembered save folder, `--workdir`) and releases 0.1.1 to 0.1.3. Project renamed to
  fiedle400. Simulated hardware (`hwsim`) and a replay of a real device trace found findings T6 and
  T7; T1 to T7 fixed in one patch; `selftest` added; Linux `install.sh` and udev script; 0.2.0 opened;
  matplotlib bundled and the first alpha released. A real multi-window download confirmed T6's fix and
  G7 passed. Manual recording mode found, with its own protocol (0xA0/0xA2/0xA3/0xA7), and its
  delta-nibble decoding solved. 0.3.0 opened; the clean-audit brief written.
- **10-16, audit and polish.** Clean audit applied (patch 0014), `RELEASE_PLAN.md` split with the
  investigation history moved to `CHANGELOG.md`, docs review (0015). Wizard output-format prompt
  (0.3.8), README rewrite, Windows G5/G6 verified, promoted from alpha to beta (0.3.9), published asset
  audited, repository made public, 0.4.0 opened, wizard offers to open the plot and shows the project
  page (0.4.2).
- **10-17.** Uninstall documented for every Linux install type; the uninstaller asks about settings (0.4.4).

### 2026-W43 (10-19 to 10-20): tickets and the HTML viewer
- Ticket process adopted (T-001) in place of `handoff/`; review checklist and worked download example
  (T-002, T-003); `SPO2_FORMAT.md` checked against OSCAR's source (T-004, T-005 opened).
- HTML viewer for `.spo2` files implemented (T-005, v0.4.12), then upgraded with gridlines, tooltip,
  zoom and statistics; width fix for wide displays; fix for a snap browser install.
- Viewer feature evaluation against SpO2 Assistant's own strings and manual (T-007); channel switches,
  print and an adjustable time-below level (T-008, v0.4.18); HTML-as-default question settled (T-009,
  T-012); `.spo2` export keeps SpO2 and pulse sentinels in step (T-004, v0.4.19).
- This ticket's own housekeeping (T-010), the patch sync script (T-014) and the advisory rule (T-015).
- Vendor desaturation-event and Basal SpO2 definitions decoded from `SpO2.exe` and the manual,
  written up in `SPO2_FORMAT.md` §7 (T-017); probe recording script and its validation against the real program (T-019), events and
  report values in the HTML viewer (T-018, v0.4.20), multi-session `.spo2` export keeps the
  pause between sessions (T-020) and the viewer pads it the same way, so no false event across it
  (T-022, v0.4.22).
