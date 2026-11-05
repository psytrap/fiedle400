# T-118: Record the traffic of a real PO-400 download of a recording longer than 4 h, and check the simulator against it

- **Priority:** Normal
- **Owner:** Either (local: record; cloud: analyse)
- **Related:** [T-117](../done/2026-W45/T-117-long-preflight-hwsim-tests.md) (the simulator this checks), [T-112](../done/2026-W45/T-112-download-engine-review-fixes.md) #1 (third `9D 04` offset byte), release gate G12 (c)
- **Scope & Relevant Files:**
  - `tests/capture_tools/` (recording tools)
  - `tests/hwsim.py` (`SyntheticOximeter`, `HidFramer`)
  - `docs/PROTOCOL.md` (§3.5 series reads)
  - `archive/capture/` (where the capture goes)

---

## Description & Context

psytrap asked for this on 2026-11-05: "Another ticket for analyse traffic on po-400 with long
recording >4h. Then use it to check against hwsim testing."

No capture shows a PO-400 recording longer than 16,383 s (4 h 33 min). So three things in the
simulator are guesses: the third offset byte of `9D 04` (bits 14..20), the length of one `9D 04`
reply (`LONG_REPLY_SAMPLES` = 600), and how the device places 0xFF fill in its 64-byte reports
(`HidFramer`, T-117). G12 (c) also needs this download.

Steps:
1. Record a night on the PO-400 in Auto mode, longer than 4 h 33 min (better: 8 h or more).
2. Download it with the traffic recorded: `fiedle400 download --dump ...` or a usbmon/pcap
   capture (`tests/capture_tools/`). Read-only; no erase in the same run.
3. View the result: the end must not repeat the start (G12 c).
4. Cloud: compare the capture with the simulator: offset bytes past 16,383, the reply length,
   where packets start in a report, the fill bytes (0xFF or 0x00, where they sit), the end of
   series marker. Change `hwsim.py` (and the Arduino emulator, if it differs) to match, and
   put a trimmed capture into `tests/fixtures/` if it is small enough.

---

## Criteria

- [ ] A capture of a real PO-400 download of a recording longer than 4 h 33 min is in `archive/capture/`
- [ ] The downloaded recording is complete; the end does not repeat the start (G12 c)
- [ ] The capture's offsets, reply length and report framing are written down in `docs/PROTOCOL.md`
- [ ] `tests/hwsim.py` matches the capture, or the differences are listed here
- [ ] Tests pass (`python3 -m unittest discover -s tests -t .`, and with `FIEDLE400_PREFLIGHT=1`)
