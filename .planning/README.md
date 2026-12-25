# 📋 Planning

- **Stateless `1:1` index:** Open `P<NNN>-<slug>.md` files match `## Open Plans` `1:1` (no `Status:` or `Progress:` fields inside plan files).
- **Archival:** Log summary in [archive.md](archive.md), record any new non-obvious "why" decision in [../docs/DECISIONS.md](../docs/DECISIONS.md), delete the finished plan file, and remove its row from `## Open Plans`.
- **Roadmap:** Active below (sync on close).

## Roadmap
- **Release:**
  - `P154` — Ship GitHub Release after `P023`, `P151`, and `P153` complete
  - `P159` — Re-enable macOS CI tests and release asset
- **Docs & agent hygiene:**
  - `P155` — Clean up `.agents/rules/` (remove obsolete rules, deduplicate review rubric)
- **Desktop packaging & polish:**
  - `P156` — Add proper application icons on Linux and Windows
- **Long end:**
  - `P074` — `fiedle400 clear -s N` (single Auto-mode session) does not erase anything on real hardware
  - `P078` — First command after idle occasionally fails to find/reach the device, succeeds on retry
  - `P080` — SpO2/HR histogram in the HTML viewer
  - `P102` — The PO-300 owner (psytrap) runs fiedle400 on their device
  - `P108` — PO-300 Bluetooth support
  - `P119` — Hardware emulator over Bluetooth and over USB HID
  - `P157` — Drop pre-v1 `po400` backward-compatibility shims (supersede `D-08`)
  - `P158` — Verify HTML viewer Save As dialog on Windows and older browsers

## Open Plans

| Plan | Summary |
| :--- | :--- |
| [P074](P074-auto-mode-single-session-erase-does-not-work.md) | `fiedle400 clear -s N` (single Auto-mode session) does not erase anything on real hardware |
| [P078](P078-transient-first-command-usb-hiccup.md) | First command after idle occasionally fails to find/reach the device, succeeds on retry |
| [P080](P080-viewer-spo2-hr-histogram.md) | SpO2/HR histogram in the HTML viewer |
| [P102](P102-po300-owner-test-run.md) | The PO-300 owner (psytrap) runs fiedle400 on their device |
| [P108](P108-po300-bluetooth-support.md) | PO-300 Bluetooth support |
| [P119](P119-hardware-emulator-bluetooth-hid.md) | Hardware emulator over Bluetooth and over USB HID |
| [P154](P154-ship-github-release.md) | Ship GitHub Release after `P023`, `P151`, and `P153` complete |
| [P155](P155-cleanup-agents-rules.md) | Clean up `.agents/rules/` (remove obsolete rules, deduplicate review rubric) |
| [P156](P156-app-icons-linux-and-windows.md) | Add proper application icons on Linux and Windows |
| [P157](P157-drop-pre-v1-po400-compatibility-shims.md) | Drop pre-v1 `po400` backward-compatibility shims (supersede `D-08`) |
| [P158](P158-viewer-save-dialog-windows-and-browsers.md) | Verify HTML viewer Save As dialog on Windows and older browsers |
| [P159](P159-reenable-macos-ci-and-release-asset.md) | Re-enable macOS CI tests and release asset |
| `P160` | *(next ID)* |

## Plan Template

```markdown
# P<NNN>: <Title>

## Scope
- **Goal:** <What changes and why>
- **Non-Goals:** <What stays untouched>
- **Files:**
  - `<path/to/file>`
  - ...

## Steps
1. <Concrete, ordered step>

## Verification
- `python3 -m unittest discover -s tests -t .`
- `.venv/bin/python -m ruff check fiedle400 tests scripts && .venv/bin/python -m mypy fiedle400`
- <Docs / contracts to sync per `AGENTS.md`, or "No docs affected">
```
