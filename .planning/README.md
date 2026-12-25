# 📋 Planning

- **Stateless `1:1` index:** Open `P<NNN>-<slug>.md` files match `## Open Plans` `1:1` (no `Status:` or `Progress:` fields inside plan files).
- **Archival:** Log summary in [archive.md](archive.md), record any new non-obvious "why" decision in [../docs/DECISIONS.md](../docs/DECISIONS.md), delete the finished plan file, and remove its row from `## Open Plans`.
- **Roadmap:** Active below (sync on close).

## Roadmap
- **HTML viewer features:**
  - `P023` — Viewer area-exclusion selection
  - `P151` — Configure default event-detection parameters
- **SpO2 Assistant check:**
  - `P153` — 10 h `spo2_assistant_check.spo2` generator & optional pre-flight gate
- **Manual-mode & erase protocol:**
  - `P072` — Investigate `fiedle400 clear` against a Manual-mode recording
  - `P073` — Validate `fiedle400 clear`'s Manual-mode `A1`/`D1` erase against real hardware
  - `P074` — `fiedle400 clear -s N` (single Auto-mode session) does not erase anything on real hardware
  - `P085` — `clear_memory` should poll with a timeout/retry, not a single immediate re-list
- **Long end:**
  - `P078` — First command after idle occasionally fails to find/reach the device, succeeds on retry
  - `P080` — SpO2/HR histogram in the HTML viewer
  - `P102` — The PO-300 owner (psytrap) runs fiedle400 on their device
  - `P108` — PO-300 Bluetooth support
  - `P119` — Hardware emulator over Bluetooth and over USB HID

## Open Plans

| Plan | Summary |
| :--- | :--- |
| [P023](P023-viewer-blocked-areas-and-exportable-settings.md) | Viewer area-exclusion selection |
| [P072](P072-investigate-manual-mode-erase.md) | Investigate `fiedle400 clear` against a Manual-mode recording |
| [P073](P073-validate-manual-erase-against-real-device.md) | Validate `fiedle400 clear`'s Manual-mode `A1`/`D1` erase against real hardware |
| [P074](P074-auto-mode-single-session-erase-does-not-work.md) | `fiedle400 clear -s N` (single Auto-mode session) does not erase anything on real hardware |
| [P078](P078-transient-first-command-usb-hiccup.md) | First command after idle occasionally fails to find/reach the device, succeeds on retry |
| [P080](P080-viewer-spo2-hr-histogram.md) | SpO2/HR histogram in the HTML viewer |
| [P085](P085-clear-poll-timeout-retry.md) | `clear_memory` should poll with a timeout/retry, not a single immediate re-list |
| [P102](P102-po300-owner-test-run.md) | The PO-300 owner (psytrap) runs fiedle400 on their device |
| [P108](P108-po300-bluetooth-support.md) | PO-300 Bluetooth support |
| [P119](P119-hardware-emulator-bluetooth-hid.md) | Hardware emulator over Bluetooth and over USB HID |
| [P151](P151-configure-default-event-parameters.md) | Configure default event-detection parameters |
| [P153](P153-e2e-spo2-assistant-validation-probe.md) | 10 h `spo2_assistant_check.spo2` generator & optional pre-flight gate |
| `P154` | *(next ID)* |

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
