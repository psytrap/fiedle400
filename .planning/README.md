# 📋 Planning

- **Stateless `1:1` index:** Open `P<NNN>-<slug>.md` files match `## Open Plans` `1:1` (no `Status:` or `Progress:` fields inside plan files).
- **Archival:** Log summary in [archive.md](archive.md), record any new non-obvious "why" decision in [../docs/DECISIONS.md](../docs/DECISIONS.md), delete the finished plan file, and remove its row from `## Open Plans`.
- **Roadmap:** Active below (sync on close).

## Roadmap
- **HTML viewer features:**
  - `P023` — Viewer area-exclusion selection
- **Manual-mode & erase protocol:**
  - `P072` — Investigate `fiedle400 clear` against a Manual-mode recording
  - `P073` — Validate `fiedle400 clear`'s Manual-mode `A1`/`D1` erase against real hardware
  - `P074` — `fiedle400 clear -s N` (single Auto-mode session) does not erase anything on real hardware
  - `P082` — Wizard reports erase succeeded, but the session is still there afterward
  - `P085` — `clear_memory` should poll with a timeout/retry, not a single immediate re-list
- **SpO2 Assistant validation & decode coverage:**
  - `P021` — Broader real SpO2 Assistant `.spo2` decode coverage
  - `P035` — Validate the decoded pulse-rate events and Basal SpO2 rule in SpO2 Assistant
  - `P070` — Fresh real SpO2 Assistant run of the desaturation-event probe
- **Other PO-x00 models:**
  - `P102` — The PO-300 owner (psytrap) runs fiedle400 on their device
- **Long end:**
  - `P071` — Manual-mode subframe bytes 3..4, `D0` bytes 8..9, and `D0` kinds 1/4
  - `P078` — First command after idle occasionally fails to find/reach the device, succeeds on retry
  - `P080` — SpO2/HR histogram in the HTML viewer
  - `P108` — PO-300 Bluetooth support
  - `P119` — Hardware emulator over Bluetooth and over USB HID

## Open Plans

| Plan | Summary |
| :--- | :--- |
| [P021](P021-broader-spo2-assistant-decode-coverage.md) | Broader real SpO2 Assistant `.spo2` decode coverage |
| [P023](P023-viewer-blocked-areas-and-exportable-settings.md) | Viewer area-exclusion selection |
| [P035](P035-validate-pulse-events-and-basal-spo2-in-spo2-assistant.md) | Validate the decoded pulse-rate events and Basal SpO2 rule in SpO2 Assistant |
| [P070](P070-fresh-spo2-assistant-desat-rerun.md) | Fresh real SpO2 Assistant run of the desaturation-event probe |
| [P071](P071-manual-mode-remaining-byte-mysteries.md) | Manual-mode subframe bytes 3..4, `D0` bytes 8..9, and `D0` kinds 1/4 |
| [P072](P072-investigate-manual-mode-erase.md) | Investigate `fiedle400 clear` against a Manual-mode recording |
| [P073](P073-validate-manual-erase-against-real-device.md) | Validate `fiedle400 clear`'s Manual-mode `A1`/`D1` erase against real hardware |
| [P074](P074-auto-mode-single-session-erase-does-not-work.md) | `fiedle400 clear -s N` (single Auto-mode session) does not erase anything on real hardware |
| [P078](P078-transient-first-command-usb-hiccup.md) | First command after idle occasionally fails to find/reach the device, succeeds on retry |
| [P080](P080-viewer-spo2-hr-histogram.md) | SpO2/HR histogram in the HTML viewer |
| [P082](P082-wizard-erase-reports-success-but-sessions-persist.md) | Wizard reports erase succeeded, but the session is still there afterward |
| [P085](P085-clear-poll-timeout-retry.md) | `clear_memory` should poll with a timeout/retry, not a single immediate re-list |
| [P102](P102-po300-owner-test-run.md) | The PO-300 owner (psytrap) runs fiedle400 on their device |
| [P108](P108-po300-bluetooth-support.md) | PO-300 Bluetooth support |
| [P119](P119-hardware-emulator-bluetooth-hid.md) | Hardware emulator over Bluetooth and over USB HID |
| `P147` | *(next ID)* |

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
