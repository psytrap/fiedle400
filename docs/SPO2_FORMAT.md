# Contec / Pulsox PO-400 `.SpO2` Binary File Format Specification

## 1. Overview

The `.SpO2` (or `.spo2`) binary format is the proprietary recording format produced and consumed by **Contec Medical Systems** software (specifically **SpO2 Assistant**) for pulse oximeters such as the CMS-50 series, CMS-60D, and Pulsox PO-400.

This format stores continuous 1 Hz pulse oximetry recordings consisting of:
- Blood Oxygen Saturation ($\text{SpO}_2$) in percent ($0 - 100\%$).
- Pulse Rate (PR / Heart Rate) in beats per minute ($0 - 250\text{ bpm}$).

It is also recognized and imported by open-source sleep analysis software such as **OSCAR** (Open Source CPAP Analysis Reporter) via its oximetry import wizard.

---

## 2. File Structure

A `.SpO2` file consists of two primary segments:
1. **Fixed Header**: Exactly 1,084 bytes (`0x043C` bytes).
2. **Data Payload**: Exactly $N \times 2$ bytes, where $N$ is the number of 1-second sample records.

$$\text{Total File Size} = 1084 + (N \times 2) \text{ bytes}$$

---

## 3. Header Specification (1,084 Bytes / `0x043C`)

All multi-byte numeric fields are stored in **Little-Endian** byte order (`<I`).

| Byte Offset | Size | Type | Field Name | Description / Valid Values |
| :--- | :---: | :--- | :--- | :--- |
| `0x0000` | 4 B | `uint32_le` | **Magic / Format ID** | Fixed constant `0x00000358` (decimal `856`). Validated by `SpO2.exe` at offset `0x4E2277`. |
| `0x0004` | 4 B | `uint32_le` | **Format Version** | Fixed constant `0x00000001` (Version 1). |
| `0x0008` – `0x0357` | 848 B | `bytes` | **Reserved Block 1** | Zero-filled (`0x00`). |
| `0x0358` | 4 B | `uint32_le` | **Device / Stream Flag** | Fixed constant `0x00000001` (Active channel / mode flag). |
| `0x035C` | 4 B | `bytes` | **Reserved Block 2** | Zero-filled (`0x00`). |
| `0x0360` – `0x0365` | 6 B | `bytes` | **Protocol / Transport Tag** | UTF-16LE string `b"B\x00L\x00E\x00"` (`"BLE\0"`). |
| `0x0366` – `0x041F` | 186 B | `bytes` | **Reserved Block 3** | Zero-filled (`0x00`). |
| `0x0420` | 4 B | `uint32_le` | **Start Year** | Year of recording start (e.g., `2026`). |
| `0x0424` | 4 B | `uint32_le` | **Start Month** | Month of recording start (`1` – `12`). |
| `0x0428` | 4 B | `uint32_le` | **Start Day** | Day of recording start (`1` – `31`). |
| `0x042C` | 4 B | `uint32_le` | **Start Hour** | Hour of recording start (`0` – `23`, 24-hour format). |
| `0x0430` | 4 B | `uint32_le` | **Start Minute** | Minute of recording start (`0` – `59`). |
| `0x0434` | 4 B | `uint32_le` | **Start Second** | Second of recording start (`0` – `59`). |
| `0x0438` | 4 B | `uint32_le` | **Sample Count ($N$)** | Total number of 1-second sample records ($1\text{ Hz}$). |

> [!NOTE]
> **Clockless recordings (`0, 0, 0, 0, 0, 0`):** Devices without a hardware RTC (such as the Pulox PO-250 / CMS50D+) report all-zero `A5` start date/time frames. `SpO2.exe` keeps `(0, 0, 0, 0, 0, 0)` in offsets `0x0420`–`0x0434` instead of substituting the PC clock, OSCAR detects clockless recordings via `00:00`, and `fiedle400`'s writer (`export.build_spo2_binary`) and reader (`recording.read_spo2_file`) preserve `(0, 0, 0, hour, minute, second)` <-> elapsed `"HH:MM:SS"` sample timestamps with `start_date_time = None`.

---

## 4. Payload Specification (Starting at Offset `0x043C`)

Each record represents 1 second of continuous measurement. Each record is exactly 2 bytes:

| Byte Offset | Type | Field Name | Range / Meaning | Sentinel / Invalid Value |
| :--- | :--- | :--- | :--- | :--- |
| $+0$ | `uint8` | **SpO2** | $1 - 100\%$ | `0x7F` (`127`) or `0x00` = Invalid / Probe-Out / Disconnected |
| $+1$ | `uint8` | **Heart Rate** | $1 - 250\text{ bpm}$ | `0xFF` (`255`) or `0x00` = Invalid / Probe-Out / Disconnected |

### Sentinel & Probe-Out Values
- The official Windows application `SpO2.exe` writes `[0x7F, 0xFF]` (`127, 255`) when the sensor probe is detached or signal is lost.
- Any values where $\text{SpO}_2 > 100$ or $\text{Pulse Rate} > 250$ (or equal to $0$) are treated as **probe-out / invalid** by decoders.

### Several sessions in one file
The format has one start time and one sample per second; it cannot describe several
recordings. `fiedle400`'s multi-session export (`download`, which defaults to all sessions) therefore writes the pause
between two stored sessions as probe-out samples (`[0x7F, 0xFF]`), so each record sits at its
real time and OSCAR's alignment with CPAP data stays correct (T-020). A pause longer than
12 hours (`MAX_GAP_FILL_S`) looks like a wrong device clock: it is not padded (that could be a
huge file), one probe-out sample marks the break, and a warning is printed; timestamps after it
are then too early by the unpadded time. The HTML viewer pads the same way (`export.pad_records`,
T-022), so it never draws a fall across the pause.

---

## 5. Software & Tooling Compatibility

1. **Contec SpO2 Assistant (Windows)**:
   - File dialog filter: `*.SpO2` (`.SpO2(Saves the complete data and can be opened with the current software only)`).
   - Expected default path: `%USERPROFILE%\AppData\Local\VirtualStore\Program Files (x86)\SpO2\Data\`.
   - Validates `magic == 0x358` (856) and parses start date/time block at offset `0x0420`.
   - **Verified by execution (T-011, 2026-10-20),** not just static analysis of `SpO2.exe`'s
     validation code path: the real SpO2 Assistant GUI, on a real Windows 8.1 laptop reached
     over SSH, opened `.spo2` files `fiedle400` wrote from real device downloads without error
     or rejection (including after the T-020 fix, a 371-sample multi-session file with a
     sentinel-padded gap, reported as the correct 6:11 duration). The reverse direction was
     also checked: `fiedle400/recording.py`'s `read_spo2_file` (then in `plot.py`, moved by T-013) correctly decoded a real
     SpO2-Assistant-written capture (`..._joint.SpO2` in the local archive, 11480 records,
     timestamp span matching exactly). Historical ticket:
     `T-011` (see `.planning/archive.md`).

2. **OSCAR (Open Source CPAP Analysis Reporter)**:
   - Imports `.SpO2` files via the **Oximetry Import Wizard**.
   - Aligns 1 Hz oximetry data against CPAP flow and pressure data using the header timestamp.
   - **Verified against OSCAR's actual source** (2026-10-19,
     `gitlab.com/CPAPreporter/oscar-code`, `oscar/SleepLib/loader_plugins/cms50f37_loader.cpp`,
     `CMS50F37Loader::readSpoRFile`) rather than taken on description alone. OSCAR's own project
     explicitly states PO-400 compatibility: "other companies, such as Pulox, simply rebadge
     Contec CMS50's under new names, such as the Pulox PO-200, PO-300, PO-400. These should also
     work" (`oximeterimport.cpp`). What its reader actually does, byte for byte:
     - Reads a `uint16` at `0x0000` and treats it as a **dynamic skip-to offset**, not a validated
       magic constant -- it never checks the value equals `856`, it just jumps there. This file's
       own value of `856` (`0x358`) works by construction, but OSCAR imposes no format-ID check
       of its own, so this field's role as a fixed "magic" is this project's own convention
       (matched by `SpO2.exe`'s validation at `0x4E2277`), not something OSCAR verifies.
     - Checks exactly one byte, `data[0x358] == 1`, then blindly skips 200 more bytes
       (`0x358` to `0x0420`) without reading or validating anything inside -- including the
       claimed `"BLE\0"` tag at `0x0360`. That tag's presence is unverified by OSCAR; it may
       still be accurate from other analysis, but OSCAR gives no independent confirmation of it.
     - Reads year/month/day/hour/minute/second as six consecutive `uint32`s starting at `0x0420`,
       then the sample count as a `uint32` at `0x0438` -- both **confirmed to match this
       document's layout exactly**.
     - Does **not** hardcode 2 bytes per record. It derives `bytes_per_record = remainder /
       samples` from the actual file size, and explicitly anticipates a 4-byte variant for some
       devices ("CMS50I .spo2 data have 4 digits, a 16bit, followed by spo2 then pulse"). This
       file's own writer (`fiedle400/export.py`) always emits exactly 2 bytes/record, so this
       doesn't affect `fiedle400`'s own output, but it means OSCAR's `.spo2` support is broader
       than a fixed 2-byte record.
   - **Two real discrepancies found, affecting how `fiedle400`'s own records are recognized:**
     - **Sentinel check is an AND, not independent per-field.** OSCAR only treats a record as
       probe-out when `SpO2 byte == 0x7F` **and** `Pulse byte == 0xFF` simultaneously
       (`if ((o2 == 0x7f) && (pr == 0xff))`) -- it does not treat either sentinel alone as
       sufficient. This document's §4 describes each field's sentinel independently. If
       `fiedle400` ever wrote a record where only one channel decoded as invalid (SpO2 = `0x7F`
       but Pulse = a real, valid value, or vice versa), OSCAR would import the invalid channel's
       sentinel as a literal, impossible reading (e.g. a `127%` SpO2 point on the chart) instead
       of blanking it. **Fixed (T-004, 2026-10-20):** `fiedle400/export.py`'s `build_spo2_binary`
       now writes the sentinel pair `(0x7F, 0xFF)` for both bytes whenever *either* channel is
       invalid, never a mixed pair -- its own output always matches OSCAR's AND-check. The mixed
       state was confirmed reachable, not just a defensive hypothetical: `fiedle400/engine/device.py`'s
       block-pairing logic (`flush_block_buffers`) derives `is_probe_out` from whichever of the
       SpO2/pulse event pair is present, checking only that one event's own status -- so a record
       whose SpO2 channel decodes "ok" while its pulse channel decodes `None` with no prior
       `last_block_heart_rate` to fall back on (e.g. the very first record of a session) reaches
       `export.py` as `spo2=<value>, heart_rate=None`, a genuinely mixed record, not merely one
       `export.py` could theoretically be handed.
     - **`0x00` is not a recognized sentinel in OSCAR's reader at all.** It is passed through
       literally as the value `0`; OSCAR has no special case for it. This document's §4 claiming
       `0x00` as an alternate sentinel for either field describes `fiedle400`'s/this spec's own
       convention, not something OSCAR's actual importer checks for.

3. **`fiedle400` CLI & Python Library**:
   - Native export support: `--format spo2` / `-f spo2` (default format is `html`).
   - File extension: `.spo2` or `.SpO2`.
   - Zero-date `(0, 0, 0, hour, minute, second)` headers round-trip with `start_date_time = None` and elapsed `"HH:MM:SS"` timestamps through `recording.read_spo2_file` and `export.build_spo2_binary`; default filenames for clockless downloads use the single PC store timestamp `fiedle400_download_<YYYY-MM-DDTHHMMSS>.<ext>`.

---

## 6. Reference Implementation (Python)

### 6.1 Writer / Exporter

```python
import struct
from datetime import datetime
from typing import List, Optional, Tuple

HEADER_SIZE = 1084

def build_spo2_file(
    start_date_time: Optional[datetime],
    samples: List[Tuple[Optional[int], Optional[int]]],
) -> bytes:
    """Build a complete binary .SpO2 file.
    
    Args:
        start_date_time: Recording start timestamp, or None for clockless devices (e.g. PO-250).
        samples: List of (spo2, heart_rate) tuples, 1 per second.
                 None indicates invalid / probe-out.
    Returns:
        bytes: Complete binary .SpO2 file content.
    """
    hdr = bytearray(HEADER_SIZE)
    # 0x0000: Magic (0x0358 = 856), 0x0004: Version (1)
    struct.pack_into("<II", hdr, 0x0000, 0x0358, 0x0001)
    # 0x0358: Channel flag (1)
    struct.pack_into("<I", hdr, 0x0358, 0x0001)
    # 0x0360: "BLE" UTF-16LE tag
    hdr[0x0360:0x0366] = b"B\x00L\x00E\x00"
    # 0x0420: Datetime block (all zeros for clockless recordings) and sample count
    if start_date_time is not None:
        date_fields = (
            start_date_time.year,
            start_date_time.month,
            start_date_time.day,
            start_date_time.hour,
            start_date_time.minute,
            start_date_time.second,
        )
    else:
        date_fields = (0, 0, 0, 0, 0, 0)
    struct.pack_into("<7I", hdr, 0x0420, *date_fields, len(samples))
    payload = bytearray(len(samples) * 2)
    for i, (spo2, hr) in enumerate(samples):
        # Write (0x7F, 0xFF) for both bytes whenever either channel is invalid
        # so OSCAR's AND-check (§5.2) always treats the sample as probe-out.
        is_valid = (
            spo2 is not None and 1 <= spo2 <= 100
            and hr is not None and 1 <= hr <= 250
        )
        payload[i * 2] = spo2 if is_valid else 127
        payload[i * 2 + 1] = hr if is_valid else 255

    return bytes(hdr + payload)
```

### 6.2 Reader / Decoder

```python
def read_spo2_file(data: bytes) -> Tuple[Optional[datetime], List[dict]]:
    """Parse a .SpO2 binary file."""
    if len(data) < HEADER_SIZE:
        raise ValueError("Data smaller than header size (1084 bytes)")
    magic, ver = struct.unpack_from("<II", data, 0x0000)
    if magic != 0x0358:
        raise ValueError(f"Invalid magic: 0x{magic:08x} (expected 0x00000358)")
    
    y, m, d, H, M, S, count = struct.unpack_from("<7I", data, 0x0420)
    start_date_time = None if (y, m, d) == (0, 0, 0) else datetime(y, m, d, H, M, S)
    payload = data[HEADER_SIZE:]
    
    records = []
    for i in range(min(count, len(payload) // 2)):
        s_val = payload[i * 2]
        h_val = payload[i * 2 + 1]
        is_valid = (1 <= s_val <= 100) and (1 <= h_val <= 250)
        records.append({
            "second": i,
            "spo2": s_val if is_valid else None,
            "heart_rate": h_val if is_valid else None,
            "valid": is_valid,
        })
    return start_date_time, records
```

---

## 7. SpO2 Assistant Analysis Definitions (Reference Only)

Reference material from T-017 (2026-10-20). This section describes how the vendor's
SpO2 Assistant computes its report values. It is **not** a `fiedle400` feature spec;
`fiedle400/desaturation.py` implements it for the HTML viewer (T-018).

Sources: [M] = *SpO2 Assistant User Manual*, CONTEC, 2010-05-27
(`http://manual.pulseoximeter.org/SPO2_Assistant_Manual.pdf`), section given;
[X] = static disassembly of `SpO2.exe` (gitignored local archive artifact),
virtual address given (image base `0x400000`). Anything not backed by one of these is
marked *inferred*. A decode counts as validated once the real program has reproduced
predicted numbers; `SPO2_ASSISTANT_CHECKS.md` is the procedure for that check.

### 7.1 Report values

| Report label | Definition | Source |
| :--- | :--- | :--- |
| Basal SpO2 (%) | Mean of the valid SpO2 samples (any value but the `0x7F` sentinel) **outside every event's descent** (start to nadir, both included): (sum of valid samples - sum of the event samples) / (valid count - event sample count). Not computed when that count is 0 (`0x54d04a`-`0x54d04e`); printed `%3.1f`. Decoded in T-031 and static-analysis-verified in `P152`: the report object's field `+0x50` (getter `0x468a30`, XML `<basal>` written at `0x4fdbcd`) is set at `0x54ced1`-`0x54d059`, which sums a value/count list of the SpO2 channel skipping `0x7F` (`0x468920`), then walks the SpO2 event list (`start`, `duration`) and subtracts every sample from `start` to `start + duration` inclusive (`0x54cfd7`-`0x54d031`: `cnt_ev += duration + 1`, `for k = 0..duration`). `criteria` (`0x6263cc` / `0x56027a`) is never referenced. This is the rule `fiedle400/desaturation.py` uses; T-019's real run (96.2 vs. 96.23 predicted, plain mean 95.39) also fits it. Small difference: the program counts a raw 0 as valid, `desaturation.py` only 1..100 (fiedle400's own files never contain a 0). | [M] §5.4.7.3, [X] |
| Total Event | Number of SpO2 desaturation events (7.2). | [M] §5.4.7.3 |
| Index (1/hr) | "the event number per hour" (events / recording hours). | [M] §5.4.7.3 |
| Adjusted Index (1/hr) | Total Event divided by the "effective" time length instead of the total. | [M] §5.4.7.3 |
| Artifact (%) | Share of non-effective data: "that zero value area and excluding data area" (zero/invalid samples plus user-excluded ranges, see [M] §5.4.2 Exclude data and §7.2 below; computed from the masked buffers `+0x04`/`+0x14` and masked histograms `+0x74`/`+0x84` at `0x54c93b`). | [M] §5.4.7.3, [X] |
| Avg. Low SpO2 (%) | "the average value of 'Minimum SpO2' for all SpO2 events" (mean of event nadirs). | [M] §5.4.7.3 |
| Time (min) <88% | Time below the desaturation criteria level; "88 is a desaturation criteria level (set in analysis parameter dialog box)". Default 88 % confirmed in code: a global at `0x6263cc` initialised to 88 in `.data`, read via `0x56027a`, written only by the Analysis Para dialog (`0x4fc007`, setter `0x56026b`), so it is not loaded from `config.ini`/`SpO2.ini` (*inferred* from no other writer). `desaturation.py`'s `summarize`/the viewer's `summarizeEvents` compute it as `time_below_criteria_seconds`, over the same 1..100 valid samples as `artifact_percent` and the other values here -- not a separately-filtered count (T-032 found it wasn't, fixed in T-044). | [M] §5.4.7.3, [X] |

### 7.2 Desaturation event algorithm

**Parameters.** The analysis-parameter XML writer (`0x4fde76`-`0x4fdf2d`) emits
`<analy_para><spo2><drop/><min_time/><max_time/><oscillation/><max_avg/><criteria/></spo2><pulse><drop/><time/></pulse>`.
The detector is built at `0x532a43` (`call 0x533300`) with exactly these values:

| Parameter | Default | UI range | Meaning (from the code) | Source |
| :--- | :---: | :---: | :--- | :--- |
| `drop` (Percent Drop For Event) | 4 % | 1-20 | Minimum depth: start value minus nadir value. | [X] init `0x531e96`, `0x53215b`; ranges from exe strings |
| `min_time` (Minimum Event Duration) | 10 s | 1-180 | Minimum descent duration, and the maximum gap bridged when merging (below). | [X] same |
| `max_time` | 180 s | fixed | Maximum descent duration. | [X] `push 0xb4` at `0x532a55` |
| `max_avg` | 2 | fixed | Average fall rate must be **below** 2 %/sample; steeper drops are rejected. | [X] `0x535e42` |
| `oscillation` | 1 | fixed | Rebound tolerance in % for merging partial descents. | [X] `0x53580e` |
| valid range | 0..100 | fixed | Samples outside it break an event (e.g. the `0x7F` probe-out sentinel). | [X] `0x535469`, `0x535f60` |
| Pulse change / time | 6 bpm / 8 s | 2-20 bpm | Pulse-rate event parameters (7.3). | [X] `0x531eb0`, `0x531ebd` (and `0x532175`, `0x532182`) |

**The algorithm.** One walk over the samples (`.SpO2` data is 1 Hz, so a sample is a second),
carrying two descents and nothing more:

- the **active descent**, still growing -- its peak index and value, its running nadir index and
  value;
- the **pending descent**, already closed and waiting to learn whether the next one merges into
  it. There is never more than one: the merge test closes over exactly these two descents and
  nothing further ahead, so the decision is always made the moment a descent closes;
- a **dropout flag**, set by any sample outside 0..100 and captured onto the next descent that
  opens, so each descent knows whether a dropout immediately preceded it.

Per sample, against the previous one:

1. Outside 0..100: set the dropout flag and close the active descent.
2. A rise (`s[i] > s[i-1]`): close the active descent.
3. A flat sample: extend the active descent's nadir index.
4. A fall (`s[i] < s[i-1]`): extend the active descent; or, if none is active and `s[i-1]` is
   between 1 and 99, open one with its peak at `i-1`.

So the **baseline is the last sample before the fall starts (the local peak)**, not a moving
average or a rolling baseline -- and a plateau before the fall leaves the peak on its last sample,
while a plateau at the bottom extends the descent.

**Closing a descent is where merging happens.** One whose nadir never moved past its peak is
dropped. Otherwise it becomes the pending descent if there is none. If there is, the two are
joined when the closing one starts at most `oscillation` (1 %) above where the pending one ended,
ends lower and starts lower than it, and begins at most `min_time` samples after its nadir. On a
join the pending descent keeps its peak, adopts the new nadir and *stays pending* -- which is what
lets a staircase chain through any number of steps without a second pending slot. Joining in a
descent whose dropout flag was set marks the pending descent as spanning a dropout. A descent that
does not join resolves the pending one and takes its place. At the end of the series the active
descent is closed, then the pending one resolved.

**Resolving a pending descent** counts it as an event when all of these hold, with
`duration = nadir_idx - peak_idx` and `depth = peak_val - nadir_val`: `depth >= drop`,
`min_time <= duration <= max_time`, `depth / duration < max_avg` (integer division), and it is not
marked as spanning a dropout. Everything else is discarded silently.

That last rule is the decoded "every sample from start to nadir is inside 0..100" in bounded form:
a dropout cannot fall inside a single descent, since it would have closed it, so the only way one
lands inside an event is a join bridging the gap it sits in -- which is what the mark records.

**Implementation detail.** `SpO2.exe` splits the above across three functions, and
`fiedle400/desaturation.py` mirrors that split: one walk over the samples builds a complete candidate
list, a second walk joins and resolves it, and the dropout rule stays a literal re-read of each
surviving span instead of a propagated flag. That form is easier to write and to check against the
disassembly, and it buys no extra lookahead over the single walk. The addresses are **detection**
`0x535430`, per sample, with a candidate's start index/value, nadir index/value, `duration` and
`depth` recorded at `0x535d60`; **merging** `0x535710`, active because `oscillation` = 1; and
**acceptance** `0x535df0` + `0x535f60`. The single-pass equivalence above is argued from the code,
not separately checked against the real program.

**User-excluded ranges (`Exclude data`, verified in [X]).** The session object (`0x545120`) holds dual sample buffers — working/masked (`+0x04` SpO2, `+0x14` PR, `+0x24` PI) and raw/unmasked (`+0x34`, `+0x44`, `+0x54`) — plus an in-memory `std::map<int, int>` of excluded intervals at `+0x64` (`start -> len`, getter `0x4efbc0`). Invoking `Exclude` (`0x8064` -> `0x532cb7`) merges the interval into `+0x64` (`0x532fef`), overwrites `[start, start + len)` in the working buffers with probe-out sentinels `0x7F`/`0xFF`/`0xFFFF` (`0x532834`), and immediately re-runs event detection (`0x53294e()` on working buffers `+0x04`/`+0x14`) and report computation (`0x54c93b()` on masked histograms `+0x74`/`+0x84` and masked SpO2 `0x4efc20(1)`). `Undo Current` (`0x8065` -> `0x532f15`) and `Undo All` (`0x8066` -> `0x532c52`) restore the affected samples from the raw buffers (`0x532834` / `0x53272f`) and re-run `0x53294e()` + `0x54c93b()`. Chart rendering (`0x4ef339`–`0x4ef3e1`) reads the raw buffers (`use_masked = false`) and overlays shading from `+0x64`. Exclusions are **in-memory only**: they are not written to `.SpO2` (Save/Save As at `0x4fc3fc`/`0x4ff2c4` copies the original file via `KERNEL32!CopyFileW`, and CSV/Wave export at `0x4ff567`–`0x4ff5cf` reads the raw buffers), not written to report XML (`0x4fd8e1`–`0x4fde60` only writes computed summary metrics), and closing a session with a non-empty `+0x64` prompts `STR_CloseReview` (`0x4f8bf8`). Note that "duration" is the **descent time to the nadir**, not the time spent below the start value, which differs from AASM-style scoring.

**Validated (T-019, 2026-10-20).** `scripts/make_desat_probe.py` writes a synthetic
probe recording with predicted report values; T-019 ran it through the real SpO2
Assistant (Windows 8.1 laptop) three times, varying `drop` and `min_time`:

| Run | Parameters | Predicted events | Actual events |
| :---: | :--- | :---: | :---: |
| 1 | drop=4, min_time=10 (default) | 7 | 7 |
| 2 | drop=3, min_time=10 | 8 | 8 |
| 3 | drop=4, min_time=8 | 9 | 9 |

All three matched exactly, validating the acceptance formula above (`depth >= drop`,
`min_time <= duration <= max_time`, `depth / duration < max_avg`, `oscillation`-based
merging) against the real program, not just its static decode. Index, Adjusted Index,
Avg. Low SpO2, Time <88%, Minimum SpO2 and Artifact % also matched in every run. Two
previously-undecoded report fields were confirmed from the live UI's German labels:
`Ereignis<88%` (count of events whose nadir crosses the criteria level) and
`Durchschn. niedrige SpO2<88%` (mean nadir of only those sub-criteria events) --
both matched exactly. The only discrepancy across all three runs: Basal SpO2 read
+0.8 pts higher than predicted every time (see §7.1's note on excluded ranges, still
*inferred* not confirmed). Historical ticket:
`T-019` (see `.planning/archive.md`).

### 7.3 Pulse-rate events

Decoded in T-029 from [X]. There is no separate pulse detector: right after the SpO2 run,
`0x532b39`-`0x532c20` builds a **second instance of the same detector class** (constructor
`0x533300`, run `0x5350a0`, detection `0x535430`, merging `0x535710`, acceptance
`0x535df0`/`0x535f60`) on the pulse channel and stores its events in the pulse event list
(`+0xa4`; the SpO2 list is `+0x94`). The constructor takes seven values; the two instances
differ only in these:

| Constructor value | SpO2 instance (`0x532a43`) | Pulse instance (`0x532b39`) |
| :--- | :---: | :---: |
| `drop` | Percent Drop For Event (4 %) | Pulse change (6 bpm), `[+0xc4]` via `0x53326c(0)` |
| valid range (hi / lo) | 100 / 0 | **254** (`push 0xfe`) / 0 |
| `min_time` | 10 s | Pulse time (8 s), `[+0xc8]` via `0x53326c(1)` |
| `max_time`, `max_avg`, `oscillation` | 180 s, 2, 1 | 180 s, 2, 1 (same pushes) |

So the steps of 7.2 apply unchanged to the pulse series in bpm: an event is a **fall** of at
least 6 bpm (start value minus nadir), lasting 8-180 s to the nadir, with an average fall below
2 bpm per second (integer division), merged across rebounds of at most 1 bpm; a pulse value
above 254 (the `0xFF` sentinel) breaks it. A rise in pulse rate is never an event, because
step 2 of the detection ends a candidate on any rise. The pulse event list feeds the pulse
columns of the report XML (`0x4fd8e1`-`0x4fdb63`): `<totle>`, `<time>` (seconds / 60.0), `<avg>`,
`<index>`, `<artifact>`, and `<artifact_index>` (pulse valid count checked via `0x4c2200` `!= 0xFF`
at `0x54ce83`; `fiedle400` uses `1..250`, unreachable on `fiedle400`-exported files).
`fiedle400/desaturation.py`'s `detect_pulse_events` implements it, `summarize_pulse` computes the
pulse report values, and the viewer shows the events as bands on the heart-rate series with
adjustable parameters (T-030). Static-analysis-verified against `SpO2.exe` in `P152` (shared
detector class already runtime-validated in `T-019`; no separate Windows GUI run needed).
