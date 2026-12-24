# 📋 Planning

- **Stateless `1:1` index:** Open `P<NNN>-<slug>.md` files match `## Open Plans` `1:1` (no `Status:` or `Progress:` fields inside plan files).
- **Archival:** Log summary in [archive.md](archive.md), delete the finished plan file, and remove its row from `## Open Plans`.
- **Roadmap:** Active below (sync on close).

## Roadmap
- **Next to execute:** `P132` — full codebase and docs review (multi-step audit)
- **Hardware capture & emulator:** `P118`, `P119`
- **Other PO-x00 models:** `P061`, `P102`, `P108`, `P109`
- **HTML viewer features & architecture:** `P023`, `P024`, `P045`, `P056`, `P058`, `P060`, `P067`, `P069`, `P076`
- **Manual-mode & erase protocol:** `P072`, `P073`, `P074`, `P082`, `P085`
- **SpO2 Assistant validation & decode coverage:** `P021`, `P035`, `P070`
- **Release / CI infra debt:** `P053`
- **Process & docs:** `P059`, `P107`, `P126`, `P132`
- **Long end:** `P071`, `P078`, `P080`, `P091`

## Open Plans

| Plan | Summary |
| :--- | :--- |
| [P021](P021-broader-spo2-assistant-decode-coverage.md) | Broader real SpO2 Assistant `.spo2` decode coverage |
| [P023](P023-viewer-blocked-areas-and-exportable-settings.md) | Viewer area-exclusion selection |
| [P024](P024-viewer-settings-export-and-adjustable-parameters.md) | Viewer export/save settings button |
| [P035](P035-validate-pulse-events-and-basal-spo2-in-spo2-assistant.md) | Validate the decoded pulse-rate events and Basal SpO2 rule in SpO2 Assistant |
| [P045](P045-pulse-max-time-and-sentinel-index-quirks.md) | Pulse row reads the wrong channel's max_time; a sentinel-index quirk is shared by both implementations |
| [P053](P053-document-windows-local-test-procedure.md) | Document the local Windows test-execution procedure |
| [P056](P056-html-viewer-comment-field.md) | Comment field in the HTML viewer |
| [P058](P058-html-viewer-username-display-and-edit.md) | Show and edit a username in the HTML viewer |
| [P059](P059-funding-license-for-additional-devices.md) | A "coffee/beer" license + funding note -- money for additional test devices |
| [P060](P060-reevaluate-spo2-viewer-architecture.md) | Re-evaluate `spo2_viewer.py`'s architecture |
| [P061](P061-po250-po300-download-recordings.md) | PO-250 / PO-300 support: download stored recordings from the device |
| [P067](P067-viewer-grey-out-no-signal-periods.md) | HTML viewer should grey out no-signal/probe-out periods on the chart |
| [P069](P069-js-interactive-behavior-test-coverage.md) | Automated test coverage for the viewer's interactive JS behavior |
| [P070](P070-fresh-spo2-assistant-desat-rerun.md) | Fresh real SpO2 Assistant run of the desaturation-event probe |
| [P071](P071-manual-mode-remaining-byte-mysteries.md) | Manual-mode subframe bytes 3..4, `D0` bytes 8..9, and `D0` kinds 1/4 |
| [P072](P072-investigate-manual-mode-erase.md) | Investigate `fiedle400 clear` against a Manual-mode recording |
| [P073](P073-validate-manual-erase-against-real-device.md) | Validate `fiedle400 clear`'s Manual-mode `A1`/`D1` erase against real hardware |
| [P074](P074-auto-mode-single-session-erase-does-not-work.md) | `fiedle400 clear -s N` (single Auto-mode session) does not erase anything on real hardware |
| [P076](P076-viewer-event-band-toggle.md) | Checkbox to toggle drawing desaturation/pulse-rate event bands in the HTML viewer |
| [P078](P078-transient-first-command-usb-hiccup.md) | First command after idle occasionally fails to find/reach the device, succeeds on retry |
| [P080](P080-viewer-spo2-hr-histogram.md) | SpO2/HR histogram in the HTML viewer |
| [P082](P082-wizard-erase-reports-success-but-sessions-persist.md) | Wizard reports erase succeeded, but the session is still there afterward |
| [P085](P085-clear-poll-timeout-retry.md) | `clear_memory` should poll with a timeout/retry, not a single immediate re-list |
| [P091](P091-synchronized-flush-watermark.md) | Make "flush before command" an actual synchronization point, not a racy snapshot |
| [P102](P102-po300-owner-test-run.md) | The PO-300 owner (psytrap) runs fiedle400 on their device |
| [P107](P107-archive-backup-confirmation.md) | Confirm archive/ has a backup outside the working folder |
| [P108](P108-po300-bluetooth-support.md) | PO-300 Bluetooth support |
| [P109](P109-po250-owner-confirmation.md) | An owner of a real PO-250 confirms a download |
| [P118](P118-capture-long-po400-download.md) | Record the traffic of a real PO-400 download of a recording longer than 4 h, and check the simulator against it |
| [P119](P119-hardware-emulator-bluetooth-hid.md) | Hardware emulator over Bluetooth and over USB HID |
| [P126](P126-evaluate-decisions-log.md) | Decide permanent "why" home (docs/DECISIONS.md vs. docs/ARCHITECTURE.md) |
| [P132](P132-full-codebase-and-docs-review.md) | Full codebase and docs review (multi-step audit) |
| `P133` | *(next ID)* |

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
- `.venv/bin/python -m pyflakes fiedle400 tests scripts`
- <Docs / contracts to sync per `AGENTS.md`, or "No docs affected">
```
