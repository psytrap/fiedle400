# Changelog

Notable user-facing changes for `fiedle400` (beta `0.x`). Protocol details live in [docs/PROTOCOL.md](docs/PROTOCOL.md) and release gates in [docs/RELEASE_PLAN.md](docs/RELEASE_PLAN.md).

## 0.6.13 (2026-12-25)

### Changed
- Restored macOS arm64 CI tests, quarantine check, and release binary on `macos-15` (`P159`).

## 0.6.11 (2026-12-25)

### Added
- Configurable default desaturation and pulse-rate event-detection parameters via `fiedle400 config` and the desktop wizard **Event defaults** modal with a 4-row footer (`P151`).
- Interactive HTML viewer **Exclude** area selection with live metrics/event recalculation and `#spo2-state.excluded_ranges` persistence across saved HTML files (`P023`).
- 10-hour synthetic `.SpO2` validation generator (`scripts/make_spo2_assistant_check.py`) and optional `G15` release gate confirming 19/19 exact match against Windows `SpO2 Assistant` (`P152`/`P153`).

### Changed
- Enlarged the built-in Linux Tk file chooser (`TkFDialog`) to `860x560` (clamped to screen margins) on first map.
- Printed a `Loading fiedle400...` notice in owned Windows console windows before hiding them on GUI launch.
- Updated `README.md` and `docs/WIZARD_UI.md` (including rendered **Event defaults** dialog screenshot) to reflect current features and configuration options.

### Fixed
- Hid owned Windows console windows (`ShowWindow(SW_HIDE)`) and redirected detached `stdio` streams in GUI mode, fixing `WinError 6` (invalid handle) during session downloads.
- Invoked `showSaveFilePicker()` synchronously before DOM serialization in the HTML viewer so browsers preserve the user-gesture activation window when saving edited HTML or reports.
- Derived `_edited` and `_report` filenames directly from the opened HTML file stem (preserving exact timestamps, `_<N>` collision counters, and custom filenames while updating the prefix when **ID** is edited).
- Installed minimal X11 libraries in the Ubuntu 22.04 CI headless `tkinter` smoke test.

## 0.6.4 (2026-12-25)

### Added
- Clickable GitHub link in the desktop wizard **About** dialog (`docs/WIZARD_UI.md` §2.9).

### Changed
- Viewer **Save as edited HTML** and **Save as Report** filenames include the full `<start>_<end>` timestamp span; `install.sh` reports a clearer overwrite error.
- Consolidated `fiedle400.protocol` constants into grouped namespaces (`P150`) and cleaned up raw protocol magic numbers in `tests/` (`P148`).

### Fixed
- Manual-mode subframe MSB reassembly (`bytes 3..4`) and `D0` kind/header documentation (`P071`).
- Synchronized background HID reader flush barrier (`P091`).
- Hardened `clear_memory()` erase-ACK and liveness check (`P147`/`P082`).
- Hotplug boot-settle retry in desktop wizard `scan()` (`P149`).

## 0.6.3 (2026-12-25)

### Added
- PO-400 Device ID read/write via `0x8F 0x03` (`set-id`, `config --device-id`, GUI **ID** / **Set ID**) replacing the local-only username (`P146`).
- Interactive HTML viewer state with editable **ID** heading/title, persistent **Comment** field (`P056`), **Save as edited HTML**, **Save as Report**, and **Print** (`P145`).
- HTML viewer grey no-signal / probe-out bands (`P067`) and independent desaturation/pulse event-band legend toggles (`P076`).
- Beerware `LICENSE` file (`P059`).

### Changed
- Default export filenames use the Device ID prefix (`<id>_<start_iso>_<end_iso>.<ext>`) instead of `fiedle400_` (`P145`/`P146`).
- Recognized PO-250 `"50D(A)+"` model string in Protocol B output and narrowed PO-300 support scope to CP210x USB-serial (`P143`).
- Split HTML viewer into modular `fiedle400/viewer/` assets with Node.js behavioral tests (`P060`, `P069`).

### Fixed
- Pulse-rate event `max_time` duration calculation in the HTML viewer (`P045`).
- Gated `has_active_series` on `same_block` in `SerialPacketDetector` to prevent stale series state across block switches (`P140`).
- Validated `0xFE 0x03` Device ID frames before consuming stream bytes and raised on `set_device_id` read-back mismatch.

### Removed
- `config --username` CLI flag (replaced by `set-id` and `config --device-id`).

## v0.6.2 (2026-12-24)

### Added
- Desktop `tkinter` GUI wizard (`fiedle400` with no arguments) with live connection polling, session selection, Save As dialog, optional browser open, `.spo2` to `.html` conversion, clock sync, and PO-400 erase.
- Split `view` and `convert` subcommands for existing `.spo2`/`.csv`/`.json` recordings.
- PO-250 / PO-300 USB-serial and Protocol B support (PO-250 verified read-only and clockless on real hardware: `00:00:00` display, elapsed `HH:MM:SS` timestamps, zero-date `.SpO2` round-trip, `fiedle400_download_<timestamp>.<ext>` filenames).
- Collision-safe default filenames (`_1`/`_2` postfixing).

### Changed
- `set-time` defaults to current system time when no timestamp is given.
- Linux desktop launcher runs the GUI directly (`Terminal=false`).
- Launching `fiedle400` without `tkinter` or a display prints a CLI hint and exits `1`.
- `Ctrl+C` during `download` aborts cleanly without writing a partial file (exit `130`).

### Fixed
- Verified PO-400 recordings longer than `4h 33m` (`16,383 s`) end-to-end on real hardware (`20,175` samples, third `9D 04` offset byte confirmed, removed obsolete warning).
- USB-serial checksum-zero request framing and port-probe timeouts on unrelated serial devices.
- HTML viewer min/max overflow on recordings longer than ~35 hours.
- Global `-d`/`-b`/`-v` flag ordering before or after subcommands.
- Windows Tk teardown race in GUI tests.
- Fail-closed HID descriptor fallback (`D-03` erase safety), multi-VID `--device` selection, `0xED 0x04` checksum-before-mutation, split `0xFF 0xFF` terminator decode, wizard handle close/cancel/refresh/modal-scan bugs, and Linux `install.sh` `FIEDLE400_BIN` override.

### Removed
- Interactive terminal (TUI) wizard (`--tui`/`--gui`), `read-time`, `detect`, and `download -a`/`--all`/`--debug`.

## v0.5.0 (2026-10-28)
- Fixed Manual-mode downloads losing samples on long recordings and checksum failures during extended transfers.
- Added opt-in background HID reader thread and improved `clear` verification against device memory.
- Verified full hardware gates on Linux and Windows (including a 9 h recording and erase).

## v0.4.41 (2026-10-21)
- Fixed Auto-mode sample rate and duration (one sample per second instead of 2 Hz averaging) and added Manual-mode erase (`A1`).
- Confirmed probe-out sentinel decoding on real hardware against SpO2 Assistant.

## v0.4.38 (2026-10-21)
- Replaced `matplotlib` PNG plotting with the zero-dependency self-contained HTML viewer (`download` default and `view`), including desaturation and pulse-rate event analysis matching SpO2 Assistant.
- Added Manual-mode download support, configurable working directory (`config --workdir`), and Windows default-browser resolution.

## v0.3.9 (2026-10-16)
- Promoted from alpha to beta after real finger-on-probe verification on Linux and Windows.
- Added `fiedle400 selftest`, Linux desktop launcher (`install.sh`), and interactive overwrite confirmation in `fiedle400_setup-udev.sh`.
- Stopped decoding PO-400's static `0xF2` RTC reply into a fake date (`info` reports `"not reported by the device"`).

## v0.2.17 (2026-10-15)
- Fixed PO-400 sliding-window download offsets, `0xED` MSB mask vs. status flag decoding, and `info` handling of bare `F0 70` ACKs.
- Documented PO-400 Manual-mode protocol and Auto/Manual mode-switch erase behavior.

## v0.2.1 (2026-10-15)
- Initial alpha release renamed from `po400` to `fiedle400` with standalone Linux, Windows, and macOS binaries.
