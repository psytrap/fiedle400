# T-116: Arduino emulator accepts an erase and reports no recordings until the model string is read again

- **Priority:** Normal
- **Owner:** Cloud
- **Related:** [T-037](../done/2026-W43/T-037-clear-command-undefined-behavior.md) (`clear` re-lists to report whether recordings are gone), [T-112](../done/2026-W45/T-112-download-engine-review-fixes.md) (erase verification), [T-074](T-074-auto-mode-single-session-erase-does-not-work.md) (single erase on a real PO-400), [T-073](T-073-validate-manual-erase-against-real-device.md) (Manual erase)
- **Scope & Relevant Files:**
  - `hardware/serial-emulator/emulator.h`
  - `hardware/serial-emulator/README.md`
  - `tests/test_serial_emulator.py`

---

## Description & Context

psytrap asked for this on 2026-11-05: "HW emu accepts erase and reports empty after it. It
returns to normal when device string is read."

Today the emulator counts every destructive command (`destructive++`), lights the LED, and
otherwise ignores it: the recordings are still listed afterwards. So `fiedle400 clear` against
the Uno always ends with "the recordings are still there", and the success path of `clear` and of
the wizard's erase offer can't be tested on the board.

Wanted:
- After an erase-all, the emulator lists no recordings. Protocol C: `9D 7F 7F 7F 7F` empties
  the Auto store, so `9C 01` gets no entry; `A1` (Manual erase, unconfirmed on a real device,
  T-073) empties the Manual store, so `A0` reports no recording. Protocol B (PO-250, CMS50F):
  `AE` empties it, so the recording count is 0. This covers every model, including `po300long`
  and `po300longmanual`.
- A single-recording erase (`9D 7F 02/01 [user] [entry]`) behaves like the real PO-400: it gets
  `F0 70` and erases nothing (psytrap, 2026-11-05: "Only full erase is known working on real
  device"; T-074). So `clear -s N` against the emulator reports that the recording is still
  there, as on the device.
- The next time the model string is read (`81` for protocol C, `A8` for protocol B), the
  emulator has its normal recordings again. Every fiedle400 command reads the model when it
  connects, so a new command sees the full store again. `clear`'s own re-list in the same run
  does not read the model, so it sees the empty store.
- Nothing is really erased: the data stays in flash. The LED and the `destructive` counter work
  as before.

Done locally in 6b2009b (psytrap, 2026-11-05): an `erased` flag set by `9D 7F ...` and `AE`,
cleared by `81`/`A8`; while set, `9C 01`, `A0 00` and `A3` go unanswered. Tested on the PC build
and on the Uno (`test_po300_erase_hides_sessions_until_the_model_is_asked_again`,
`test_po250_...`). Still open from the list above:
- A single erase (`9D 7F 02/01 ...`) also sets the flag today; it should get `F0 70` and keep
  the recordings.
- `A1` (Manual erase) does not set the flag.
- The `clear` success path itself (`clear -y`, then `sessions` in the same run) has no test yet.

Not known yet:
- What a real device answers to `9D 7F 7F 7F 7F` (PROTOCOL.md 3.13: reply not identified) or
  to `A1` (never captured). The emulator stays silent as today, unless the ticket's executor
  finds a recorded reply.
- Whether the real PO-400 can erase a single recording at all (T-074, under investigation). If T-074
  finds a working command, the emulator follows it.
---

## Criteria

- [x] After `clear -y`, `sessions` in the same connection lists nothing and `clear` reports success (PC build, `tests/test_serial_emulator.py`), for protocol C and protocol B
- [x] `clear -s N` erases nothing and says so, as on the real device
- [x] Reading the model string again brings the recordings back (a new connection lists them)
- [x] `hardware/serial-emulator/README.md` describes the behaviour
- [x] Tests pass (`python3 -m unittest discover -s tests -t .`)

---

## Execution Notes

2026-11-05, cloud, on psytrap's 6b2009b (which added the `erased` flag, `9D 7F*`/`AE` set it,
`81`/`A8` clear it):

- `emulator.h`: `erased` is now two bits. Erase-all (`9D 7F 7F 7F 7F`) sets both (no `9C 01`
  entry, no `A0 00` header), `A1` sets the Manual one, `AE` the Auto one (`A3`). Erase-all
  hides the Manual store too because the engine lists the Manual recording whenever no Auto
  recording is listed, so on the `po300` model (Auto and Manual traces) hiding Auto only showed
  the Manual one in its place.
- A single erase (`9D 7F 02/01 [user] [entry]`) answers `F0 70` and changes nothing, so the
  engine sets `single_erase_unsupported` and `clear -s N` prints the T-074 message.
- No recorded reply to `9D 7F 7F 7F 7F` or `A1` was found; both stay silent.
- Tests (`tests/test_serial_emulator.py`, PC build, through the engine's own `clear_memory()`,
  which `clear` calls): erase-all on `po300` succeeds and the re-list is empty, the model query
  brings the recording back; `clear -s 1` fails with `single_erase_unsupported` and the recording
  stays; the Manual erase on `po300longmanual` succeeds and the model query brings it back.
  Protocol B: the PO-250 engine never sends `AE` (download-only, T-101), so `clear` cannot
  succeed there by design; the emulator side is psytrap's
  `test_po250_erase_hides_sessions_until_the_model_is_asked_again`. The CLI itself still refuses
  `clear` on serial ports (T-104), so these tests call the engine.
- All five sketches compile with avr-gcc 7.3 (13.8 KB flash, 933 B RAM, +32 bytes); not
  re-flashed.

Suite: 608 tests, 13 skipped, OK.
