# T-114: Fix the code-review findings in the HID and serial transports

- **Priority:** High
- **Owner:** Cloud
- **Related:** [T-110](T-110-po250-engine-review-fixes.md) (PO-250 review findings, not repeated here)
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

- [ ] Each finding above is either fixed with a test that failed before the fix, or closed with
      a one-line reason in Execution Notes
- [ ] Tests pass (`python3 -m unittest discover -s tests -t .`)

---

## Execution Notes

<!-- Filled in on completion -->
