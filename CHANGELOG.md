# fiedle400: Changelog & Investigation Log

The detailed hardware-investigation history that used to live in
`RELEASE_PLAN.md` §3d. Moved here 2026-10-16 to keep that file focused on
current status and open work; this file is the historical record of how
each finding was discovered, tested, and (mostly) fixed. `RELEASE_PLAN.md`
keeps a short, live summary and points here for the full story.

---

## 0.5.14 (2026-11-07)

PO-250 protocol-B engine review fixes (T-110, patch 0040 / T-105 code review):
- `Cms50F37Engine.close()` now actually closes the serial port (was a no-op).
- `selftest` on a PO-250 no longer fails for having no `A8` model string or no clock query;
  it checks what protocol B actually supports.
- `probe_cms50f37()` no longer requires an `AD` (user count) reply to recognize a device as
  protocol B, so a CMS50I/H that never answers it is still refused by its `A8` model string
  instead of silently falling back to the PO-400 engine.
- `_ask()` drops a reply still arriving from an earlier request before sending the next one
  (capped like the probe's own drain, so a device that streams forever cannot hang it).
- The user index from the `A3` reply is now sent back in `A4`/`A5`/`A6` (was always 0).
- A refused CMS50* device opened with `--device` now has its port closed before the error
  is raised (the autoscan path already did this).
- A missing `A8` model reply is now asked once per connection, not once per call.
- `detect`, `read-time` and `set-time` now refuse protocol B consistently and all exit 1
  (`read-time` used to exit 0).

## 0.5.13 (2026-11-05)

Long-recording pre-flight tests (T-117):
- The 22 test recordings (two 12 h ones and 20 small ones) and the 12 h Manual recording now
  also download through the simulated HID backends, with reports framed as the PO-400's HID
  side can frame them (0xFF fill, packets at random offsets and across reports). The same 22
  recordings download from a simulated PO-250 over USB serial. All of them came through
  complete; no code change was needed.
- These runs are opt-in: `FIEDLE400_PREFLIGHT=1 python3 -m unittest tests.test_preflight_long_t117`
  (release gate G12). Short versions run in the normal suite.
- New tickets: T-118 (record a real long PO-400 download and check the simulator against it),
  T-119 (hardware emulator over Bluetooth and USB HID).

## 0.5.12 (2026-11-05)

Arduino emulator erase (T-116, on psytrap's erase quirk):
- After an erase-all the emulator lists no recordings until the model string is read again,
  so `clear`'s success path can be tested on the Uno and the PC build.
- A single-recording erase gets only `F0 70` and erases nothing, as on the real PO-400 (T-074).
- The Manual erase (`A1`) hides the Manual recording the same way.

## 0.5.11 (2026-11-05)

Transport review fixes (T-114):
- Over USB-serial, a page request whose checksum is 0x00 (one page in 127 of every long
  download, and some Manual requests) was sent short and went unanswered; it now goes out whole.
- Autoscan no longer hangs on a serial port that never stops sending (a GPS or Arduino on the
  same USB chip), and a port that fails while being probed is skipped and closed.
- The PO-250 engine never waits forever for a reply, takes "0 recordings" as an answer, and
  reads the recording's date even when it comes after the time.
- `/dev/serial/by-id/...`, macOS `/dev/tty.*` and `\\.\COM10` are recognised as serial ports.
- On Linux, a second readable PO-400 node is used when the first can't be opened; with none
  readable, a USB-serial model is tried before the permission message.
- With `--device` on the `hid` backend, `info` shows the chosen device's USB details, not the
  first one found.
- A model string whose first part was lost is no longer doubled ("3.73.7").

Export, viewer and recording review fixes (T-115):
- The viewer page no longer stays blank for recordings longer than about 35 hours (its min/max
  statistics threw an error past 125,000 values).
- Sessions picked as "3,1" are joined oldest first, and the .SpO2 writer warns when records run
  backwards in time instead of silently shifting them.
- Filler seconds after a break over 12 h carry their real time in the viewer.
- A CSV saved by Excel ("CSV UTF-8") opens; a value such as "97.0" or NaN no longer breaks the
  .SpO2 export.
- A failed export leaves the old file as it was instead of an empty one, and a bad format makes
  no folders.

Tickets: T-116 (emulator erase), T-074 back to open (single-recording erase investigation).

## 0.5.10 (2026-11-05)

CLI review fixes (T-111):
- `-d`, `-b` and `-v` before the command now reach it. `fiedle400 -d /dev/hidraw3 clear -y`
  used to ignore `-d` and erase the first device found.
- The wizard's erase offer keeps its `[Y/n]` default, but after a download of only some
  recordings, or one with warnings, it first says what the erase would lose (the device only
  erases all recordings at once).
- Erase is refused when the device's USB ID cannot be read (the guard used to allow it).
- The wizard saves into the working directory (`FIEDLE400_WORKDIR`, then the stored setting),
  not the current directory; a typed relative name goes there too.
- `set-time` reports success only when the device answers with its `F3` clock-set reply, and
  exits 1 otherwise or after Ctrl+C. Before, any report counted, and Ctrl+C still printed
  success. Not yet checked on a real PO-400 (fiedle400's `0x83` layout differs from the
  vendor's, PROTOCOL.md §3.3).
- Ctrl+C during `download` or a wizard download keeps the sessions already finished and saves
  them (exit 1, no erase offer) instead of dropping everything.
- The temporary viewer page is deleted 5 s after the browser starts instead of 2 s, so a
  browser that starts cold still finds it.
- The wizard follows the format of the file actually written (a typed `.csv` name is not
  opened in the browser).
- Browser lookup: Windows `%L` and `-url=%1` style commands get the file (a command without a
  placeholder gets it appended); Linux `Exec=` lines are split with shell quoting, so a quoted
  path with spaces works.
- `read-time` exits 1 after Ctrl+C, like the other commands.
- The wizard uses the engine's own handshake, connects and reads the device once, and reads
  the session index again only after an erase. The seven device commands share one connect
  helper.

Download engine review fixes (T-112):
- Recordings longer than 16383 s (4 h 33 min) are read past that point with a third offset
  byte instead of wrapping to the start, which used to append a copy of the beginning. The
  byte has never been seen on the wire, so such a download adds a warning to check the end of
  the recording.
- Steady readings (no change between seconds) decode as a full frame again instead of one
  empty second, which shifted every later timestamp (T-113 #2, found by the new long test).
- Manual-mode frames that straddle two reads (common over serial) are no longer lost.
- A page reply longer than 2 s is read to its end, not cut off into the next series.
- An unplugged device is reported as a disconnect (one line, exit 1) instead of a fake
  60-record session.
- Single-recording erase is checked by user, start and length; the late serial-number reply,
  stale Manual repeats, buffer overflow (now a warning) and the stream drain are fixed, and
  every command shows up in the HID dump.
- New long-recording tests, checked second by second: two consecutive 12 h Auto recordings
  plus 20 small ones, and one 12 h Manual recording with the finger out for an hour towards
  the end. The serial emulator serves the same data (sketches `serial-emulator-po300-long` and
  `serial-emulator-po300-long-manual`), and release gate G12 adds the mock, the Uno and a real
  recording longer than 4 h 33 min.

Frame detector and decoder review fixes (T-113):
- The detector uses the one shared delta decoder instead of its own copy, numbers sequences with
  both bytes (no false gaps past frame 127), counts gaps between reads, and gives each stored
  sample its own second.
- An empty info or geometry reply no longer crashes the detector or swallows the next frame.
- A stored frame with a bad checksum gives no samples (it used to come back as SpO2 95,
  pulse 60), and a 0x00 checksum byte is no longer always accepted.
- The model reply is read without its checksum byte, zero bytes inside a serial number are
  kept, the old block-read command uses 7-bit fields, and the Manual-mode frame splitter resyncs
  one byte at a time after a bad frame.

## 0.5.9 (2026-11-04)

- **PO-250 download in protocol B (T-105), untested on a real PO-250.** A serial port that does
  not answer the PO-400's commands is now asked in protocol B (`A7`, `A2`, `AD`, `A8`, all
  read-only). If it answers there and does not name itself CMS50…, it is used as a PO-250 for
  `info`, `sessions` and `download` (new `fiedle400/engine/cms50f37.py`, picked by
  `serial_engine.make_engine`). CMS50F v3.7, CMS50I and CMS50H devices are still refused, now
  by name. Erase, the clock and live mode are refused on the PO-250 and never sent.
- Replay tests from the 2014 protocol-B capture (`tests/test_protocol_b.py`).
- **Serial emulator:** the default model (no jumper) is now the PO-250 in protocol B, replaying
  the capture's download; PO-300 moved to D6, PO-400 is D7, a CMS50F (refused) is D8.
- `drafts/` removed: its T-105 draft is now the engine.

## 0.5.8 (2026-11-02)

- **T-049:** `actions/checkout` and `actions/setup-python` bumped to `@v5`/`@v6` in both
  workflows -- confirmed via the real Actions run annotations (not the step logs) that these
  two, and only these two, still trigger the Node 20 deprecation warning; both majors declare
  `using: node24` directly in their `action.yml`. `upload-artifact`/`download-artifact@v4` and
  `action-gh-release@v2` were not named in the warning, left alone per the ticket's own caution
  against bumping blind.

## 0.5.7 (2026-11-02)

- **Minimum Linux: Ubuntu 22.04 LTS** (psytrap). The Linux release binary is now built on
  `ubuntu-22.04` instead of `ubuntu-latest` (T-049): a PyInstaller binary needs at least the
  glibc it was built on, and `ubuntu-latest` moved to 26 on 2026-10-19 (it was 24.04 before,
  so earlier binaries most likely did not start on 22.04). New CI job `linux-oldest-lts` runs
  the packaged asset in a clean `ubuntu:22.04` container (T-050).
- **macOS:** new CI job `quarantine-macos` marks the packaged binary quarantined like a browser
  download and checks that the new README steps (`chmod +x`, `xattr -d com.apple.quarantine`)
  make it run (T-049). The release notes name the same steps.
- **Windows installer:** English only (T-065). New CI step installs the latest published release,
  upgrades it with this build's installer, checks version, files, shortcuts, context-menu keys
  and that the user's files survive, then uninstalls and checks nothing is left (T-097).
- **T-043:** new `.agents/rules/coding-conventions.md` (readable names; where short names
  are still fine), linked from `AGENTS.md`. **T-106:** every identifier in `fiedle400/` renamed to
  follow it (locals, parameters, attributes, fields, functions, constants; e.g. `sess_info` ->
  `session_info`, `calc_checksum_7bit` -> `calculate_checksum_7bit`,
  `SessionInfo.duration_sec` -> `stored_duration_seconds`), and the same in `tests/` and the
  viewer's JavaScript and HTML element ids. No behaviour change; CLI flags are unchanged.
- **CSV/JSON export column renamed: `seq` -> `sequence`.** A script that reads fiedle400's CSV or
  JSON by column name needs the new name. The `.SpO2` file and the viewer are unchanged in use;
  the viewer's embedded analysis keys are spelled out too (`from_pct` -> `from_percent`,
  `index_per_hr` -> `index_per_hour`, `artifact_pct` -> `artifact_percent`,
  `avg_low_spo2` -> `average_low_spo2`, `time_below_criteria_s` -> `time_below_criteria_seconds`,
  `avg_event_duration_s` -> `average_event_duration_seconds`, `params` -> `parameters`).
  Checked in a browser: no script errors, and the same statistics, tooltip and zoom as before.
- None of the new CI checks has run yet; the next tag or manual run of `build-release.yml` is
  their first run.

## 0.5.6 (2026-10-29)

- **T-105** (detection only, hold on the download engine unchanged): the serial probe
  (`serial_port.py::probe_any`) now falls back to a protocol-B (CMS50F v3.7 / CMS50I / CMS50H)
  hello + model query (`A7 A2 A8`) when a candidate does not answer like a PO-x00 device.
  `SerialBackend.connect()` refuses a device that answers in protocol B by name, instead of
  silently skipping it or (worse) sending it protocol-C commands -- the two protocols share only
  the `7D 81` sync prefix and the `A7`/`A2` opcodes; protocol B's `AA` is the PO-400's
  `FLASH_CLEAR`, so guessing wrong is not safe. No download engine: `AE` (erase) has no code path.
- New `fiedle400/protocol/cms50f37.py`: protocol-B frame building/splitting (`Frame` dataclass,
  `build_command`, `split_frames`, `model_from_frames`) and opcode constants, detection-only.
- New `PROTOCOL_B.md`: byte-level reference for protocol B, parallel to `PROTOCOL.md`. Includes a
  code-level finding from reverse-engineering `SpO2.exe` v3.1.0.1 (bundled in the "Smart Device
  Assistant" installer, `archive/bruteforce/smart_device_assistant/`, not in git): a second,
  distinct send-helper function sends exactly protocol B's opcode range, firing `A7 A2 A0 B0 AC
  B3` in the same order as a 2014 wire capture of a real CMS50F -- the likely explanation for why
  a real PO-300 owner's unit was only detected by Smart Device Assistant, not SpO2 Assistant
  (`CMS50_COMPATIBILITY.md` finding 6). One byte-level discrepancy (a `7D 80` vs. the documented
  `7D 81` prefix) is flagged as open, not asserted as fact.
- `CMS50_COMPATIBILITY.md`: PO-250/PO-300's protocol softened from "most likely C" to
  contested/unconfirmed (findings 6-8), based on two directly-fetched, conflicting forum owner
  reports and a correction to a commonly-cited (but unstated) PO-300=CMS50E model mapping.
- Tests: `tests/test_serial_port.py` gains a scripted protocol-B fake port and 4 tests covering
  explicit-device refusal, auto-scan refusal and auto-scan preference for a real protocol-C
  candidate over a protocol-B one.

## 0.5.5 (2026-10-29)

- **T-103** (docs): `PROTOCOL.md` §6 gains wire evidence for the CMS50F (`cms50f37`) protocol from
  two 2014 serial captures posted in SleepyHead bug #207; §6.4 rewritten. The captures and a small
  decoder are in `archive/capture/cms50f37-2014/` (not in git).
- **T-103/T-105** (docs): the CMS50 material moves from `PROTOCOL.md` §6 to its own
  `CMS50_COMPATIBILITY.md`, with a byte map of the capture's protocol-B download. Scope: fiedle400
  supports the PO-400, PO-250 and PO-300 only; CMS50 protocol-B support is on hold (T-105).

## 0.5.4 (2026-10-29)

- **First real-hardware run of the serial emulator** (a genuine Arduino Uno, not just the PC
  pseudo-terminal build): `info`, `sessions` (214 records) and `download -f csv` (214/214,
  0 sequence gaps) all correct over USB-serial. `clear` correctly refused.
- **Bug found this way, fixed**: `engine/device.py`'s `0x81`->`0xF1` handler read 9 bytes of
  the model descriptor (`fw_report[1:10]`) instead of 8 (`fw_report[1:9]`), leaking the
  checksum byte into `info`'s displayed model whenever it happens to be alphanumeric --
  invisible with the real PO-400's `"50F"` (checksum filters out as non-alnum) but not with
  `"EMU-300"` (checksum `0x38`/`'8'`, alphanumeric). Regression test added.
- `hardware/serial-emulator`: `DEFAULT_MODEL` (no jumper) changed from `EMU_PO400` to
  `EMU_PO300` (psytrap's test setup); PO-400 is no longer reachable by jumper (it was only
  ever the "neither jumper" default) -- needs a recompile (`DEFAULT_MODEL` or
  `MODEL_STRING_OVERRIDE`) to get back.

## 0.5.3 (2026-10-29)

- Review of the T-101 serial transport and the T-104 HID changes (still untested on real
  hardware): fixes partial writes on Linux/macOS, 64-bit handles in the Windows COM code,
  unplugged COM ports listed from the registry, a possible hang in the probe on a device that
  keeps sending, and the hidapi open without a path using only the PO-400's USB ID.
- **T-103** (docs): `PROTOCOL.md` §6 adds a CMS50-family compatibility matrix; §5 corrected again:
  OSCAR's CMS50F (`cms50f37`) protocol is not the PO-400 protocol. README says the CMS50D+/E/F/I
  are not supported. T-103 closed: the SpO2 Review installer is unavailable (dead link), so it
  was not analysed.
- `hardware/serial-emulator`: Arduino Uno sketch that emulates a USB-serial PO-x00 (PO-400 /
  PO-300 / PO-250 placeholders, fault jumpers) for testing the serial backend on real hardware;
  also runs on a PC pseudo-terminal in the tests.

## 0.5.2 (2026-10-29)

- **T-101** done, **new**: a `serial` backend for Contec oximeters that connect as a USB-serial
  port (`fiedle400/serial_port.py`, standard library only: termios on Linux/macOS, the Win32 COM
  API via ctypes on Windows; 115200 baud, as SpO2 Assistant uses). `sessions`, `download` and the
  wizard run on it unchanged. It is picked with `-b serial`, by a serial `--device` path, or
  automatically when no HID device is found but a serial one is. **Untested on real hardware**
  (only against a simulated serial device replaying the PO-400 trace); an owner's run is T-102.
- **T-104** done: the device search also takes SpO2 Assistant's second HID ID `0483:5751` and its
  serial IDs; `info` and the wizard show a "Detected Model" line taken from the device's own model
  string (`50F` = PO-400), with transport and USB ID. An untested model is shown with its raw
  string and a request to send the `info` output to the project.
- Serial ports (and the generic HID ID `0483:5751`) are **probed before use**: fiedle400 sends the
  unlock and the model query `info` starts with and only uses a port that answers with a valid
  model frame within 0.3 s, so ESP32/Arduino boards or STM32 adapters on the same USB IDs are
  skipped. With several answering ports the first is used and the others named.
- `clear` and the wizard's erase are now refused for anything but the PO-400's USB ID
  `28E9:028A`: other models are download-only.
- `PROTOCOL.md` §5 corrected: OSCAR's `7D 81` framing is the same opcode set with the prefix
  `fiedle400` already sends, not a different protocol.

## 0.5.1 (2026-10-29)

- **T-061** refocused on downloading stored recordings from the PO-250/PO-300 (psytrap: "download
  recording from device is the task"; no live mode) and split into T-101 to T-104 (tickets and docs
  only, no code change). T-099 (reading other software's files) dropped.
- **T-098** done: the PO-250 ships with SpO2 Assistant; the PO-300 has the PO-400's Auto and
  Manual storage modes, so both most likely speak the PO-400's protocol.
- **T-100** done, `PROTOCOL.md` §5: `SpO2.exe` sends the same command frames over HID and
  USB-serial (115200 baud), picks devices by USB ID only and reads the model from the device.
- **T-104** new: detect PO-250/PO-300/PO-400 in the wizard and `info`.

## 0.4.41 (2026-10-21)

- **T-075** done, **behaviour change**: the `0xEC` sample count is seconds, one stored value per
  second, not 2 Hz. Every nibble of a stored frame is one sample; the decoder no longer averages
  pairs. `sessions`, downloads and every export now have twice the records of 0.4.40 and the real
  duration. Up to 0.4.40 (T3 below, patch 0013) durations were halved and each exported value was
  the mean of two seconds. Evidence: SpO2 Assistant's own file of the `bum400.pcapng` recording
  has 9705 records for a 9705 header, identical SpO2 values to the new decode, then the gap to the
  next recording; recordings start 13-18 s after start + count seconds; psytrap's 60 s
  recordings report 59. Earlier "matches" in SpO2 Assistant opened files `fiedle400` wrote, so they
  could not show it. Manual mode was not affected. PROTOCOL.md §1, §3.2, §3.5.
- **T-074**: on a real PO-400, `9D 7F 02 [user] [entry]` (erase one recording) gets the generic
  `F0 70` ack and erases nothing. `clear -s N` now stops after that first step and says the device
  did not accept erasing a single recording (`clear` without `-s` erases all). Static analysis
  in the ticket; PROTOCOL.md §3.13.
- **T1 confirmed fixed** (real-hardware release testing, not a code change): the probe-out
  sentinel decode (SpO2 127 / pulse 255) fired for the first time ever on real hardware, twice,
  during this cycle's Manual-mode release testing -- 76/146 and 55/161 records, each in clean
  contiguous blocks matching real finger-on/off behavior, not scattered noise. psytrap
  cross-checked the gap sizes against the real SpO2 Assistant on the same recording and they
  match exactly, confirming the decode agrees with the vendor's own software rather than
  over-detecting. Also resolves the "device may stop recording on probe-out" hypothesis: it
  doesn't, both recordings kept going straight through. RELEASE_PLAN.md §3d.

## 0.4.40 (2026-10-21)

- **T-072** (still deferred): `clear` now sends `A1 00` then `A1 01` for a Manual-mode
  recording (SpO2.exe's own, unconfirmed static-analysis byte layout), never `A1 04` -- Manual
  mode has no known way to read the third-series flag. Verified by re-listing afterwards, same
  as the Auto-mode `9D 7F` path; not yet tried against a real device holding a Manual-mode
  recording. `fiedle400/protocol/manual.py` (`delete_step`, `parse_delete_reply`),
  `fiedle400/engine/device.py` (`_clear_manual`, `_manual_delete_step`). Tests:
  `tests/test_clear.py::TestClearManual`.

## 0.4.39 (2026-10-21)

- **T-072** (still deferred): SpO2.exe erases a Manual-mode recording with `A1 00`, then `A1 01`
  and `A1 04` after `D1` replies; never captured, `fiedle400` does not send it. `clear` skips
  Manual recordings (no `9D 7F` is sent). PROTOCOL.md §3.14 G, §3.13.

## 0.4.38 (2026-10-21)

- **T-066** done: `0xEC` byte 1 bits 0..3 = 1 means the recording has a third data series
  (type `0x03`, probably perfusion index), which SpO2 Assistant reads after SpO2 and pulse.
  0 in all 11 recorded headers; `fiedle400` keeps reading SpO2 and pulse. PROTOCOL.md 3.2, 3.5, 3.9.
- `clear -s N` now sends SpO2 Assistant's whole delete-one sequence, `9D 7F 02` (pulse) then
  `9D 7F 01` (SpO2), each after the device's erase reply; before, it sent only the first. The
  erase reply `ED 7F … [status]` is decoded (PROTOCOL.md 3.13 said there was none).

## 0.4.29 (2026-10-21)

- **T-040** (deferred): psytrap decided the wizard's erase default stays `[Y/n]` (default yes),
  and the planned GUI follows it. Removed from the open questions in `tickets/INDEX.md`.
- **T-038** done: psytrap decided `fiedle400` never erases after a download (SpO2 Assistant does
  by default); erasing stays a step the user confirms. Noted in PROTOCOL.md §3.13.
- **T-037** done, `clear` changed: it now erases with SpO2 Assistant's own commands,
  `9D 7F 7F 7F 7F` for all and `9D 7F 02 <user> <entry>` for one (`clear -s N`), instead of
  `0xAA`/`0xAB`/`0xAC`, which the vendor never sends. It lists the recordings afterwards and says
  whether they are gone; `clear` exits 1 if not. The wizard's erase reports the same.
- **T-041** deferred; the second-user question moved into it.
- `tickets/INDEX.md`: the commit-message question is dropped (psytrap: no additions to commit
  messages).
- `tickets/INDEX.md`: new "Before next beta release" group (proposed list, psytrap to confirm).

---

## 0.4.28 (2026-10-20)

- **T-042:** Manual-mode recordings. A PO-400 in Manual recording mode keeps one recording
  that the Auto commands cannot see; `sessions`, `download` and the wizard now list and read it
  ("(Manual mode)"), with the same commands SpO2 Assistant sends (`A0`, `A3`, `A7`, `A2`; never
  an erase). The header query is only sent when the Auto list is empty. The decoder follows
  `SpO2.exe`'s: 27 one-second samples per subframe, nibble `0xF` an invalid sample, the sample
  count at `D0` bytes 10..12. Tested against psytrap's capture
  (`tests/fixtures/manual-download.trace.json`); not yet run on a device.
- **T-033:** evaluation of a tkinter wizard (no behaviour change). Recommendation in the ticket:
  a tkinter-free controller (`wizard.py`) tested as today, a thin `ttk` front-end with smoke
  tests that skip without a display (`xvfb-run` on Ubuntu CI), and the terminal wizard kept as
  the fallback. `scripts/wizard_gui_mockup.py` is a clickable mockup of the proposed screens
  (`tests/test_wizard_gui_mockup.py`).
- **T-040** (new, deferred): implement it, after psytrap picks from the mockup.
- `tickets/INDEX.md` lists deferred tickets in a separate "Backlog (deferred)" table.
- `tickets/INDEX.md` gets an "Open questions" section: what waits on psytrap or a local check,
  each linked to its source.
- PROTOCOL.md §3.14 (Manual mode) checked against psytrap's capture
  `archive/capture/bum400_20261015_194301.pcap`: the exchange is written out, the framing (three
  subframes per report) and the header example are confirmed, and the old "decoded reference
  capture" table, which matches nothing in that capture, is replaced. A manual download sends no
  erase.
- **T-039:** "User" vs "session" worked out from `SpO2.exe` (no code change). `0xEC` byte 2 is the
  user and byte 3 the entry within that user, so a recording is named by both, as the `0x9D`
  request already sends them. Bit 6 of byte 1 marks the last header, and `9C 01` is a constant
  "next header", not a user selector. The "Total Segments" name came from a wrong disassembly
  citation. PROTOCOL.md §3.2 and §3.5 are corrected.
- **T-037 / T-038 findings** (both stay open; no behaviour change): SpO2 Assistant's erase is
  `9D 7F 7F 7F 7F 00 00 19` ("Delete All", and the auto-delete after saving, which the setting
  `bAutoDeleteSegmentSaveData` turns on by default) and `9D 7F 02 <user> <entry>` ("Delete" for one
  recording). `0x91`..`0x96` are a download family answered by `0xE1`..`0xE6`, and `0xAA` is never
  sent, so neither is an erase. All vendor captures that download end with the erase-all, and
  each next capture starts again at entry 1, which confirms it. `fiedle400
  clear` and the wizard's erase send other bytes and may not erase anything. PROTOCOL.md §3.5,
  §3.9 and §3.13 are rewritten, and the `hwsim` fake treats any `9D 7F` as destructive.
- **T-041** (new): key recordings by user and entry. A pdb run with two users showed the
  second replacing the first; the captures show up to four entries, always for user 1.

---

## 0.4.27 (2026-10-20)

The rest of the 0.4.26 work: the 0028 that was applied was an earlier draft, without the
T-030 and T-036 changes below.

- **T-030:** the viewer shows pulse-rate events: amber bands on the heart-rate series, a "Pulse-rate
  events" statistics group (count, index and adjusted index, average duration) and live
  "Pulse-rate event" inputs (2-20 bpm, 1-180 s, defaults 6 bpm / 8 s) recomputed in the page.
  `desat.summarize_pulse`; the JS port is covered by the parity test. The decoded algorithm is not yet
  checked in the real SpO2 Assistant (T-035, now deferred).
- **T-036:** `SPO2_ASSISTANT_CHECKS.md`, a reusable procedure for confirming a decoded algorithm in
  the real SpO2 Assistant, and `scripts/check_spo2_assistant_report.py`, which compares a report XML
  with a probe's `expected.json`. Not exercised in the cloud; running a check is local.

---

## 0.4.26 (2026-10-20)

**Breaking CLI change (T-012, psytrap's decision):** `fiedle400 download` now writes the
self-contained HTML viewer page by default, and **no `.spo2` is written unless asked for**.
`-f spo2|csv|json` (or an `-o` name with that extension) still gives the old files; the
wizard's format menu is now `[1] html (default) [2] spo2 [3] csv [4] json`, and after saving
an html page it asks "Open it in your browser now? [y/N]" (default no). Non-interactive
`download` never opens a browser. Scripts that relied on the `.spo2` default must pass `-f spo2`.

- **T-013:** new `fiedle400 view [FILE]` shows an existing `.spo2`/`.csv`/`.json` recording in
  the viewer (temporary page, no file left behind; `--convert [-o OUT]` writes `<recording>.html`
  instead). The readers moved from `plot.py` to the stdlib-only `recording.py`.
- **T-006:** `fiedle400 plot`, `plot.py`, `plot_session` and the `fiedle400[plot]` extra are
  removed; matplotlib is no longer bundled or installed in CI (expected binary saving: about 35 MB,
  RELEASE_PLAN B1b). The viewer has no 95/90 % and 60/100 bpm reference lines; it has a print
  button instead of the PNG.
- **T-027:** `tests/test_desat_js_parity.py` runs the viewer's JS detector under Node and compares
  it with `desat.py` (skipped without `node`). It found real drift: the JS rounded with
  `Math.round` (half-up, inexact `v * 100`) where Python's `round` goes to the even digit on exact
  ties, so values such as an average event duration of 10.25 s showed as 10.3 instead of 10.2.
  The JS now rounds exactly like Python.
- **T-031:** Basal SpO2's rule decoded from `SpO2.exe` (`0x54ced1`-`0x54d059`): the mean of the
  valid samples outside every event's fall, which is what `desat.py` already computed. The
  viewer drops the "(estimate)" label; when nothing is left outside events the value is now
  n/a instead of the mean of all samples. SPO2_FORMAT.md §7.1.
- **T-029:** pulse-rate events decoded: SpO2 Assistant runs the same detector on the pulse rate
  (6 bpm / 8 s, range 0..254), so only falls count. `desat.detect_pulse_events`; not shown in
  the viewer yet (T-030). SPO2_FORMAT.md §7.3.
- **T-035** (Local, new): `scripts/make_pulse_basal_probe.py` writes a probe recording to check
  both decodes in the real SpO2 Assistant.

---

## Findings T1-T8 (hardware investigation log)

Found while building the simulated-hardware tests (`tests/hwsim.py`,
`tests/test_hwsim_linux.py`, `tests/test_hwsim_realtrace.py`). Each is
pinned by an `expectedFailure` test that starts passing, and is reported as
an unexpected success, when the defect is fixed. T1-T5 were first
reproduced against the vendor-tool capture
`analysis/bum400_20260906_100516.pcap`; `tests/fixtures/cli-exchange.trace.json`
is the CLI's own traffic with the real device (Windows 8.1, hid backend,
214-sample session, recorded 2026-10-15) and confirms or extends them as
noted per row. T6 and T7 come from that recording.

**DONE (psytrap, 2026-10-15):** a real ~15.5 minute session (937 records,
session 3, recorded same day) settled this. `fiedle400 download` gave
937/937 records, 0 sequence gaps, matching the header exactly; the exported
CSV has 0 duplicate timestamps and a uniform 1.00s gap end to end across the
whole span -- no T6-style overlap or repetition anywhere, crossing roughly
4-5 window-boundary transitions (937 raw samples over a ~214-per-window
capacity). T6's fix holds on real multi-window data, not just the simulator.
Plotted and sent to psytrap for the G7 visual check alongside a second,
shorter real session (92 records) recorded the same day.

Still not settled by either recording: neither contains a finger-out moment
(both report `flags=ok` throughout), so T1's sentinel path (SpO2 127 / pulse
255) remains untested against real hardware -- synthetic frames only.

**Update (psytrap, 2026-10-15), unconfirmed:** deliberately pulled the probe
off mid-recording to test this. psytrap's hypothesis: the device's own
recording stops (rather than continuing and writing probe-out-flagged
samples) when the finger comes off. Not yet verified technically -- if true,
T1's sentinel path may be effectively unreachable via the storage path on
this firmware regardless of the decoder fix.

**Status: T1 to T7 are fixed in patch 0013** (the tests that pinned them now
assert the correct behaviour) and verified on the real device (Windows 8.1
laptop, `0.1.11`), not just the simulator: `sessions`/`download` show
107/107 records in 1m 47s with 0 sequence gaps (was 214 padded records,
4m 03s), `info` shows `Device Model Descriptor: 50F` and honest "not
reported by the device" for the rest, exactly as predicted before the run.
The Next step column keeps the original proposals; each row ends with what
was done. T8 (below) was found during that same verification pass -- the
fix itself is confirmed correct; T8 is a separate, pre-existing backend
quirk it happened to surface.

| # | Finding | Evidence | Next step |
|:--|:---|:---|:---|
| **T1 Status flags read from the MSB mask byte** | `engine/detector.py` takes `flags = chunk[7]` of every 30-byte `0xED` frame, but PROTOCOL.md 3.5 defines byte 7 as the third MSB mask (`m2`), not a status field. Whenever a data byte in positions 22..28 has bit 7 set (every `0xF_` baseline escape does), `m2` is non-zero and the frame is reported as `searching`/`low-perfusion`. `engine/device.py` then stores those samples as `None`. | In the capture the last frame of each page (seq 5, `m2` = `0x60`) decodes as `searching,low-perfusion`; a download keeps 103 of 122 records and blanks the last 19. The other frames decode as `ok`. | **Confirmed on the real device** (`test_the_last_frame_of_a_window_is_read_as_probe_out_today`, `test_no_samples_are_lost_at_the_end_of_a_window`): each reply ends with a short filler frame (seq 5, 8 raw values) whose mask bytes are `0x7f`; byte 7 = `0x7f` reads as `probe-out,searching,low-perfusion`, so its 4 averaged pairs are not decoded (103 of 107 per reply, no `None` samples because the frame is skipped, not blanked). The CLI's "103/214 records" at the halfway checkpoint is this plus T6. **Unblocked (psytrap, 2026-10-15): proceed, flagged for double-checking rather than gated.** Byte 7 is `m2` (§3.5), not a status field, and the storage stream's own documented finger-out signal is different: a sentinel in the decoded value itself (`analysis/bum400_20260906_100516.md` §4 -- SpO2 out of range -> `0x7F`/127, pulse out of range -> `0xFF`/255), not a flag byte. Stop deriving probe-out from byte 7 for `0xED` frames; use the documented sentinel values instead. Re-verify against the 5-10 minute recording (TODO above) once it exists, and against the real serial-stream devices if any are available -- this device only exercises the storage path. **FIXED in patch 0013:** Both frames and flags: `engine/detector.py` no longer takes status flags from byte 7 of `0xED` series frames; a reply's short final frame (ends with the `0xFF 0xFF` terminator) is decoded like any other; out-of-range values (SpO2 127, pulse 255) mark the second as a finger-out record (`flags` = `probe-out`, SpO2 and pulse empty). Legacy single-sample frames keep their flag handling. **Flagged for double-checking (psytrap):** re-verify against the 5-10 minute recording and a real serial-stream device. |
| **T2 Silent device counts as a successful download** | With every reply dropped, `download` prints "No active session table returned; defaulting to downloading Session #1", saves an empty file and exits 0. | `test_device_that_never_answers_is_not_reported_as_a_successful_download` | Exit non-zero (and write no file) when no session answered or zero records came back. **FIXED in patch 0013:** `download` prints "No recording data was received from the device, so nothing was saved" and exits 1 without writing a file. |
| **T3** ❌ **reversed in 0.4.41 (T-075): the count is seconds, the original reading was right** -- Session length is shown about twice too long | The header count (243) is raw 2 Hz values (`analysis/bum400_20260906_100516.md` section 5: 243 values = 122 s) and an independent decompression gives 243 values per series. `SessionInfo` treats it as seconds, so `sessions` shows 4m 03s for a 122 s recording and the engine never reaches its record target (it asks for page 1 and retries). PROTOCOL.md 3.2 and 1 also said "seconds" -- that mislabel is now fixed. **Mechanism confirmed by psytrap (2026-10-15):** the device genuinely takes two independent raw half-second readings per second -- not duplicates -- and the firmware/decoder average them into one physiological 1 Hz value. That is why the raw header count is exactly double the real duration: it counts the two half-second readings separately, before they are merged. Not a decode bug, a label bug -- the merge-by-averaging the decoder already does (`detector.py`: `round((v1+v2)/2.0)`) is correct and matches `analysis/bum400_20260906_100516.md` section 5's own description of the firmware behaviour. | `test_header_count_is_in_raw_2hz_samples_so_duration_is_about_two_minutes` (pcap, 243 -> 122 s), `test_header_count_is_in_raw_2hz_samples_so_duration_is_107_seconds` (real, 214 -> 107 s) | Treat the header value as 2 Hz samples (duration = count // 2) in `SessionInfo`/the engine's record-count target. PROTOCOL.md §1 and §3.2 are fixed; §3.5.3 now states the confirmed merge mechanism. No decoder change needed -- the averaging was already correct, only the field's label and the duration/count math around it were wrong. **FIXED in patch 0013:** `parse_session_index_table` reads the 0xEC count as raw samples: `SessionInfo.raw_samples` = count, `record_count` = `duration_sec` = `(count + 1) // 2` (an odd count keeps its last reading: 243 -> 122, matching the 122 records decoded from the capture). Decoder unchanged. |
| **T4 `info` prints made-up values** | When the device does not answer, `command_info` still prints firmware "v2.0", serial "50F", user "user" and geometry "112 Bytes Sub-chunk Payload" from hard-coded fallbacks, indistinguishable from real readings. | `test_info_does_not_print_made_up_values_when_the_device_is_silent` | Print "not reported" instead of the fallbacks. **Real device:** it answers `0xAD` and `0x9E` with a bare `f0 70` ACK, so there is no firmware version, serial number or geometry to read; `info` shows hard-coded values for them. Worse, the `0xF1` reply to `0x81` is the hardware model descriptor (`50F`, PROTOCOL.md) and `parse_serial` prints it as "Serial Number" (`test_model_descriptor_is_not_labelled_serial_number`); the firmware line is the fallback `v2.0 (CMS-60D/PO-400 v2)` (`test_firmware_line_is_not_a_hard_coded_fallback`); the code ignores the `0xF1` reply because it checks `report[0] == 0x81`. PROTOCOL.md lists `80 00` -> `0xCF` as the firmware query, which the CLI never sends: `record_exchange.py --probe-firmware` records it. **FIXED in patch 0013:** `info` prints "not reported by the device" for firmware, serial, user profile and geometry when the device did not give them. The 0xF1 reply to `0x81` is shown as `Device Model Descriptor` (`50F`). (Correction to the first write-up: `parse_serial` was not involved; `50F` in the Serial Number line was the CLI's hard-coded fallback and only happened to equal the real descriptor.) The probe recording shows `80 00` is also answered with a bare ACK, so the device reports no firmware version at all. |
| **T5 Storage-frame checksum is never verified** | Every real `0xED` frame in the capture carries a correct 7-bit checksum, but the detector decodes frames with a wrong one. A corrupted frame silently yields wrong samples. | `test_frame_with_a_bad_checksum_is_rejected` | Drop (and count) frames whose checksum fails. Safe on the capture: all 12 frames pass. **FIXED in patch 0013:** The detector drops a series frame whose 7-bit checksum is wrong (event `CORRUPT_FRAME`); `download` then warns with the count. Samples after a dropped frame may be misaligned between the SpO2 and pulse series, so the warning tells the user to download again. |
| **T6 The page number is a sample offset, so downloads repeat the session** | A `9D 04` read's "page" argument is the offset, in raw samples, where the reply starts: offsets 0, 1, 2 return the same 214-sample session starting 0, 1, 2 samples in (214, 213, 212 values; reply k equals reply 0 from sample k, both series, verified). The engine treats it as the next page, so for a 107-record session (header 214) it asks for windows 0, 1 and 2 and exports 214 records: records 0..102 from window 0, 103..205 from window 1 (shifted by one raw sample, so the averaged pairs differ slightly), 206..213 from window 2. Anything after the first record is a repeat of the same minutes. | `test_download_today_returns_214_records_that_repeat_the_session_three_times_over` (characterisation), `test_each_sample_of_the_session_is_exported_once`, `test_the_page_number_is_a_sample_offset_each_reply_is_the_session_shifted_by_that_many_samples` | Unknown: what one reply holds at most (the recorded reply is the whole 214-sample session in 6 frames), the offset unit for longer sessions, and what the device sends past the end. Needs a longer recording and `record_exchange.py --probe-offsets` (read-only). Fix after T3: stop at the true record count and request the next window at offset = samples received. **FIXED in patch 0013:** The engine requests the next reply at offset `2 * records_so_far` (not page 1, 2, ...) and stops on a reply that adds no record. One reply covers the whole 214-sample session, so a download is now one window (7 commands plus ack). `tests/fixtures/probe.trace.json`: offset == stored samples gives an end marker, beyond it silence. **Confirmed on real multi-window data (psytrap, 2026-10-15):** a 937-record (~15.5 min) session downloaded as 937/937 records, 0 sequence gaps, 0 duplicate timestamps, uniform 1.00s spacing throughout -- across roughly 4-5 window-boundary transitions. |
| **T7 Storage geometry is the ACK byte** | The device answers `9E 40 04` with `f0 70`. `parse_storage_architecture_response` accepts `0xF0` and reads byte 1 (`0x70` = 112) as a chunk size, so `info` prints "112 Bytes Sub-chunk Payload", which is the ACK's status byte, not a geometry. | `test_geometry_is_not_derived_from_the_ack_byte` | Accept only `0x9E`/`0x9F`/`0xEF` replies; print "not reported" otherwise. **FIXED in patch 0013:** `parse_storage_architecture_response` accepts only `0x9E`/`0x9F` replies, no longer the `0xF0` ACK. |
| **T8 Linux `hid` backend's unlock/query gets no useful reply** *(open, found 2026-10-15, after patch 0013)* | On this Linux machine, `--backend hid` connects fine, but the unlock handshake and session-reset writes get **no reply at all** (not even an ACK), and the session query gets a bare ACK (`f0 70`) instead of `0xEC` data -- `sessions` then reports zero sessions. `--backend hidraw` on the *same device, same moment* works perfectly (107 records), and `--backend hid` on the real **Windows** laptop also worked perfectly with the identical Python-level code (G5/G6). So the shared code (`HidBackend`, the engine's command sequencing) is not at fault -- demonstrably fine on Windows. | Reproduced cold (not residual state from switching backends: a fresh 5s and a fresh 20s wait before trying `hid` alone both still fail the same way) and ruled out as a timing race (polled for a full 1s after the query write; the bare ACK arrives instantly, nothing ever upgrades to real data). The project's own `time.sleep()` values are deliberate, matched against the vendor pcap's timing, not the cause. **Likely needs a genuine USB re-enumeration (unplug/replug), not more elapsed time** -- untested, since that is not remotely automatable. | Open. Likely low real-world severity: the README documents Linux `hid` as the backend "for cross-platform testing on Linux", not the real Linux path (`hidraw` is, and is extensively verified); real Windows users get native `hid.dll`-backed hidapi (verified working); macOS would get `IOHIDManager`-backed hidapi, structurally closer to Windows's native path than to Linux's libusb path, though **this is unconfirmed -- no macOS hardware has been tested.** Candidate causes, none yet checked: the `0x00` report-ID prepend framing interacting badly with libusb specifically, a libusb transfer-type quirk, or the kernel-driver-detach dance (`wait_for_hidraw_reattach`, commit `69bb1bb`) leaving the device in a state only a real re-enumeration clears. `fiedle400 -b hid selftest` reproduces it in two lines instead of a manual trace (correction 2026-10-16: up to 0.3.6 the backend flag had to go before the command, because `selftest` did not accept it; since 0.3.7 `fiedle400 selftest -b hid` works too, and `--backend` is the long form in both places). **Re-confirmed still open (2026-10-15, after v0.2.17):** `fiedle400 -b hid selftest` on this machine: Handshake+info and RTC read both still fail ("no data returned"); Session index now reports "0 session(s)" -- consistent with the device genuinely holding zero sessions right now (confirmed separately via the working `hidraw` backend), but this run alone can't distinguish a real `0xEC` reply from a silently-defaulted zero, so it is not read as a sign of improvement. |

---

## Manual-mode protocol: discovery and resolution (2026-10-15)

**Separate observation, corrected (psytrap, 2026-10-15):** `sessions` went
from 3 visible, to 1, to 0, over the course of this testing. The first
hypothesis here was that this was only a query/indexing mismatch -- Auto vs
Manual recording mode -- with the data still intact on the device. **Status
uncertain, not contradicted:** after an explicit Record on-then-off cycle,
the device's own display shows **no session-count indicator at all** --
not an explicit "0". Ambiguous: this could mean zero sessions (some UIs
only show a count when there is something to count), or that psytrap was
not on the screen that would show one. Not yet resolved either way.

**Mechanism for sessions 1-3's disappearance, confirmed (psytrap):** switching
the device from Auto to Manual recording mode erases its memory. That fully
explains the 3 -> 1 -> 0 sequence; not a protocol or query bug.

**User-slot hypothesis, tested and ruled out:** `PROTOCOL.md` 3.13 documents
per-user erase for slots 1-6 (`0x91`..`0x96`), while the implemented
`QUERY_SESSIONS`/`SESSION_RESET` commands (`commands.py`
`build_session_index_query_command`/`build_reset_session_index_command`) take
no user parameter at all -- hardcoded to slot 1. Tested directly on hardware
whether byte `[1]` doubles as a user selector there too, mirroring the erase
command's framing: queried slots 1 through 6 explicitly after a fresh Manual-
mode recording. **All six returned the identical bare `COMMAND_ACK`, not
`0xEC` data for any slot.** This rules out "stored under a different user
slot, unreachable by our hardcoded query" -- if that were true, at least one
slot should have answered with real data. The simpler explanation now looks
more likely: the Manual on-then-off cycle did not actually commit an indexed
session at all, for a reason not yet found (missing a save/confirm step on
the device? a minimum-duration threshold?) -- not a protocol addressing gap
in this tool. Still needs confirming directly on the device's own UI.

**Independent confirmation found in the vendor's own software (psytrap, found
via static analysis of `archive/bruteforce/SpO2.exe`, not git-tracked --
`.gitignore`d, a pre-existing local artifact from the original protocol
reverse-engineering, same method `PROTOCOL.md`'s own header credits):** its
UTF-16LE strings include the literal confirmation-dialog text *"Changing the
storage mode will erase the stored data in the device. Are you sure you want
to do this?"*, plus internal names `STR_StorageAuto`, `STR_StorageManual`,
`STR_ChangeStorageModelNote`, `bAutoDeleteSegmentSaveData`,
`bManualDeleteSegmentSaveData`. "Storage Model" (Auto/Manual) is a real,
named, vendor-acknowledged concept with its own erase warning -- independent
confirmation of the mode-switch-erase finding above, not a misreading on our
side.

**`SESSION_SELECT`/`SESSION_DOWNLOAD` (`0xA5`/`0xA6`) hypothesis, tested and
ruled out on real hardware:** `PROTOCOL.md` 3.12 already flags these as "used
on serial-stream device models" (this one is flash/storage-based, via
`0x9C`/`0x9D`), raising the question of whether Manual-mode sessions route
through that other addressing scheme instead. Tested directly: unlock,
flush, `reset_session_index`, flush, then `SESSION_SELECT`+`SESSION_DOWNLOAD`
for session IDs 1-3, each read immediately after. All six writes got **no
reply at all** -- not even a bare ACK. Sanity-checked on the same connection
immediately after: a raw `READ_RTC` (`0x82`) built the identical way got a
correct, well-formed reply, confirming the test method itself was sound. This
firmware does not answer `0xA5`/`0xA6`; ruled out, not a dead end from a
bug in the test.

A heuristic static scan of the vendor exe for undocumented command templates
(byte sequences matching this project's own `sum(bytes) % 128` checksum
convention) was tried and abandoned: a 3.3MB binary has enough coincidental
matches that it did not discriminate real command tables from random data
without much tighter constraints than attempted. Not pursued further -- the
remaining open question (how, or whether, a Manual-mode session can be read
via USB at all) is better answered by the device's own UI than more blind
byte-pattern guessing against an unfamiliar binary.

**RESOLVED (psytrap, 2026-10-15): Manual mode has its own, completely
separate protocol** -- `0xA0`/`0xD0` (header), `0xA2`/`0xD2` (pulse),
`0xA3`/`0xD3` (SpO2), `0xA7`/`0xD8` (block ack), found via a live USB capture
of SpO2 Assistant reading a real Manual recording, cross-referenced against
`SpO2.exe`'s disassembly. Full byte maps now in `PROTOCOL.md` §3.14 and
`analysis/po400_bytemap_reference.md`. This is why `0x9C`/`0x9D` (and the
ruled-out `0xA5`/`0xA6` hypothesis just above) never found anything: Manual
sessions were never reachable through the Auto-mode storage path at all, by
design, not by a bug. All the guessing above -- user slots, `0xA5`/`0xA6`,
the static byte-pattern scan -- correctly found nothing, because none of
those were the real mechanism.

Verified live against the real device, not just transcribed:
- `0xA0` header query: confirmed, but the original transcription had the
  date/time/duration fields one byte too early (missing an unidentified
  `0x00` byte at offset `0x01`); fixed in both docs.
- `0xA3`/`0xD3` and `0xA2`/`0xD2` data blocks: **framing confirmed, value
  decode formula not yet correct.** 3 reports, 7 subframes each, every
  subframe's checksum validates, and whole-`0x7F` sentinel subframes line up
  at the same positions in both streams (seq 0, 2, 5) -- strong evidence the
  two series are measured together, second by second. But decoding the
  non-sentinel bytes with the documented fixed-base-per-subframe formula
  gives overlapping, physiologically impossible values for both series
  (negative numbers, values over 127). Likely needs a running baseline
  (analogous to the storage path's own dynamic-baseline escape, §3.5.3)
  rather than one fixed value per subframe -- not yet tested.
- Device behaviour, independently clarified: Manual mode holds exactly **one**
  recording slot, overwritten every time a new Manual recording starts
  (psytrap, confirmed via the device's own on-screen warning). This explains
  both the mode-switch erasure (Auto and Manual use entirely separate storage)
  and why the queried duration (41 s) need not match any particular earlier
  recording attempt -- it reflects whatever is in that one slot right now.

Not yet done at this point: the running-baseline hypothesis, and any actual
code implementation (`fiedle400` had zero support for these opcodes --
protocol knowledge, not a working decoder). Also unexplained: why SpO2
Assistant itself did not detect the device during this session (Windows-level
connect sound heard, device not shown in the app) despite having worked
before -- not reproduced further once the Manual-mode protocol investigation
took priority; the USBPcap/Wireshark capture tooling installed for this
(`enable_testsigning`, TESTSIGNING now on) remains unused for that specific
question and sits on the laptop for whenever it is revisited.

**RESOLVED: the Manual-mode delta decode is solved and verified (psytrap,
2026-10-15).** The base value sits at record offset `0x05`, not `0x03`. Two
earlier attempts read it from `0x03`, which inflated SpO2 to 116-127 and
produced negative Pulse values; that single off-by-two is what generated
both the bogus "subtract a constant 27-28" hypothesis and the bogus
"ramp-up transient" reading of subframes 1 and 3. Neither was real. With the
base at `0x05`, a running chain `S_n = S_(n-1) +/- magnitude` over
high-nibble-first sign/magnitude deltas from `0x06`, a shared `0x7F`
sentinel, byte-level `0x7F` padding and a nibble-level `0xF` end marker, all
8 data subframes decode to textbook values with no correction of any kind:
SpO2 96-100%, Pulse 62-67 bpm, 59 samples with signal over a ~140-sample
timeline, three no-finger gaps. Full spec and reference implementation in
PROTOCOL.md §3.14.F; German mirror in `analysis/po400_bytemap_reference.md`.
Notably the relayed disassembly note ("byte `0x04` of the data region is the
base") was **correct all along** -- counting the data region from the `seq`
byte, index 4 is `rec[5]`. The error was local, not in the relayed findings.

**Static disassembly of the local `SpO2.exe` is a confirmed dead end -- stop
trying.** Three methodologically independent scans agree this build does not
contain the Manual-mode decoder: alignment-independent raw byte-pattern
cluster search (shift-by-4 near a `0x0F`/`0x07` mask near a sign test, zero
hits), signed 4-bit lookup-table search across `.text`/`.rdata`/`.data`
(zero hits), and inspection of all 22 `[reg+5]`/`[reg+6]` load pairs (the
only promising one is DES in a crypto library at `0x42e2xx`). psytrap
confirmed the relayed disassembly came from a third installation, different
from both this archived copy and the laptop's V3.0.5. An earlier linear
capstone sweep that "found" clusters was desynced and its results are
void -- it reported 5 `and reg,7` in 1.7 MB where a raw scan finds 29. The
method notes, section table, useful byte encodings and known decoys are now
written up in PROTOCOL.md §3.15 so this is not re-attempted from scratch.

**RESOLVED: opcode `0xA4` is not a Manual-mode mystery -- it's an existing
Auto-mode opcode (live-checked against source, 2026-10-15).**
`fiedle400/protocol/models.py` already defines `0xA5` ("select active
session index slot") and `0xA6` ("initiate session download handshake") in
the same family as `0xA2` (`STORAGE_NEGOTIATION`), all part of the
already-implemented Auto-mode storage protocol. The disassembly whitelist
cluster that grouped `0xA2/0xA3/0xA4/0xA5/0xA6` together is that same
Auto-mode session-selection family, not a Manual-only opcode. A second
relayed disassembly pass (2026-10-15) gives it a specific role, not yet
re-verified against this project's own binary: `SEGMENT_QUERY` /
`SEGMENT_PREPARE`, sent once per stored segment in a loop
(`for i in 0..TotalSegments-1`) immediately before `0xA5`
(`SESSION_SELECT`) -- i.e. it walks the device's segment list to position
the read pointer before a specific session is selected. Plausible and
consistent with the A2/A5/A6 family it was already placed in; not pinned
down by direct testing here.

**Partially resolved: the duration-field discrepancy is real and
reproducible, not a one-off.** Re-pulled the exact same stored recording
live from the device (2026-10-15): byte-identical to the earlier capture,
confirming it is deterministic, not a transcription artifact. Header still
says 41 s. Subframe `seq=3` alone decodes to 27 samples with **no
terminator at all** -- it simply runs out of its 13 delta bytes without
ever hitting a `0x7F` byte or `0xF` nibble -- and the four non-"no-finger"
subframes total 59 real samples by themselves, already past 41. If each of
the 7 subframes instead represents a fixed ~5.86 s reporting window
(41 / 7) regardless of how many internal delta-samples it carries, the
totals reconcile, implying the device samples faster than 1 Hz internally
and the per-nibble index is not directly seconds. A second relayed
disassembly pass (2026-10-15) offers a specific mechanism for this: the
device's own reader (claimed at `0x00479fc5`, unverified build) allegedly
stops consuming samples once a running count reaches the header's duration
value, treating everything past that point -- even same-value deltas
indistinguishable from genuine flat readings -- as discardable block
padding. Credible, not independently checkable from raw bytes (that is
exactly the `0x00`-delta-vs-padding ambiguity already on this list).
Resolving it for real still needs a **precisely timed** fresh Manual
recording (e.g. exactly 20 s by stopwatch, started and stopped on the
device itself) compared against the resulting header duration and
decoded sample count -- a physical button-press on the device, not
something done from here. (This question is still open as of the move to
this changelog; see `RELEASE_PLAN.md`'s current open-findings section.)

**RESOLVED (two independent methods agree): high-nibble-first.** The
empirical smoothness check on this capture was a near-exact tie (23 vs 24
out of 189 points) and could not settle it alone. A second, independently
relayed disassembly description of the decode loop matches this project's
nibble math exactly (sign at bit 7 of the byte, magnitude in bits 6-4 for
the first sample; sign at bit 3, magnitude in bits 2-0 for the second) --
corroboration, not the origin, of what PROTOCOL.md §3.14.F already
specifies. Treat as settled unless a sharp-transition capture disagrees.

**Found and flagged, not resolved: the relayed claim about offsets
`0x03/0x04` does not match the live data.** The same disassembly pass
claimed `rec[0x04]` in this document's indexing (its own indexing counts
from the `seq` byte) is a constant hardware channel-ID byte, `0x08` for
SpO2 and `0x04` for Pulse. Checked directly against the live capture: it
is not constant -- `0x7C, 0x00, 0x7F, 0x7F` across SpO2's four real
subframes, `0x7D, 0x00, 0x7F, 0x7F` across Pulse's. Still unidentified;
specifically not a fixed per-series tag as claimed. A relayed claim that
contradicts a direct live measurement loses to the measurement. (Still
open; see `RELEASE_PLAN.md`.)

**Also found and fixed in PROTOCOL.md's prose:** `build_hid_command` in
`fiedle400/protocol/commands.py` pads unused report bytes with `0x80`, not
`0x00` -- a raw test write using `0x00` padding got no response from the
real device at all. And `UNLOCK_HANDSHAKE` + the `0xA2` negotiation half
are sent as **one** concatenated 64-byte write
(`build_unlock_negotiate_handshake`), not two separate 64-byte writes --
§3.1's two-table layout used to read as if they are separate transmissions,
fixed. Live reproduced: the correct combined/padded framing works
immediately; the naive two-writes/0x00-padding framing gets silence.

Implementing the decoder in `fiedle400` is cloud's side of the split -- the
protocol side is documented and ready.

> [!NOTE]
> **Superseded paragraph, kept for the record.** The following was written
> *before* the "Manual mode has its own, completely separate protocol"
> finding above, during an earlier dead end, and is contradicted by it --
> Manual mode's Auto/Manual question was resolved, not left open. Kept
> verbatim rather than deleted, since it documents a real (if ultimately
> wrong) investigative step: "Raw trace of the session query after that
> cycle: a bare `COMMAND_ACK` (`f0 70`), no `0xEC` data -- the same shape as
> T7's bare-ACK pattern on other queries, now also seen on the
> session-index query itself. psytrap: 'storage concept must be different'
> -- i.e. our model of how this firmware creates and retains a session
> (PROTOCOL.md's `MAX_SESSION_SLOTS` picture) may not match how sessions
> 1-3 actually got created. Next step: establish exactly what sequence
> produced sessions 1-3 in the first place, and try to reproduce it --
> guessing at menu modes without that is not converging. Still blocks: T1's
> real finger-out test, and the Auto/Manual question itself (open again,
> not resolved either way)."

---

## Gate re-verification log (G5/G6, real hardware)

Full history of G5/G6 hardware re-checks on both platforms, moved here to
keep `RELEASE_PLAN.md`'s gate table current-state-only (2026-10-16).

**`0.5.0` (psytrap/Claude, 2026-10-28), T-096 full runbook for the Phase 2
minor bump (`0.4.43` -> `0.5.0`, see T-079):**
- G1-G4: 423 tests green (`skipped=7`), diff audit clean (`git diff --stat
  v0.4.41..HEAD` -- 55 files changed, no debris patterns), version sync
  confirmed, clean-venv stdlib-only smoke test passes.
- G5/G6 (Linux): `pyinstaller` build clean; `info`/`sessions`/`download`
  against the real device (454 records, 7m34s session) -- 0 sequence
  gaps; `FIEDLE400_LIVE=1` 423 tests green on both `hidraw` and `hid`
  backends (`skipped=1`, 6 live-device tests ran).
- G5/G6 (Windows, SSH to `192.168.2.165`): repo there was stale at the
  old T-047 commit, `git pull` fast-forwarded it to `HEAD`. `pip install
  hid` initially grabbed the wrong PyPI package (ctypes-based, needs a
  separate `hidapi.dll`) and clobbered the correct `hidapi` (cython)
  install `pyproject.toml` actually wants; fixed with `pip uninstall
  hid` + `pip install --force-reinstall hidapi`. Build clean; `info`/
  `sessions`/`download` against the real device -- same 454-record
  session, 0 sequence gaps. `FIEDLE400_LIVE=1` suite: first attempt
  silently ran the mock suite because `set VAR=1 && ...` on one cmd.exe
  line leaves a trailing space in the value and the live-gate check is
  an exact `== "1"` comparison; fixed by quoting the assignment (`set
  "VAR=1"`). Re-run: 423 tests, `skipped=83` (4 live-hardware tests ran
  for real).
- G7: `fiedle400 view` on the 454-record session -- SpO2/HR traces,
  stats table, desaturation/pulse-event sections all render correctly,
  visually confirmed in a browser.
- G10: green on ubuntu/windows/macos on the exact pushed commit
  (`ece8626`, [40643539388](https://github.com/psytrap/fiedle400/actions/runs/40643539388)).
- **Extra real-hardware exercise beyond the standard gates:** psytrap
  separately ran a ~9h real recording + erase on the Windows machine
  ("Fine Windows works with 9 hour recording and erases") after this
  cycle's 0.5.0 build was installed there, on top of the 10x
  full-length Linux confirmation already done for T-094's fix.
- Ring 0-3: tag `v0.5.0` created on `ece8626`. Ring 1 dry run
  ([40713552179](https://github.com/psytrap/fiedle400/actions/runs/40713552179))
  -- first attempt's `Build macos (arm64)` job queued ~15 min then came
  back `cancelled` (GitHub macOS-runner capacity; the `Test
  macos-latest` job in the same run had already passed), `gh run rerun
  --failed` re-ran just that job and it went green; final state all
  `Test`/`Build`/`Windows Installer` jobs green, `Create GitHub Release`
  correctly skipped. Linux and Windows portable artifacts smoke-tested
  (`--version`/`--help`); macOS has no Mac available to hand-test, same
  as every prior cycle (RELEASE_PLAN.md D2) -- its `Test` job passing is
  the gate. Ring 2
  ([40717598236](https://github.com/psytrap/fiedle400/actions/runs/40717598236))
  published <https://github.com/psytrap/fiedle400/releases/tag/v0.5.0>
  with all four assets. Ring 3: all four assets' SHA-256 match the CI
  build artifacts byte-for-byte; extracted Linux asset's `--version`
  prints `0.5.0`.

**`0.3.7` (psytrap, 2026-10-16), docs-review patch (0015):** Linux (`.venv`,
`hidraw`): `info`/`sessions` correct against the real device. Windows 8.1
laptop (reached over SSH): PyInstaller for `py -3.8`, `dist\fiedle400.exe
info`/`sessions` both correct (`hid` backend; clock honestly "not reported
by the device"). Windows installer/`.iss` not exercised, only the raw
PyInstaller build -- fine for G5's purpose. `FIEDLE400_LIVE=1` suite: Linux
7/7 pass (clock bytes match the patch's prediction exactly); Windows 5/5
applicable pass, 2 correctly skipped as Linux-only.

**`0.3.8` (psytrap, 2026-10-16), wizard/udev/desktop-launcher patch:** Linux
rebuilt (43MB -- matplotlib now actually bundled; the `0.3.7`-era Linux
builds that session were accidentally built from a `.venv` without
matplotlib installed, so `plot` silently degraded, fixed here), `info`/
`sessions` correct, `FIEDLE400_LIVE=1` suite 7/7 pass. Windows: repo
re-synced to the laptop (it was stale at `0.1.10`), rebuilt, `info` correct,
`FIEDLE400_LIVE=1` suite 5/5 applicable pass.

**`0.3.9` (psytrap, 2026-10-16), `selftest` multi-backend probe:** Linux:
rebuilt, `info`/`selftest` both correct -- `selftest`'s new automatic
both-backend probe showed `hidraw` and (this run) `hid` both passing
cleanly, after T8 had reproduced on `hid` moments earlier following a
device unplug/replug (see RELEASE_PLAN.md T8). `FIEDLE400_LIVE=1` suite
7/7 pass. Windows: re-synced, rebuilt, `info`/`selftest` correct,
`FIEDLE400_LIVE=1` suite 5/5 applicable pass.

**`0.4.41` (psytrap, 2026-10-21), full runbook restart after T-072/074/075
landed since `0.4.38`:**
- G1-G4: 413 tests green (`skipped=7`), diff audit clean, version sync
  confirmed, clean-venv stdlib-only smoke test passes.
- G5/G6 (Linux): `pyinstaller` build clean; `info`/`sessions` against the
  real device show the T-075-correct durations (60 records/1m00s, 56
  records/56s); `FIEDLE400_LIVE=1` 7/7, both `hidraw` and `hid` passed
  this run.
- G5/G6 (Windows, SSH to the T-053 laptop, re-synced to `master`): full
  suite 413 tests (`skipped=87`, expected); build clean; `info`/
  `sessions` match the Linux pass exactly (same physical device); `hid`
  backend 5/5 applicable.
- G7: full download (no `-s`, per the new convention below), both real
  sessions, 116 records, 0 sequence gaps, SpO2 94-96%/HR 70-76%, 0
  probe-out -- confirmed physiologically plausible.
- **G11 (new gate this cycle):** README re-read end to end; found and
  fixed a stale claim that `clear` doesn't erase Manual-mode recordings
  (untrue since T-072). Added as a standing gate for every future cycle.
- G10: green on ubuntu/windows/macos on the exact tagged commit
  (`3f4f57f`).
- Ring 0-3: tag `v0.4.41` created on `3f4f57f`; Ring 1 dry run
  ([39638361509](https://github.com/psytrap/fiedle400/actions/runs/39638361509))
  all green, `Create GitHub Release` correctly skipped; Linux artifact
  smoke-tested against the real device (one-off transient USB hiccup on
  `info`, cleared on retry -- see T-078). Ring 2
  ([39642717392](https://github.com/psytrap/fiedle400/actions/runs/39642717392))
  published <https://github.com/psytrap/fiedle400/releases/tag/v0.4.41>
  with all four assets. Ring 3: all four assets' SHA-256 match the CI
  build artifacts byte-for-byte; extracted Linux asset's `--version`
  prints `0.4.41`.
- **All three erase paths re-confirmed against the final tagged binary**,
  not just the simulator: Auto-mode single-session erase (`clear -s N`)
  still fails exactly per T-074 (`F0 70` ack, nothing erased, honest
  failure reported); Auto-mode full erase (`clear -y`) works (status 0,
  device verified empty); Manual-mode erase (`A1`/`D1`) works on a fresh
  real Manual-mode recording (both steps status 0, device verified
  empty) -- the third confirmation of T-072/T-073's fix on real hardware.
- **T1 (probe-out sentinel) confirmed fixed on real hardware** during
  this cycle's Manual-mode testing -- see RELEASE_PLAN.md §3d for the
  full writeup (two recordings, clean contiguous probe-out blocks
  matching real finger-on/off behavior, cross-checked against the real
  SpO2 Assistant's own decode on the same recording).
- **New convention (psytrap, 2026-10-21):** release-gate/visual-check
  downloads always use a full `fiedle400 download` with no `-s` filter --
  a single-session download during this cycle's G7 check looked like it
  was missing a session that was simply never requested.

**`0.4.32`-`0.4.38` (psytrap, 2026-10-21), T-047 v0.4.x release cycle:**
first re-verification since `0.3.9`. Linux (HEAD `a5b4685`): G1-G4 full
suite green; G5 `pyinstaller` build's `info`/`sessions` against the real
device match the mock-run exactly (2 sessions, 160+30 records); G6
`FIEDLE400_LIVE=1` 7/7 pass on `hidraw` (`hid` still fails, T8, won't-fix).
Windows 8.1 laptop (HEAD `b47fa36`, T-053's procedure): two real bugs
found and fixed along the way (T-062 `TestViewerTmpDir`'s POSIX-path
assumption, T-063 `pyproject.toml`'s wrong `hid`-family dependency); full
suite 401 tests `OK (skipped=81)`; G5/G6 both match the Linux pass exactly
(same session/record counts, `hid` backend; one USB re-enumeration needed
mid-session). G7: downloaded a real 160-record session, pre-checked
(SpO2 94-99 %, HR 63-86 bpm, 0 probe-out) and visually confirmed by
psytrap in the HTML viewer (T-051, 2026-10-21). G9: a real 5-minute,
315-record Manual-mode recording, downloaded with `fiedle400` and opened
in the real SpO2 Assistant -- matching 5:15 duration, and psytrap
confirmed the desaturation events "look similar" between the two viewers.
Desat-algorithm re-validation (T-032/T-044's display-wiring fix):
confirmed by inspection, not a fresh SpO2 Assistant run, that T-019's
already-validated `artifact_pct`/`time_below_criteria_s` values now flow
directly into the viewer's displayed rows (`spo2_viewer.py:490`/`:500`);
a genuinely fresh re-run is deferred as T-070. G10: found and fixed a
real CI/README bug along the way -- `python -m unittest discover tests`
(no `-t .`) resolves `top_level_dir` to `tests/` itself, so
`tests/__init__.py` (and its `RUNNING_FIEDLE400_TESTS` guard added in
0.4.37) never runs, making every `cli.main()` error-exit test pause for
real and blow the suite's time budget; fixed in both `tests.yml` and
`README.md`. Ubuntu and Windows green on the fix (`ead401b` onward);
macOS treated as non-blocking for this gate per psytrap.
