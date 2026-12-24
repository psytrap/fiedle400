# Protocol B: Contec CMS50F v3.7 / CMS50I / CMS50H Serial Protocol Specification

Bit- and byte-accurate wire protocol reference for the **second, unrelated** Contec protocol
documented in this repo ("protocol B" in `CMS50_COMPATIBILITY.md`), used by the CMS50F with
firmware 3.7, the CMS50I, the CMS50H, and the Pulox PO-250. **Read-only download is implemented
for the PO-250 (`fiedle400/engine/cms50f37.py::Cms50F37Engine`)**; other protocol-B models
(`CMS50*`) are probed and refused clearly instead of guessing (`fiedle400/serial_port.py::probe_cms50f37`,
`fiedle400/protocol/cms50f37.py`).

This is the wire-level sibling of `PROTOCOL.md` (which documents the PO-400's own protocol,
called "protocol C" below for contrast). See `CMS50_COMPATIBILITY.md` for which real-world
models (PO-250, PO-300, CMS50F/I/H, ...) speak which protocol -- confirmed as protocol B for the
PO-250 (`P130`), and still an open question for the PO-300 (findings 6-8 there).

**Evidence.** *Src* = OSCAR source (`cms50f37_loader.cpp`, gitlab.com/CrimsonNape/OSCAR-code).
*Wire* = a 2014 third-party serial capture of a real CMS50F 3.7, decoded in
`CMS50_COMPATIBILITY.md` §6 (`archive/capture/cms50f37-2014/`, not in git). *RE* = static
analysis of `SpO2.exe` v3.1.0.1, bundled inside the "Smart Device Assistant" installer
(`archive/bruteforce/smart_device_assistant/`), done 2026-10-29. *Inferred* = concluded from the
above, not seen directly.

---

## 1. Core Framing Rules

1. **9-byte fixed-length requests**: `7D 81 [op] [user] [session] 80 80 80 80` (Src; Wire). Unlike
   protocol C, every byte after the `7D` prefix has **bit 7 set**, including the two unused
   argument slots, which are left at the padding value `0x80` rather than a 7-bit `0x00` (Src).
2. **No checksum.** Protocol C's mod-128 checksum byte has no equivalent here (Src; Wire). A
   corrupted request or reply has no way to be detected except by failing to match a known reply
   code/length.
3. **Replies are `[code] [high bits] [data...]`, length fixed per code** (Src, table below). Byte 0
   is the code (`0x00`-`0x1F`, i.e. always below `0x80`, the opposite of protocol C's `header >=
   0x80` rule). Byte 1's bit *k* is the real bit 7 of data byte *k* (stripped the same way
   protocol C strips data bit 7, but carried in a dedicated byte instead of being spread by
   position).
4. **Opcodes are protocol C's opcodes plus 0x80, mostly in a disjoint range.** A protocol-B request
   byte equals `0x80 | op`; the project's `fiedle400/protocol/cms50f37.py::build_command` stores
   the *unmasked* opcode (`A7`, `A8`, ...) and ORs in `0x80` when building the frame, matching how
   `CMS50_COMPATIBILITY.md` §1/§6 and OSCAR's source name these commands.

---

## 2. Command & Response Registry

### 2.1 Outbound Host Requests
| Opcode | Name | Reply code | Evidence | Description |
| :---: | :--- | :---: | :---: | :--- |
| `A7` | Stop stored stream | `0C` | Src; Wire | First half of the "hello" handshake |
| `A2` | Stop live stream | `0C` | Src; Wire | Second half of hello, sent right after `A7` |
| `A8` | Model query | `02` ×1-2 | Src; Wire; RE | `fiedle400`'s only probe command beyond hello |
| `A9` | Vendor query | `03` | Src; Wire | e.g. `"Contec"` |
| `AA` | Device ID (user-set name) | `04` | Src; Wire | **On the PO-400 this opcode is `FLASH_CLEAR`** (`PROTOCOL.md` §2.1) -- never send it to an unidentified device |
| `A0` | Version query | `06` | Src; Wire | Meaning unconfirmed (OSCAR: "get version") |
| `A3` | Session count | `0A` | Src; Wire | User 0's recording count |
| `A4` | Session duration | `08` | Src; Wire | Half-seconds (CMS50F) or quarter-seconds (CMS50I/H), see §4 |
| `A5` | Session start time | `07`, `12` | Src; Wire | Date frame then time frame |
| `A6` | Download session data | `0F` or `09` | Src; Wire | `0F` = CMS50F (3 samples/frame); `09` = CMS50I (1 sample + PI) |
| `AB` | Username query | `05` | Src; Wire | |
| `AC` | Perfusion-index-available query | `0E` | Src; Wire | |
| `AD` | User count | `10` | Src; Wire | |
| `AE` | **Erase a recording** | -- | Src | **Never sent by `fiedle400`; no code path can reach it (`Cms50F37Engine` is read-only)** |
| `AF` | Unknown | (none) | Wire | Sent in the capture's command sequence; no reply observed |
| `B0` | Device info | `11` | Src; Wire | Fields unknown |
| `B1` | Synchronize device time | `0B` | RE | `[hour, minute, second, 0, 0, 0]` (`SpO2.exe` `0x4916da..0x49173a`); **never sent by `fiedle400`** |
| `B2` | Synchronize device date | `0B` | RE | `[year // 100, year % 100, month, day, weekday, 0]` via `idiv 0x64` (`SpO2.exe` `0x4916da..0x49173a`); **never sent by `fiedle400`** |
| `B3` | Unknown | `13`, `14` | Wire | Blanks / zeros in the capture |

### 2.2 Reply Frame Lengths (by code, byte 0)
From OSCAR's length table, reproduced as `fiedle400.protocol.cms50f37.LENGTHS` (indexed by `code &
0x1F`); only non-zero entries are real reply codes:

| Code | Length | Meaning |
| :---: | :---: | :--- |
| `02` | 9 | Model (frame 1 of up to 2) |
| `03` | 9 | Vendor |
| `04` | 9 | Device ID |
| `05` | 9 | Username |
| `06` | 4 | Version |
| `07` | 8 | Session start date |
| `08` | 8 | Session duration |
| `09` | 6 | Sample data, CMS50I (1 sample + PI) |
| `0A` | 4 | Session count |
| `0B` | 4 | Command feedback (`[cmd, reason_code]`: `0x00` completed, `0x03` device recording, `0x05` feature not supported; RE `0x50ea9d`) |
| `0C` | 2 | Hello ack |
| `0E` | 3 | Perfusion-index-available |
| `0F` | 8 | Sample data, CMS50F (3 samples) |
| `10` | 3 | User count |
| `11` | 9 | Device info |
| `12` | 8 | Session start time |
| `13`, `14` | 9 | Unknown |

---

## 3. Frame Splitting

`fiedle400.protocol.cms50f37.split_frames(buf)` cuts a raw byte stream into `Frame(code, data)`
objects (a frozen dataclass; see the module). This is internal to protocol B -- it is *not* the
protocol-agnostic interface between an engine and the CLI. That role belongs to
`protocol.models.DecodedPacket`, which protocol C's `SerialPacketDetector` already produces
directly from bytes (it has no separate raw-frame stage to name). `Cms50F37Engine`
(`fiedle400/engine/cms50f37.py`) consumes `Frame` objects internally and emits `DecodedPacket`
instances outward, so the CLI and export code need no protocol-specific branches.

Splitting proceeds as follows:

1. Scan forward one byte at a time; a byte is a frame start only if `code < 0x80` and
   `LENGTHS[code & 0x1F] != 0` (§2.2) -- unlike protocol C, there is no sync byte to anchor on, so
   a byte that happens to match a valid code by coincidence would be misread. This has not been
   seen in practice (Wire) but is an open risk noted in the code.
2. If the buffer does not yet hold the full frame length, stop and return the unconsumed tail as
   `rest`, to be prepended to the next read.
3. For a complete frame, restore bit 7 of each data byte from byte 1 (`hi`): data byte *k* becomes
   `(raw & 0x7F) | (0x80 if (hi >> k) & 1 else 0)`.

No resynchronization-by-scanning is needed beyond skipping one byte at a time, and no cross-frame
decode state is kept -- a material difference from protocol C's `SerialPacketDetector`
(`fiedle400/engine/detector.py`), which must resync on several possible sync bytes and tracks
state across frames for its nibble-packed, delta-encoded samples.

---

## 4. Sample Encoding

`A6`'s data frames (`fiedle400.protocol.cms50f37.samples`, Src):

- **Code `0F` (CMS50F)**: 3 samples per frame, each an independent `(SpO2, pulse)` byte pair --
  *not* nibble-packed or delta-encoded like protocol C's `0xED` subframes (`PROTOCOL.md` §3.5).
- **Code `09` (CMS50I)**: 1 sample plus a perfusion index (PI) byte, which `fiedle400`'s model
  does not keep.
- **No-reading sentinel**: `pulse == 0xFF`, `spo2 == 0`, `spo2 > 100` or `pulse == 0` all decode to
  `(None, None)` (Src/Inferred) -- a different sentinel scheme from protocol C's out-of-range
  127/255 markers (`PROTOCOL.md`, `fiedle400/engine/detector.py`).
- **Duration unit**: `A4`'s reported count is in **half-seconds for a CMS50F**, **quarter-seconds
  for a CMS50I or CMS50H** (`duration_divisor`, keyed off the model string from `A8`) -- unlike
  protocol C, which always reports whole seconds (`PROTOCOL.md` §1 rule 4).

---

## 5. Observed Command Sequences

### 5.1 Wire capture (2014, SpO2 Assistant 2.x downloading a real CMS50F 3.7)
`CMS50_COMPATIBILITY.md` §6 decodes the full exchange. Command order:
`A7 A2 A8 A9 AA B0`, then `A7 A2 A0 B0 AC B3 AD A3 AB A4 A5 AF A7 A2 A6`. SpO2 Assistant sets
115200 8N1 before the first request, switches to 19200 8O1 and back once without writing
anything, and repeats the `A7`/`A2` hello right before `A6`, matching OSCAR's `resetDevice()`.

### 5.2 Code path found in `SpO2.exe` v3.1.0.1 (RE, 2026-10-29)
Static analysis of the binary bundled in "Smart Device Assistant" (`archive/bruteforce/
smart_device_assistant/`) found **two separate command-send functions**:

- One (at a given build's `0x49baa9`) sends exactly protocol C's opcode set
  (`80-9F, A0-A3, A6, A7, BE`) -- confirmed identical to the already-documented 3.1.0.4 behavior.
- A second, distinct function (`0x4915c5`) sends `A0-AF, B0-B3, B7, B8` -- protocol B's command
  space. Its call sites fire `A7 A2 A0 B0 AC B3` in that exact order, matching the first six
  commands of the 2014 wire capture above almost verbatim.

**Framing check (`7D 80` vs `7D 81`, resolved by RE):** `0x4915c5` initially writes `0x80` to
byte 1, then calls `0x4c0682` (`encode_high_byte`), which packs bit 7 of the 7 payload bytes
(`[opcode, arg0..arg5]`) into byte 1. Because `opcode >= 0x80` and 7-bit arguments are `< 0x80`,
byte 1 becomes `0x81` on the wire, matching §1.1's `7D 81` framing rule and the 2014 wire capture.

This function's existence is the mechanical explanation for why a real PO-300 owner's device was
detected by "Smart Device Assistant" (which bundles this build) but not by plain "SpO2 Assistant"
(the 3.1.0.4 build, which only has the first function) -- see `CMS50_COMPATIBILITY.md` finding 6.

---

## 6. Differences from Protocol C (`PROTOCOL.md`), Summary

| | Protocol C (PO-400) | Protocol B (this document) |
| :--- | :--- | :--- |
| Transport | USB HID (`28E9:028A`) | USB-serial, 115200 8N1, or Bluetooth |
| Argument encoding | 7-bit | bit 7 forced set |
| Checksum | mod-128 | none |
| Reply header | `>= 0x80` | `< 0x80`, with a separate high-bits byte |
| Sample packing | nibble-packed deltas across frames | flat per-sample byte pairs |
| Duration unit | seconds | `A4`: bytes, 2 per 1 Hz sample (OSCAR: half-seconds on a CMS50F, quarter on a CMS50I) |
| Erase | `9D 7F` | `AE` |
| Opcode `AA` | `FLASH_CLEAR` | Device ID query |

---

## 7. Implementation Status in `fiedle400`

**The PO-250 is supported for read-only download in this protocol (T-105, v0.5.9; verified on a
real PO-250 in P130).** Every other protocol-B device is refused.

- **Discovery** (`serial_port.py::probe_cms50f37`, `probe_any`): only after the protocol-C probe
  fails on a serial port. Sends the flush (`80`×7), hello (`A7`, `A2`), user count (`AD`) and
  model query (`A8`). The port counts as protocol B only if the hello comes back as `0C 80` and
  `AD` as a `0x10` frame, every byte after the code with bit 7 set
  (`split_frames(strict=True)`).
- **Model gate** (`protocol/cms50f37.py::is_refused_model`, `protocol/hardware.py::PROTOCOL_B_MODEL_STRINGS`):
  a device whose `A8` reply starts with `CMS50` (CMS50F v3.7, CMS50I, CMS50H) is refused
  (`SerialBackend._refuse_cms50f37`). Confirmed PO-250 string `"50D(A)+"` (real Pulox PO-250 on
  CP210x `10C4:EA60`, confirmed in `P130`) resolves to `Pulox PO-250 (protocol B, model string "50D(A)+")`
  with `is_known_model(...) == True`. Any other non-`CMS50*` answer, or none, is still accepted by
  `Cms50F37Engine` but labeled neutrally as `Pulox PO-x00 (protocol B, ...)` (`is_known_model(...) == False`)
  so an unconfirmed protocol-B PO-300 (`P102`) is not mislabeled as a PO-250.
- **Engine** (`engine/cms50f37.py::Cms50F37Engine`, picked by `serial_engine.make_engine`):
  `info` (`A8`, `A3`), `sessions` (`A3`, then `A4` and `A5` per recording) and `download` (`A6`
  until the announced number of samples or 2 s of silence; a warning if fewer came, then `A7`).
  `A4` is a length in bytes, 2 per 1 Hz sample (41,808 → 20,904 samples, 5 h 48 m 24 s in the
  capture; kaivol reads `length / 6` frames of 3 samples).
- **Refused, never sent:** erase (`AE`), `AA`, clock (`set-time`, `B1`/`B2`), live
  mode. `clear` is refused on every serial port anyway (T-104).
- **Clockless PO-250 hardware note:** A real Pulox PO-250 (`10C4:EA60`, `A8` model `"50D(A)+"`)
  has no hardware RTC or on-device `Clock` menu (confirmed in the official Pulox PO-250 manual,
  where `Settings` contains only `Alarm`, `Record`, and `Exit`, and batteries are removed when
  idle >2 hours). Its `A5` start date/time frames return all zeros (`0x07` + `0x12`). Matching
  SpO2 Assistant (`SpO2.exe` v3.1.0.1), `fiedle400` displays `00:00:00` in session listings,
  emits relative elapsed `HH:MM:SS` sample timestamps starting at `00:00:00`, writes zero-date
  `(0, 0, 0, 0, 0, 0)` `.SpO2` headers (see `SPO2_FORMAT.md` §3), and names default downloads
  `fiedle400_download_<YYYY-MM-DDTHHMMSS>.<ext>`.
- **Tests:** `tests/test_protocol_b.py` replays the 2014 capture (1 recording, 2014-08-03
  03:18:48, 20,904 announced, 8,202 received, one warning); the serial emulator's default model
  serves the same data over a real pseudo-terminal (`tests/test_serial_emulator.py`).

---

## 8. Sources

See `CMS50_COMPATIBILITY.md` §7 for the forum/wiki sources behind the PO-250/PO-300 compatibility
question. This document's own sources are OSCAR's `cms50f37_loader.cpp`, the 2014 serial capture
(`archive/capture/cms50f37-2014/`, not in git), and the `SpO2.exe` v3.1.0.1 disassembly
(`archive/bruteforce/smart_device_assistant/`, not in git).
