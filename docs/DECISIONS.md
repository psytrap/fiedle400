# 🧭 Architectural & Design Decisions

Append-only record of active, non-obvious "why" decisions. When a decision is superseded, mark the old entry `*(Superseded by D-NN)*` in place and append the new entry at the end — do not delete or rewrite history.

For layer contracts and routing see [ARCHITECTURE.md](ARCHITECTURE.md); for hard contributor guardrails see [AGENTS.md](../AGENTS.md).

## D-01: Standard-Library-Only `hidraw` Default on Linux

- **Decision:** Keep `LinuxHidrawBackend` (`os`, `fcntl`, `select`) as the default Linux USB HID transport, and keep `hidapi` in [pyproject.toml](../pyproject.toml) gated strictly to Windows and macOS.
- **Why:** Eliminates `pip install` and PEP 668 externally-managed-environment friction on Linux, and avoids `libusb` detaching the kernel `usbhid` driver (which makes `/dev/hidraw*` briefly disappear on close; historical finding `T8`).
- **Consequence:** Linux runtime has zero third-party dependencies. When testing or mixing `import hid` with `hidraw` on Linux, code must account for `usbhid` reattach delays (see `wait_for_hidraw_reattach()` in [test_device_live.py](../tests/test_device_live.py)).

## D-02: Self-Contained HTML + Inline JS Default Export

- **Decision:** Default download/export output is a self-contained `.html` viewer with inline JavaScript ([viewer/spo2_viewer.py](../fiedle400/viewer/spo2_viewer.py)); HTML/CSS and JS source assets live in [viewer/spo2_viewer.html](../fiedle400/viewer/spo2_viewer.html) and [viewer/spo2_viewer.js](../fiedle400/viewer/spo2_viewer.js) and are inlined at export time into one self-contained HTML file, with no `matplotlib` dependency and no external CDN assets.
- **Why:** Removing `matplotlib` eliminated ~35 MB of frozen-binary bloat, and dropping CDNs ensures exported reports render offline and stay self-contained. Keeping the HTML template and JS in standalone package assets improves editing, linting, and JS testing ergonomics while preserving single-file offline export.
- **Consequence:** Desaturation/pulse-event analysis logic lives in both Python ([desaturation.py](../fiedle400/desaturation.py)) and [viewer/spo2_viewer.js](../fiedle400/viewer/spo2_viewer.js). Every behavioral change must keep both in lockstep and pass [test_desaturation_js_parity.py](../tests/test_desaturation_js_parity.py); package builds ([pyproject.toml](../pyproject.toml) and [fiedle400.spec](../fiedle400.spec)) must bundle both assets.

## D-03: Destructive Erase (`clear` / GUI Delete) Gated Strictly to PO-400 (`28E9:028A`)

- **Decision:** Gate `clear` and the GUI Delete action strictly to USB ID `28E9:028A` (PO-400), refusing erase on all other models and transports.
- **Why:** Erase is unsupported on Protocol B (PO-250) and unverified on PO-300; stored recordings are real user health data with no recovery path.
- **Consequence:** Shared helper `erase_supported` / `ERASE_USB_ID` in [device_helpers.py](../fiedle400/device_helpers.py) enforces the gate across CLI and GUI. Tests and tooling must never send destructive opcodes (`9D 7F`, `A1`, `AA`, `AE`) to real hardware.

## D-04: Refuse Contec `CMS50*` Models by Model Name

- **Decision:** Explicitly refuse `CMS50D+`, `CMS50E`, `CMS50F`, `CMS50I`, and `CMS50H` at connect time by model name, even when they speak Protocol B.
- **Why:** These models have unverified/divergent behavior documented in [CMS50_COMPATIBILITY.md](CMS50_COMPATIBILITY.md), and OSCAR already covers the CMS50 family.
- **Consequence:** Model-name checks run during connection/probing before download or other operations. Support stays scoped to Pulsox PO-x00 hardware.

## D-05: Dual `hid` / `hidapi` Import Compatibility

- **Decision:** Keep `HidBackend` compatible with both the `hid` package (`hid.Device`) and the `hidapi` package (`hid.device()`).
- **Why:** Both PyPI distributions expose the top-level module name `hid` with incompatible class APIs; CI and frozen binaries install `hidapi`, while users may have `hid` installed locally.
- **Consequence:** `HidBackend` attempts `hid.Device` and falls back to `hid.device()`. Both code paths remain covered by [test_hwsim_hidbackend.py](../tests/test_hwsim_hidbackend.py).

## D-06: Never Decode Static `0xF2` RTC Bytes; Treat PO-250 as Clockless

- **Decision:** Do not decode PO-400's `0xF2` RTC reply into a date/time, and treat Protocol B PO-250 recordings as clockless (`session.timestamp is None`).
- **Why:** PO-400 returns fixed static bytes `F2 00 00 02 07 00 0C 07` instead of a real clock, and PO-250 has no RTC (verified in `P130`).
- **Consequence:** `info` prints `"not reported by the device"` for the PO-400 clock. PO-250 displays `00:00:00` session starts with elapsed `HH:MM:SS` sample timestamps, exports with `fiedle400_download_<YYYY-MM-DDTHHMMSS>.<ext>` default filenames, and preserves two-way zero-date `.SpO2` header round-tripping in [export.py](../fiedle400/export.py) and [recording.py](../fiedle400/recording.py).

## D-07: Desktop `tkinter` GUI Default (TUI Retired) & PO-400 Device ID (`config.json` Fallback)

- **Decision:** Invoking `fiedle400` with no arguments launches the `tkinter` desktop wizard ([wizard_gui.py](../fiedle400/wizard_gui.py)); when headless (no display), it prints a `--help` hint and exits `1` (TUI retired in `P128`). Read the PO-400 Device ID from hardware (`8E 03 11` → `0xFE 03`) and write it via `0x8F 0x03` (`set-id` / GUI **Set ID**), using `device_id` in `config.json` (with read-fallback for legacy `"username"`) only for offline `view`/`convert` or devices without Device ID read/write (`P146`).
- **Why:** `tkinter` ships in the Python stdlib and matches the desktop user workflow without maintaining a separate TUI. `SpO2.exe` disassembly confirmed `0x8F 0x03` writes the 7-character PO-400 Device ID (`PROTOCOL.md` §3.8), superseding the earlier local-only `P093` assumption while keeping offline fallback for clockless/Protocol-B devices.
- **Consequence:** [wizard.py](../fiedle400/wizard.py) must stay free of `tkinter` and `cli.py` imports so controller logic remains headless and testable. PO-400 Device ID writes enforce `SpO2.exe`'s 1–7 ASCII character rule (`A–Z`, `a–z`, `0–9`, space, `_`, `-`, `+`) and are disabled on Protocol B (`cms50f37`).

## D-08: Backward-Compatibility Shims

- **Decision:** Retain legacy `PO400_*` environment variables, first-read `po400/config.json` settings migration in [config.py](../fiedle400/config.py), and the [serial_engine.py](../fiedle400/serial_engine.py) re-export module.
- **Why:** Preserves upgrades and existing scripts from before the `po400` -> `fiedle400` rename and the `engine/` package split without breaking users.
- **Consequence:** New internal code must import `fiedle400.engine` directly (not `fiedle400.serial_engine`) and prefer `FIEDLE400_*` environment variables.

## D-09: Canonical Protocol A / B / C Nomenclature

- **Decision:** Use one consistent three-protocol naming scheme across all docs and code comments: **Protocol A** = Legacy CMS50 (19200 8O1, older CMS50D+/E, unsupported); **Protocol B** = Contec V7.0 / CMS50F v3.7 (115200 8N1, `0x7D 0x81`, PO-250 read-only, [PROTOCOL_B.md](PROTOCOL_B.md)); **Protocol C** = PO-400 / SpO2 Assistant (USB HID `28E9:028A` or 115200 serial, `0x9D`/`0xED`, [PROTOCOL.md](PROTOCOL.md)).
- **Why:** Matches [CMS50_COMPATIBILITY.md](CMS50_COMPATIBILITY.md) §1, [PROTOCOL_B.md](PROTOCOL_B.md), and Contec/OSCAR history, eliminating the collision where `README.md` and `ARCHITECTURE.md` previously called PO-400's protocol "Protocol A".
- **Consequence:** Never refer to the PO-400 protocol as "Protocol A".

## D-10: Unified `#spo2-state` Viewer State, Original / `_edited` / `_report` Save Model & `<device_id>_<timestamp>.<ext>` Filenames

- **Decision:** Persist HTML viewer edits (`device_id`, `comment`, `excluded_ranges`, analysis `parameters` / `pulse_parameters`, and legend `show` toggles) in one inline `<script id="spo2-state" type="application/json">` block (`version: 1`; hydrating legacy `user_name` / `username`, comment-less, and exclusion-less files cleanly) across three explicit file states — **Original** (immutable `fiedle400` output, `state: "original"`, `frozen: false`), **Edited** (`<prefix>_<timestamp>_edited.html`, `state: "edited"`, `frozen: false`, re-editable), and **Frozen** (`<prefix>_<timestamp>_report.html`, `state: "report"`, `frozen: true`, read-only report showing the `Report (read-only)` badge and static parameter summary while keeping zoom, chip-zoom, and hover tooltips active). Client-side saves serialize a clean DOM clone (leaving raw `#spo2-data` untouched) via `window.showSaveFilePicker` (honoring `AbortError` cancel and reusing the last file handle via `startIn`) with automatic `<a download>` `Blob` fallback. Across all export formats (`.html`, `.spo2`, `.csv`, `.json`), default filenames use the sanitized `<device_id>` prefix (`<device_id>_<timestamp>.<ext>`), falling back to `fiedle400` when empty. In the HTML viewer `#deviceIdInput`, free UTF-8 text is allowed with no 7-character ASCII limit.
- **Why:** Keeps exported files 100% self-contained and offline (no server, no `localStorage`, no CDN), prevents accidental mutation of original recordings, provides one extensible state block for viewer features (including `P023` area exclusions), and makes multi-device/multi-user exports immediately identifiable on disk across all formats.
- **Consequence:** Future persistent viewer features must store their fields in `#spo2-state` (never mutating `#spo2-data`) and serialize cleanly through `serializeDocument()`. Export filename helpers in [export.py](../fiedle400/export.py) and `spo2_viewer.js` share the same prefix-sanitization rule (`sanitize_filename_prefix` / `sanitizeFilenamePrefix`).
