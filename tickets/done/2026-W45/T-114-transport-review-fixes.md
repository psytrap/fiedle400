# T-114: Fix the code-review findings in the HID and serial transports

- **Priority:** High
- **Owner:** Cloud
- **Related:** [T-110](../../open/T-110-po250-engine-review-fixes.md) (PO-250 review findings, not repeated here)
- **Scope & Relevant Files:**
  - `fiedle400/serial_port.py`
  - `fiedle400/hid_driver.py`
  - `fiedle400/serial_engine.py`
  - `fiedle400/engine/cms50f37.py`
  - `fiedle400/protocol/cms50f37.py`

---

## Description & Context

A per-module code review of the whole package at 424361f (psytrap asked for it on 2026-11-04 and
asked for one ticket per module group on 2026-11-04) found the issues below, most severe first.
Findings marked **(confirmed)** were reproduced by running the code; the rest come from reading
it and need a failing test first, then the fix. The suite passed (487 tests, 13 skipped), so
none of these is covered by a test today. No hardware was used. Some findings may turn out to be
wrong on closer look; close those with a one-line note instead of a fix.

1. **(confirmed)** `serial_port.py:52`: `unpad_report` sends the wrong length for a bare 9-byte
   `9D` command whose checksum is 0x00 or 0x80. `session_page(1, 1, 92, 1)` goes out as 7 bytes;
   this hits one page index in 127 on every long serial download.
2. **(confirmed)** `serial_port.py:216`: `probe_cms50f37` drains with an unbounded
   `while backend.read_report(64): pass`; a CP210x that streams all the time (GPS, Arduino) hangs
   autoscan forever. `probe_model` already caps its drain at 16 reads.
3. `serial_port.py:452`: in the autoscan loop `probe_any(other)` is outside try/except; an
   OSError (write timeout) aborts the scan and leaves the chosen port and the failing one open.
4. `engine/cms50f37.py:65`: `_read_frames` stops only after `timeout` seconds of silence, with no
   overall deadline, so a line that keeps streaming without the wanted reply blocks forever.
5. **(confirmed)** `protocol/cms50f37.py:106`: without a frame with data[0]==0,
   `model_from_frames` uses parts[0] as first and again in `extra`: '50F3.750F3.7'. A CMS50 whose
   first frame was lost is then not refused by name.
6. `serial_port.py:65`: `is_serial_path` misses `/dev/serial/by-id/...`, `/dev/tty.SLAB_USBtoUART`
   and `\\.\COM10`, which are then opened as HID.
7. `hid_driver.py:166`: `LinuxHidrawBackend.connect` only tries `devices[0]` and raises
   PermissionError, which `PulsoxHidDevice.connect` does not catch, so the serial fallback is
   never tried.
8. `hid_driver.py:309`: `HidBackend.connect` fills `_enum_info` from the first enumerated device
   even when `--device` names another, so VID/PID, the generic-device probe and `info` use the
   wrong device.
9. `engine/cms50f37.py:112`: `list_sessions` retries when A3 validly reports 0 recordings; only a
   missing A3 reply should retry.
10. `engine/cms50f37.py:129`: the A5 request waits only for the 0x12 time frame; a later 0x07
    date frame is missed and the start time falls back to now().
11. `serial_port.py:536`: `read_report_blocking` exists three times with identical bodies
    (`serial_port`, `hid_driver:198`, `hid_driver:389`), and `probe_cms50f37` repeats
    `_read_frames`; one shared helper each would keep fixes like #2 and #4 in one place.

---

## Criteria

- [x] Each finding above is either fixed with a test that failed before the fix, or closed with
      a one-line reason in Execution Notes
- [x] Tests pass (`python3 -m unittest discover -s tests -t .`)

---

## Execution Notes

Done in patch 0044 (v0.5.11), on 4ccc532. Tests are in
`tests/test_transport_review_t114.py`, one class per finding; each failed on 4ccc532 (#2 and #4
hung there, which is the bug).

1. Fixed. `9D` commands keep 9 bytes (8 for the `9D 7F` erase) and Manual `A2`/`A3 00|7F`
   requests keep 5, whatever their checksum, so a 0x00 checksum is no longer cut off. This
   matters for every long serial download (one page in 127) and Manual subframe 93 and others.
2. Fixed. `probe_cms50f37` drains at most 16 reports, through the same `_drain` as `probe_model`.
3. Fixed. An error while probing one autoscan candidate closes that port and skips it.
4. Fixed. `_ask` stops after `REPLY_DEADLINE` (5 s) in all; the download stream keeps no
   overall limit (it ends at the announced sample count or 2 s of silence).
5. Fixed. Without the first `0x02` frame only the continuation is used, not doubled. A CMS50
   whose first frame is lost still can't be refused by name; it is taken as a PO-250 as decided
   for T-105.
6. Fixed. `/dev/serial/...`, any `tty.*` (macOS) and `\\.\COMn` are serial paths.
7. Fixed. The hidraw backend opens the first matching node the user may open. When none is
   readable and no backend was chosen, a serial model is tried; if that finds nothing, the
   original permission message is shown.
8. Fixed. With `--device`, the enumerated entry is the one with that path, or none.
9. Fixed. `A3` saying 0 recordings is an answer; only a missing reply is asked again.
10. Fixed. `A5` waits for both the date (`0x07`) and the time (`0x12`) frame.
11. Fixed for the blocking read: `serial_port.read_report_blocking` is the one method all three
    backends use. `probe_cms50f37`'s read loop stays separate from the engine's `_read_frames`
    (different stop rules, and the engine takes no backend); both drains now share `_drain`.

Suite: 592 tests, 13 skipped, OK.
