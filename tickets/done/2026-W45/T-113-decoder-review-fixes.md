# T-113: Fix the code-review findings in the frame detector and protocol decoders

- **Priority:** High
- **Owner:** Cloud
- **Related:** [T-110](../../open/T-110-po250-engine-review-fixes.md) (PO-250 review findings, not repeated here)
- **Scope & Relevant Files:**
  - `fiedle400/engine/detector.py`
  - `fiedle400/protocol/parsers.py`
  - `fiedle400/protocol/commands.py`
  - `fiedle400/protocol/manual.py`
  - `fiedle400/protocol/decompression.py`

---

## Description & Context

A per-module code review of the whole package at 424361f (psytrap asked for it on 2026-11-04 and
asked for one ticket per module group on 2026-11-04) found the issues below, most severe first.
Findings marked **(confirmed)** were reproduced by running the code; the rest come from reading
it and need a failing test first, then the fix. The suite passed (487 tests, 13 skipped), so
none of these is covered by a test today. No hardware was used. Some findings may turn out to be
wrong on closer look; close those with a one-line note instead of a fix.

1. **(confirmed)** `engine/detector.py:291`: after a 16-byte 81/FE/F1/F0 (or 8E/9E) chunk that
   yields no info there is no `continue`. `detect_and_decode(bytes([0x81]+[0]*15))` raises
   IndexError, and a 9E chunk followed by a valid ED 04 frame returns [] instead of 42 samples.
2. **(confirmed)** `detector.py:134`: `has_series_payload` guesses from the content, so a series
   frame of steady readings (all-zero deltas) takes the old single-sample path: 1 sample with
   spo2=None instead of 42, no checksum check, and later timestamps shift.
3. `detector.py:94`: the subframe sequence uses byte 3 only; PROTOCOL.md §3.5 defines it as
   `(Byte[4] << 7) | Byte[3]`, so every wrap past 127 counts as a false sequence gap.
4. `detector.py:40`: `last_sequence` is local to each call, and device.py calls once per report,
   so gaps between reports are never counted.
5. `detector.py:205`: timestamps are `base_timestamp + len(events)`, which counts ACK and index
   events, restarts at 0 on every call, and adds 1 s per live frame.
6. **(confirmed)** `protocol/parsers.py:194`: an ED 04 frame with a bad checksum falls through to
   the live-frame fallback and is returned as spo2=95, hr=60.
7. `parsers.py:194`: a checksum byte of 0x00 is always accepted; the detector does not do this.
8. `parsers.py:197`: only `data_type == 0x01` is SpO2 (detector: any odd block id), and each
   frame is decoded without carried state, so base values set in an earlier frame are lost.
9. `parsers.py:38`: the 0xF1 reply is read as `[1:12]`, which takes in the checksum and trailing
   bytes; device.py already uses `[1:9]`.
10. **(confirmed)** `parsers.py:83`: `parse_device_info` drops every 0x00 serial byte, so
    `12 00 34` and `12 34` both give "1234".
11. `protocol/commands.py:62`: `build_storage_block_command` masks the checksum (and ids) with
    0xFF, not the protocol's 0x7F; `(1, 93)` gives checksum 0x80.
12. `protocol/manual.py:312`: `frames()` skips the whole expected frame length when a known
    opcode fails its checksum, instead of moving one byte to resync, so a valid subframe inside
    that span is lost.
13. `detector.py:164`: the detector reimplements the delta-nibble decoder that already exists as
    `decompression.decode_ed_subframes`; two copies drift (see #8). Call the shared one with a
    state dict instead of class attributes.

---

## Criteria

- [x] Each finding above is either fixed with a test that failed before the fix, or closed with
      a one-line reason in Execution Notes
- [x] Tests pass (`python3 -m unittest discover -s tests -t .`)

---

## Execution Notes

Done in patch 0043 (v0.5.10, together with T-111 and T-112), on aed72b4. Tests are in
`tests/test_decoder_review_t113.py`, one class per finding; each failed on aed72b4 except the
two regression guards (#6's plain bad checksum and #13's decoder comparison), which pass on both.

1. Fixed. A 16-byte info, serial or geometry chunk is consumed and skipped when it holds nothing.
2. Fixed in the same patch under T-112 (its long-recording test found it): a frame continuing a
   series with a known base is series data even when every delta is 0.
3. Fixed. The sequence is `byte 3 | byte 4 << 7`.
4. Fixed. The last block and sequence are kept across calls until `reset_decoder_state`, which
   the engine calls before every page. `detect_and_decode` (one report on its own) resets first;
   `tests/test_serial_engine.py` now resets in `setUp`.
5. Fixed. A stored sample's timestamp is the start plus its index in the series; ACK, index and
   live frames get the base timestamp. (The engine numbers records itself, so downloads did not
   change.)
6. Fixed. A frame that fails its checksum gives no samples instead of the live-frame fallback.
7. Fixed. A 0x00 checksum byte must match like any other.
8. Fixed. Odd block ids are SpO2, and `parse_ed_data_frames` takes a `state` dict to carry the
   base value between frames.
9. Fixed. The `0xF1` reply is read as bytes 1..8 (PROTOCOL.md 3.6). Two T-112 tests used 10-character
   strings there and now use 8.
10. Fixed. Only trailing 0x00 padding is dropped from the serial bytes.
11. Fixed. 7-bit ids and checksum.
12. Fixed. A known opcode that fails its checksum moves on one byte.
13. Fixed. The detector calls `decompression.decode_ed_subframes` with its carried state; its own
    copy of the nibble decoder is gone.

Suite: 573 tests, 13 skipped, OK.
