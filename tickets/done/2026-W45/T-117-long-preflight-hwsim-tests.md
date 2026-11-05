# T-117: Long-recording pre-flight tests on the hardware simulator (PO-400 over HID, PO-250 over serial)

- **Priority:** Normal
- **Owner:** Cloud
- **Related:** [T-112](T-112-download-engine-review-fixes.md) (the engine-level long tests), [T-118](../../open/T-118-capture-long-po400-download.md) (check this simulator against a real long download), release gate G12 (`docs/RELEASE_PLAN.md`)
- **Scope & Relevant Files:**
  - `tests/hwsim.py`
  - `tests/test_preflight_long_t117.py`
  - `docs/RELEASE_PLAN.md` (G12)

---

## Description & Context

psytrap asked for this on 2026-11-05:

> Do a 2x 12 hour + 22 sessions test for HWsim test for PO-400. plus 12 hour manual recording
> HID has these 64 byte frames with fill bytes (0xff) out of sync with packets and not aligning
> with the 64 byte framing even spilling over to next frame. include such behavior with random
> frame start to packet start offset or even two packets in one frame
> Do such big test with po-250 on HWsim without the frame chunking
> These big test only run as pre-flight checks, not by default. They take to long.

"2x 12 hour + 22 sessions" is read as the existing G12 data set: 22 recordings, two of them
12 h back to back plus 20 small ones (`hwsim.LONG_SESSIONS`), as psytrap defined it for T-112.

The T-112 long tests run the engine against a device object directly: replies always start at
offset 0 of a report and the last report is zero padded. Nothing ran a long download through the
real HID backends, or with the PO-400's real report framing, or on the PO-250 at all.

---

## Criteria

- [x] PO-400, 22 Auto recordings, through the Linux hidraw backend and through HidBackend (`hid`), every second compared
- [x] PO-400, 12 h Manual recording with the finger out for an hour, through both backends, every second compared
- [x] HID framing: 0xFF fill, random offset to the first packet, packets running into the next report, two packets in one report, fill runs crossing a report boundary
- [x] PO-250, the same 22 recordings over USB serial, as a byte stream with random read sizes, every second compared
- [x] The long runs are opt-in (`FIEDLE400_PREFLIGHT=1`); short versions run in the default suite
- [x] Wired into the release plan's pre-flight (G12)
- [x] Tests pass (`python3 -m unittest discover -s tests -t .`)

---

## Execution Notes

2026-11-05, cloud:

- `tests/hwsim.py`:
  - `HidFramer(seed)` packs a reply's packets into 64-byte reports: 0..63 fill bytes before the
    first packet, fill runs of 1..80 bytes between a quarter of the packets (so a run can
    cross a report boundary), the last report filled with 0xFF. A packet is never cut by fill,
    but it runs on into the next report wherever it ends. It counts the reports that hold the
    start of two packets, so a test can check the framing really was rough.
  - `SyntheticOximeter` and `SyntheticManualOximeter` take an optional framer. Without one they
    pack replies as before, so the T-112 tests are unchanged. They now also offer the
    FakeOximeter interface (`handle_output` / `poll` / `unplugged`), so the same device sits
    behind `HidrawSim` and `make_fake_hid_module`.
  - `HidrawSim` feeds replies into its socket as the host reads them. Before, a reply larger
    than the socket buffer would have blocked the test: the 12 h Manual series is one reply of
    533 reports.
  - `SyntheticPo250Port`: a serial port with a PO-250 behind it (protocol B), holding
    `LONG_SESSIONS` plus 10 minutes without a reading in the first 12 h recording. It answers
    `A7`/`A2`/`AD`/`A8`/`A3`/`A4`/`A5`/`A6` (`A7` also stops a running stream), ignores the
    PO-x00 probe, and logs `AA`/`AE` as destructive. Each read returns 1..256 bytes, and 5 % of
    reads return nothing (the line pauses). Assumed, not known: a last data frame with fewer
    than 3 samples left is filled with samples without a reading, and the model answer (none,
    which fiedle400 takes as a PO-250).
- `tests/test_preflight_long_t117.py`, opt-in with `FIEDLE400_PREFLIGHT=1`, 5 seeds each:
  hidraw Auto, hidraw Manual, the CLI's `download -f csv` over hidraw (row count), HidBackend
  Auto and Manual, PO-250 Auto (through `SerialBackend`'s probe and `make_engine`). They take
  about 12 s here. `FramerSmoke` (8 seeds of the small recordings through the framer) and
  `Po250Smoke` run in the default suite.
- Result: every run passed the first time. The detector skips the 0xFF fill and
  joins packets across reports, and the Manual and PO-250 paths cope with offset and split
  packets. No engine change was needed. To make sure the framing reaches the engine, a
  framer that changes one byte in every `ED` frame was tried by hand: only 5,980 of the
  43,200 seconds came out right.
- What this cannot show: how the real PO-400 places its fill bytes. The framer covers more
  cases than the reference captures show (there, replies start at offset 0 and are zero
  padded). [T-118](../../open/T-118-capture-long-po400-download.md) records a real long
  download to check the simulator against.
- `docs/RELEASE_PLAN.md` G12: the pre-flight command and level (a2).
