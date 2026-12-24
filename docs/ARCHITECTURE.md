# fiedle400 — Architecture

High-level architecture, layer contracts, device/protocol dispatch, and doc router. For rules that bind contributors (human or AI) see [AGENTS.md](../AGENTS.md); for verification and DoD see [.agents/supernature.md](../.agents/supernature.md).

```mermaid
flowchart TD
    subgraph UI["Wizard UI"]
        GUI["wizard_gui.py (tkinter.ttk)"]
    end

    subgraph Shared["Controller & Shared Helpers"]
        WIZ["wizard.py (headless controller)"]
        HLP["device_helpers.py + browser.py + config.py"]
    end

    subgraph Core["Engine & Stateless Wire Protocol"]
        ENG["engine/ (SerialDeviceEngine | Cms50F37Engine, detector)"]
        PROTO["protocol/ (Auto, manual.py, cms50f37.py)"]
    end

    subgraph IO["Transports"]
        HID["hid_driver.py (hidraw | hid)"]
        SER["serial_port.py (115200 baud + 0.3s probe)"]
    end

    subgraph Data["Export, Readback & Offline Viewer"]
        EXP["export.py (.html | .spo2 | .csv | .json)"]
        REC["recording.py (read .spo2)"]
        DESAT["desaturation.py"]
        VIEW["viewer/ (spo2_viewer.py + .html/.js, inlined self-contained HTML)"]
    end

    GUI --> WIZ
    WIZ --> HLP
    WIZ --> ENG
    WIZ --> EXP
    WIZ --> REC
    ENG --> PROTO
    ENG --> HID
    ENG --> SER
    EXP --> VIEW
    REC --> VIEW
    EXP --> DESAT
    DESAT -.->|JS parity test| VIEW
```

## 1. Layer Contracts

| Layer | Files | Owns | Forbidden / Contract |
| :--- | :--- | :--- | :--- |
| **CLI** | `cli.py`, `console.py` | argparse (`info`, `sessions`, `download`, `clear`, `set-time`, `set-id`, `selftest`, `config`, `view`, `convert`), `command_*` handlers, no-subcommand GUI launch + headless CLI hint, `run_guarded` (one-line error + exit 1; Ctrl+C -> 130; `FIEDLE400_DEBUG=1` re-raises; missing `hid` on Windows/macOS prints install hint); `console.py` owns Windows owned-console detachment for GUI launch | **No protocol knowledge**; tool/package is `fiedle400`, generic oximeter text on multi-model paths; print `"not reported by the device"` (never fabricate unreported fields) |
| **Shared CLI/GUI Helpers** | `browser.py`, `device_helpers.py` | `browser.py`: OS default-browser resolution and temporary HTML viewer launching; `device_helpers.py`: `ERASE_USB_ID`, `ERASE_REFUSED`, `erase_supported`, `model_lines`, `probe_out_alert` | Shared by `cli.py` and `wizard.py` with zero `wizard.py -> cli.py` imports |
| **Wizard Controller** | `wizard.py` | UI-agnostic wizard controller: passive snapshot polling, worker-thread download/cancel, erase/time/device-id/convert actions | **Zero `tkinter` import**; zero `cli.py` import; no raw wire protocol knowledge |
| **Wizard GUI** | `wizard_gui.py` | `tkinter.ttk` GUI front-end matching [WIZARD_UI.md](WIZARD_UI.md) | Presentation only; delegates device and export actions to `wizard.py` |
| **Transports & Probing** | `hid_driver.py`, `serial_port.py` | `LinuxHidrawBackend`, `HidBackend`, `SerialBackend`, 0.3 s read-only connect probe (PO-x00 first, then protocol B) | Linux `hidraw` is **stdlib-only**; skip non-oximeter serial boards |
| **Protocol** | `protocol/` | Stateless command builders, checksums, decoders (Auto, `manual.py`, `cms50f37.py`) | No I/O or device state |
| **Engine** | `engine/` | Stateful conversations (`SerialDeviceEngine`, `Cms50F37Engine`), framing (`SerialPacketDetector`), buffer | `clear` allowed **only** on PO-400 (`28E9:028A`); never run in tests |
| **Compat shim** | `serial_engine.py` | Re-export of `engine` + `make_engine` | Deprecated; import `fiedle400.engine` in new code |
| **Recording / Export / Viewer** | `recording.py`, `export.py`, `desaturation.py`, `viewer/` (`spo2_viewer.py`, `spo2_viewer.html`, `spo2_viewer.js`) | Stdlib-only `.html`/`.spo2`/`.csv`/`.json` I/O, desaturation analysis | `viewer/spo2_viewer.html` + `viewer/spo2_viewer.js` are inlined at export time into one self-contained HTML file; `viewer/spo2_viewer.js` must match `desaturation.py` (`tests/test_desaturation_js_parity.py`); multi-session gaps sentinel-padded |
| **Config** | `config.py` | Settings path (`%APPDATA%\fiedle400` / `$XDG_CONFIG_HOME/fiedle400`) & working-directory precedence | Legacy `PO400_*` env vars and `po400` settings migration are intentional shims |

## 2. Device × Transport × Protocol Matrix

| Device / Mode | Transport & USB IDs | Protocol / Engine | `clear` | Status & Evidence |
| :--- | :--- | :--- | :---: | :--- |
| **PO-400 (Auto)** | HID `28E9:028A` (`hidraw` / `hid`) | Protocol C (`SerialDeviceEngine`) | Yes (all; `-s N` unsupported) | Real-hardware verified (`cli-exchange.trace.json`, `probe.trace.json`, `analysis/bum400_*.pcap`) |
| **PO-400 (Manual)** | HID `28E9:028A` | `protocol/manual.py` (fallback when Auto list empty) | Yes (`A1`/`D1`, confirmed `T-073`) | Partial capture (`manual-download.trace.json`; download & `A1`/`D1` erase confirmed on real PO-400, `PROTOCOL.md` §3.14) |
| **PO-300** | Serial CP210x (`10C4:EA60`; Rev E uses MSP430F247, no on-chip USB) | Protocol B / C / A pending `P102` (default `115200 8N1` C→B probe; `probe_cp210x_port()` checks `19200 8O1` A) | Disabled | Untested on real hardware (`P102`) |
| **Generic `SpO2.exe` IDs** | HID `0483:5751`, Serial `1CBE:0002`, `0483:5740` | Protocol C (`SerialDeviceEngine`) | Disabled | Kept for `SpO2.exe` scan parity (`PROTOCOL.md` §5); never seen on real hardware |
| **PO-250** | Serial CP210x (`10C4:EA60`) | Protocol B (`Cms50F37Engine`, `PROTOCOL_B.md`) | Disabled | Real-hardware verified read-only & clockless (`P130`; `info`/`sessions`/`download` on `10C4:EA60` / `"50D(A)+"`, `cms50f37-download.trace.json`) |
| **Contec CMS50\*** | Any | Refused by model name | No | Unsupported (`CMS50_COMPATIBILITY.md`) |

## 3. Platform & Repo Traps

- Linux `hid` (libusb) detaches kernel `usbhid`, making `/dev/hidraw*` briefly vanish on close; `hidraw` is default. Check which backend `import hid` uses via `python3 -c "import hid; print(hid.enumerate(0x28E9, 0x028A)[0]['path'])"` (`/dev/hidraw*` = hidraw, bus path like `1-7.4.4:1.0` = libusb; `wait_for_hidraw_reattach()` in `tests/test_device_live.py` handles reattach).
- Windows/macOS PyPI trap: code supports `hid.Device` (`hid`) and falls back to `hid.device()` (`hidapi`); CI and frozen binaries install `hidapi`.
- PO-400 `0xF2` clock reply is static fixed bytes; never decode into a fabricated date (stored sessions carry valid timestamps).
- `PROTOCOL.md` §3.14 and `analysis/po400_bytemap_reference.md` contain unverified Manual-mode notes (flag problems, do not silently rewrite); `analysis/*.md` use CRLF line endings and a NUL byte (`open(p, newline="")`).

## 4. Task -> Read Next

| Task | Primary Doc / Spec | Key Fixtures / Tests |
| :--- | :--- | :--- |
| PO-400 Auto/Manual wire protocol | [PROTOCOL.md](PROTOCOL.md) (§0 walkthrough, §2 registry, §3.14 Manual) | `tests/fixtures/cli-exchange.trace.json`, `probe.trace.json`, `manual-download.trace.json` |
| PO-250 protocol B / CMS50 matrix | [PROTOCOL_B.md](PROTOCOL_B.md), [CMS50_COMPATIBILITY.md](CMS50_COMPATIBILITY.md) | `tests/fixtures/cms50f37-download.trace.json`, `tests/test_protocol_b.py` |
| `.SpO2` format, desaturation, HTML viewer | [SPO2_FORMAT.md](SPO2_FORMAT.md), [SPO2_ASSISTANT_CHECKS.md](SPO2_ASSISTANT_CHECKS.md) | `tests/test_desaturation_js_parity.py`, `tests/test_spo2_viewer_js.py`, `tests/test_export_spo2.py` |
| Wizard GUI design & implementation | [WIZARD_UI.md](WIZARD_UI.md) | `fiedle400/wizard.py`, `fiedle400/wizard_gui.py`, `scripts/wizard_gui_mockup.py` |
| Testing, verification, DoD, reviews | [.agents/supernature.md](../.agents/supernature.md), [.agents/rules/code-review-standards.md](../.agents/rules/code-review-standards.md) | `tests/hwsim.py`, `tests/test_hwsim_realtrace.py` |
| Packaging, versioning, release gates | [PACKAGING.md](PACKAGING.md), [RELEASE_PLAN.md](RELEASE_PLAN.md) (§1–§2), [WINDOWS_TESTING.md](WINDOWS_TESTING.md) | `scripts/bump_version.py`, `.github/workflows/build-release.yml` |
| Non-obvious "why" design decisions | [DECISIONS.md](DECISIONS.md) | — |
| Active work & roadmap | [.planning/README.md](../.planning/README.md), [.planning/archive.md](../.planning/archive.md) | — |
