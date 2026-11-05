# T-112: Fix the code-review findings in the PO-400 download engine

- **Priority:** High
- **Owner:** Cloud
- **Related:** [T-110](../../open/T-110-po250-engine-review-fixes.md) (PO-250 review findings, not repeated here), [T-041](../../open/T-041-key-sessions-by-user-and-entry.md) (#9)
- **Scope & Relevant Files:**
  - `fiedle400/engine/device.py`
  - `fiedle400/engine/buffer.py`
  - `fiedle400/protocol/commands.py`

---

## Description & Context

A per-module code review of the whole package at 424361f (psytrap asked for it on 2026-11-04 and
asked for one ticket per module group on 2026-11-04) found the issues below, most severe first.
Findings marked **(confirmed)** were reproduced by running the code; the rest come from reading
it and need a failing test first, then the fix. The suite passed (487 tests, 13 skipped), so
none of these is covered by a test today. No hardware was used. Some findings may turn out to be
wrong on closer look; close those with a one-line note instead of a fix.

1. `protocol/commands.py:79` with `engine/device.py`: the `9D 04` page request encodes the
   sample offset in 14 bits (byte 7 fixed at 0) while `download_session` sets
   `page_index = len(session_records)`. Past 16383 samples (about 4.5 h) the offset wraps and
   the device resends data from the start, which is appended as new records.
2. `device.py:710`: Manual-mode frames are split per report (`manual.frames([report])`) with no
   carry-over, so a 20-byte D2/D3 subframe that straddles two reads is lost. Over serial (64-byte
   reads) most boundaries fall inside a subframe, which ends in stalls and empty seconds.
3. `device.py:406`: each page loop stops 2.0 s after `page_start`, which never moves on new
   packets; a long reply is cut off and its tail is decoded inside the next (pulse) loop.
4. `device.py:271`: in `wait_for_eb_stream`, a non-EB report is written to `self.buffer`, then
   the buffer is cleared at line 282, so that reply is always lost.
5. `device.py:275`: the drain exits after 2 empty polls (about 5 ms), not the 200 ms its debug
   message claims to have verified.
6. `device.py:129`: `_flush_before_command` never clears `self.buffer`, so a partial frame from
   an earlier read is prefixed to the next command's first report.
7. `device.py:86`: when `read_report` raises (unplug), `_reader_loop` exits silently and the
   engine treats it as a silent device (fake 60-record session fallback) instead of a
   disconnect error.
8. `device.py:1002`: single-entry erase is verified by start timestamp, so a None timestamp or a
   twin with the same start makes a successful erase look failed; the user/session result on
   line 999 is dead code.
9. `device.py:683`: `session_map` is keyed by session_id only, so equal entry numbers of
   different users overwrite each other (same as T-041).
10. `device.py:617`: step 5 of `read_device_info` runs `parse_serial` on any report it dequeues,
    so a late AD/81 reply can overwrite the serial number.
11. `device.py:762`: `_manual_series` counts stale duplicate frames towards "done", which ends
    rounds early, counts stalls and can stop the series short.
12. `buffer.py:31`: a write larger than `max_capacity` leaves the buffer above capacity, and
    normal overflow cuts a frame in half without any signal.
13. `device.py:660`: several commands use `self.device.write_report` instead of
    `self._write_report`, so OUT lines are missing from the HID dump trace.

---

## Criteria

- [x] Each finding above is either fixed with a test that failed before the fix, or closed with
      a one-line reason in Execution Notes
- [x] Tests pass (`python3 -m unittest discover -s tests -t .`)

---

## Execution Notes

Done in patch 0043 (v0.5.10, together with T-111), on aed72b4. Tests are in
`tests/test_engine_review_t112.py`, one class per finding; each failed on aed72b4.

1. Fixed, needs a live check. `build_session_page_command` now sends offset bits 14..20 in
   byte 7 (it was always 0). No capture has an offset above `0x3FFF`, so the byte is a guess
   that follows the 7-bit layout of bytes 5 and 6. A download that reads past 16383 s adds a
   warning asking the user to check that the end of the recording is not a copy of its start.
2. Fixed. `manual.split_frames` returns the cut tail and the engine keeps it for the next read.
3. Fixed. The 2.0 s cap is now `PAGE_REPLY_MAX_SECONDS = 120`; the reply still ends 0.25 s after
   the last packet, so normal pages are not slower.
4. Fixed. The non-EB report stays in the buffer.
5. Fixed. The drain waits until 200 ms pass with no stream report.
6. Fixed. `_flush_before_command` also clears the frame buffer and the Manual carry.
7. Fixed. The reader thread's error is raised as `DeviceDisconnectedError` (a `ConnectionError`)
   once the queue is empty; the CLI prints it as one line and exits 1.
8. Fixed. Single erase counts the sessions matching (user, start, record count) before and
   after; erase-all needs an empty Auto list. The dead line is gone.
9. Closed as a duplicate of T-041, which stays open with its question.
10. Fixed. Step 5 flushes before `8E`, parses only `F1`/`FE` replies, and the first one wins.
11. Fixed. A round ends when enough distinct subframe sequences are in, so stale repeats do not
    count.
12. Fixed. `write` trims the front to capacity and counts `dropped_bytes`; a download with
    dropped bytes gets a warning.
13. Fixed. All commands go through `_write_report`, so the HID dump shows them.

Long-recording test (psytrap asked for it on 2026-11-05: "two 12 hour consecutive recordings,
additionally 20 small sessions, all Auto mode; Manual just one 12 hour recording with the finger
out for an hour towards the end"). `tests/hwsim.py` has a `SyntheticOximeter` with the 22 Auto
recordings and a `SyntheticManualOximeter` with the Manual one (a device in Manual mode lists no
Auto recordings, so it is a second device). `LongRecordingDownload` and
`LongManualRecordingDownload` check every second. The Auto test found T-113 #2 (steady readings
decoded as one sample), fixed here in `detector.py`, and #1 above; the Manual one passed as is
(1,600 subframes, sequence numbers past 127). The finger comes back at a subframe boundary: a
subframe cannot become valid again after an invalid sample, and what a real device does there
is unknown. The serial emulator serves the same data in models `po300long` and
`po300longmanual` (sketches `serial-emulator-po300-long` and `-long-manual`), tested on the PC
build and compiled for the Uno with avr-gcc, not flashed. Gate G12 in `docs/RELEASE_PLAN.md`
adds the mock, the Uno and a real PO-400 recording longer than 4 h 33 min to the release check.

Suite: 556 tests, 13 skipped, OK (573 with T-113 in the same patch).
