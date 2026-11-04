# T-110: Fix the code-review findings in the PO-250 protocol-B engine

- **Priority:** Normal
- **Owner:** Cloud
- **Parent:** [T-061](T-061-po250-po300-download-recordings.md)
- **Related:** [T-105](../done/2026-W45/T-105-cms50f37-protocol-b-download.md) (the code under
  review, patch 0040 / v0.5.9), [T-109](T-109-po250-owner-confirmation.md)
- **Scope & Relevant Files:** `fiedle400/engine/cms50f37.py`, `fiedle400/serial_port.py`,
  `fiedle400/cli.py`, `tests/test_protocol_b.py`

---

## Description & Context

A code review of patch 0040 (T-105, psytrap asked for it on 2026-11-04) found the issues below,
most severe first. The review was static: no tests were run and no hardware was used, so each
finding needs a failing test first, then the fix.

1. `engine/cms50f37.py:42`: `Cms50F37Engine.close()` does nothing, so the PO-250's serial port is
   never closed. On Windows the wizard's "Return to main menu" reconnect then fails, or the probe
   skips the port.
2. `cli.py:786`: `selftest` always fails on a PO-250: `read_rtc_time()` returns None, and the
   device-info check fails when the device sends no model string.
3. `serial_port.py:233`: the probe needs replies to both the hello and `AD`. A CMS50I/H that does
   not answer `AD`, opened with `--device`, gets the PO-400 engine instead of being refused by name.
4. `engine/cms50f37.py:127`: `_ask()` takes the first frame with the wanted reply code and does
   not drain late replies, so a late `A4` reply for recording #1 is taken as #2's.
5. `engine/cms50f37.py:47`: the user index from the `A3` reply is shown, but `A4`/`A5`/`A6`
   always send user 0.
6. `serial_port.py:436`: with `--device`, refusing a CMS50* device raises without closing the
   port, which leaks the handle.
7. `engine/cms50f37.py:95`: a missing `A8` model reply is not cached, so every
   `read_device_info()` waits the full 1 s again.
8. `cli.py:1044`: the protocol differences are string checks on `engine.protocol` spread across
   `cli.py`, and they disagree: `read-time` exits 0 and `set-time` exits 1 for the same
   unsupported case.

## Criteria

- [ ] 1: the PO-250 port is closed by `engine.close()` (or the CLI closes the device), tested
- [ ] 2: `selftest` on a PO-250 checks what the PO-250 supports and passes on the replay
- [ ] 3: a protocol-B device that names itself CMS50* is refused even without an `AD` reply; a
      port that answers neither the PO-x00 probe nor protocol B still falls back as today
- [ ] 4: `_ask()` drops stale frames before each request (or matches the reply to its request)
- [ ] 5: the user index sent in `A4`/`A5`/`A6` matches the one listed, or the listing shows user 1
- [ ] 6: a refused port is closed before the error is raised (explicit `--device` and autoscan)
- [ ] 7: a missing `A8` reply is asked once per connection
- [ ] 8: one place decides what a protocol supports; `read-time`/`set-time`/`detect` exit codes
      are consistent and documented
- [ ] Tests pass (`python3 -m unittest discover -s tests -t .`)

## Execution Notes

<!-- Filled in on completion -->
