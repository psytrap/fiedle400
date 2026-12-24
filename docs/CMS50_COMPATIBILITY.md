# 🧭 Contec CMS50 & Pulox Protocol Compatibility

`fiedle400` supports **Pulox PO-400, PO-250, and PO-300** only (`docs/DECISIONS.md` `D-04`). Contec `CMS50*` devices are intentionally refused by model string — OSCAR already covers the CMS50 serial family. Wire specs live in [PROTOCOL.md](PROTOCOL.md) (**Protocol C**) and [PROTOCOL_B.md](PROTOCOL_B.md) (**Protocol B**).

---

## 1. 🔌 Protocol Families (A / B / C)

Canonical naming (`docs/DECISIONS.md` `D-09`):

| | **Protocol A — Legacy CMS50** (OSCAR `cms50_loader`) | **Protocol B — Contec V7.0 / CMS50F v3.7** (OSCAR `cms50f37_loader`, [PROTOCOL_B.md](PROTOCOL_B.md)) | **Protocol C — PO-400 / SpO2 Assistant** ([PROTOCOL.md](PROTOCOL.md)) |
| :--- | :--- | :--- | :--- |
| **Transport** | USB-serial CP210x (`10C4:EA60`) | USB-serial CP210x (`10C4:EA60`) or Bluetooth SPP (`rfcomm`) | USB HID (`28E9:028A`) or USB-serial (`115200 8N1`) |
| **Line settings** | `19200 8O1` | `115200 8N1` | 64-byte HID reports / `115200 8N1` |
| **Framing** | Push stream (`F5 F5` upload, `F6 F6 F6` live); bit-7 sync | 9-byte `7D 81 [op] [arg\|0x80]…` padded `0x80`, **no checksum**; replies have bit-7 clear | `7D 81` or bare, 7-bit args, **mod-128 checksum**; reply headers ≥ `0x80` |
| **Hello / Model** | `F6 F6 F6` / no model query | `A7`, `A2` → `0C 80`; `A8` → `02` (`"50D(A)+"`, `"CMS50F"`) | `A7`, `A2` → `F0 70`; `81 01` → `F1` (`"50F"`) |
| **Download** | Device-initiated push; no session list or clock | `A3`/`A4`/`A5`/`A6` → `0F` (3 samples) or `09` (+PI); `A4` in ½ or ¼ s | `9C`/`9D 04` → `ED 04` (Auto) or `A0`/`A2`/`A3`/`A6`/`A7` (Manual); seconds |
| **Erase** | None | `AE` (never sent by `fiedle400`) | `9D 7F` (Auto) / `A1` (Manual); gated to `28E9:028A` (`D-03`) |

---

## 2. 📊 Compatibility Matrix

| Model | Transport | Protocol | `fiedle400` Status | Notes |
| :--- | :--- | :---: | :--- | :--- |
| **Pulox PO-400** | USB HID (`28E9:028A`) | **C** | **Supported** (read + erase + set-time) | Verified on real hardware (`"50F"`); OSCAR cannot open HID (`QSerialPort` only). |
| **Pulox PO-250** | USB-serial CP210x (`10C4:EA60`) | **B** | **Supported (read-only)** | Verified on real PO-250 (`"50D(A)+"`, clockless, `P130`); matches Contec V7.0 and `kaivol/pulox`. |
| **Pulox PO-300** | USB-serial CP210x (`10C4:EA60`) | **B / C / A** *(unconfirmed)* | **Untested** (pending `P102`) | Rev E PCB uses TI `MSP430F247` (no on-chip USB → serial bridge, not HID). Default `115200 8N1` probes C→B; `serial_port.probe_cp210x_port()` adds read-only `19200 8O1` A check. Some units have Bluetooth SPP (`P108`). |
| **Contec CMS50D+ / E / older F** (`PO-200`) | USB-serial CP210x | **A** | **Unsupported** | Use OSCAR (`cms50_loader`) or SpO2 Review. |
| **Contec CMS50F v3.7 / FW / I / IW / H** | USB-serial / Bluetooth | **B** | **Refused by model name** | Explicitly rejected on `A8` model string `CMS50*` (`D-04`). Use OSCAR (`cms50f37_loader`). |

---

## 3. 🔬 Key Facts & Safety Boundaries

- **B and C are incompatible despite sharing `7D 81` / `A7` / `A2`:** SpO2 Assistant `2.x` spoke Protocol B, while `3.1.0.4` speaks Protocol C only (Smart Device Assistant `3.1.0.1` handles newer Protocol B devices).
- **Never send Protocol B `AA` or `AE` to a PO-400:** On Protocol B `AA` reads the device ID, whereas on Protocol C (`PROTOCOL.md` §2.1) `AA` is listed as `FLASH_CLEAR`; `AE` is Protocol B flash erase.
- **Unverified model mappings:** Community claims like `PO-300 = CMS50E` or `PO-400 = CMS50I` conflict with real hardware (PO-400 is HID `"50F"`, and Pulox shipped multiple PO-300 revisions). Always rely on live `0xF1`/`0xA8` replies, never USB IDs alone.

---

## 4. 📚 Primary Sources

- **OSCAR loaders:** `cms50_loader.cpp`, `cms50f37_loader.cpp`, `serialoximeter.cpp` (`gitlab.com/CrimsonNape/OSCAR-code`)
- **Contec V7.0 spec (Protocol B):** `github.com/vats28/Contec-CMS50EW` (`Communication protocol of pulse oximeter V7.0.pdf`, 2010-07-08; shifted +29 font encoding)
- **PO-250 open-source reference:** `github.com/kaivol/pulox` (Rust V7.0 CLI tested against real PO-250)
- **2014 CMS50F v3.7 wire captures:** SleepyHead bug #207 (`sourceforge.net/p/sleepyhead/bugs/207/`, `COM3_SPo2Assistant.spm` → `tests/fixtures/cms50f37-download.trace.json`)
- **Community & vendor context:** Apnea Board wiki (`Contec_file_import`, `SpO2_software`), `forum-schlafapnoe.de` (PO-300/CMS50EW), `apneaboard.com` (PO-300 Smart Device Assistant), `cpaptalk.com` (CMS50D+/F/I/PO-250), `luke.lol` (CP210x pinout/drivers)
