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

- [x] 1: the PO-250 port is closed by `engine.close()` (or the CLI closes the device), tested
- [x] 2: `selftest` on a PO-250 checks what the PO-250 supports and passes on the replay
- [x] 3: a protocol-B device that names itself CMS50* is refused even without an `AD` reply; a
      port that answers neither the PO-x00 probe nor protocol B still falls back as today
- [x] 4: `_ask()` drops stale frames before each request (or matches the reply to its request)
- [x] 5: the user index sent in `A4`/`A5`/`A6` matches the one listed, or the listing shows user 1
- [x] 6: a refused port is closed before the error is raised (explicit `--device` and autoscan)
- [x] 7: a missing `A8` reply is asked once per connection
- [x] 8: one place decides what a protocol supports; `read-time`/`set-time`/`detect` exit codes
      are consistent and documented
- [x] Tests pass (`python3 -m unittest discover -s tests -t .`)

## Execution Notes

Fixed all 8 findings, each with a failing test first per the ticket's instruction:

1. `Cms50F37Engine.close()` now calls `self.device.close()` (previously a no-op), matching
   `SerialDeviceEngine.close()`'s pattern. Tested directly (`TestEngineDetails.test_close_closes_the_device`).
2. `selftest`'s device-info check no longer treats a missing `A8` model string as a handshake
   failure: `_hello()` now returns whether both `A7`/`A2` got a `0x0C` reply (`handshake_ok`,
   plumbed through `read_device_info()`), and the CLI only fails the check when that is false.
   The clock-query check is skipped entirely for protocol B (prints an informational line
   instead) rather than reported as failed. Tested against the replay with no model string
   (`TestCli.test_selftest_passes_on_the_replay_without_a_model_string`).
3. `probe_cms50f37()` now only requires a reply to the hello (`0x0C`); `AD` (user count) is
   still asked but no longer required for a device to be recognized as protocol B, so a
   CMS50I/H that never answers `AD` is still gated on its `A8` model string instead of silently
   falling through to the PO-400 engine. Tested with a port that answers hello and model but not
   `AD` (`TestProbeAnswersHelloButNotUserCount`); the existing noise/fallback tests still pass.
4. `_ask()` now calls `_drop_stale_frames()` before sending, which drains (capped at
   `DRAIN_READS`, same pattern as `serial_port._drain()`) whatever is still arriving from an
   earlier request. **Caught by the existing test suite, not a new one**: the first version of
   this fix had no cap and hung `tests/test_transport_review_t114.py`'s
   `Finding04ReplyWaitHasADeadline` (a device that streams forever) — full
   `python3 -m unittest discover` went from 64s to indefinitely stuck at ~100% CPU. Capping it
   the same way the probe's own drain is capped fixed it; also covered directly
   (`TestEngineDetails.test_ask_drains_stale_frames_before_sending_the_next_request`,
   `test_drop_stale_frames_reads_until_quiet_and_clears_the_incomplete_tail`).
5. `_send`/`_ask` take a `user` parameter, now threaded through from the `A3` reply's user index
   into `A4`/`A5` (`_list_sessions_once`) and `A6` (`download_session`, from `session_info.user_id`).
   Tested with a crafted user index of 2 (`TestEngineDetails.test_the_user_index_from_a3_is_sent_in_a4_and_a5`).
6. `SerialBackend.connect()`'s explicit `--device` path now closes the port before raising on a
   refused CMS50* model (the autoscan path already did). Tested
   (`TestRefusedExplicitDeviceIsClosed`).
7. `read_model()` now tracks `_model_asked` separately from `self.model`, so a device that never
   answers `A8` is asked once per connection, not once per call. Tested
   (`TestEngineDetails.test_read_model_asks_a8_only_once_per_connection`).
8. Added `_protocol_b_unsupported()` in `cli.py` as the one place `detect` and `read-time` check
   and refuse protocol B; `read-time` used to exit 0 for the same case `detect` and `set-time`
   exit 1 for -- now all three exit 1. Tested
   (`TestCli.test_read_time_is_refused_and_exits_1_like_detect_and_set_time`; the existing
   `test_live_mode_is_refused` and `test_clear_and_set_time_are_refused` cover the other two).

All 627 tests pass (`python3 -m unittest discover -s tests -t .`, 13 skipped -- hardware-only/
preflight tests, same skip count as before this ticket).
