# T-111: Fix the code-review findings in the CLI

- **Priority:** High
- **Owner:** Cloud
- **Related:** [T-110](T-110-po250-engine-review-fixes.md) (PO-250 review findings, not repeated here)
- **Scope & Relevant Files:**
  - `fiedle400/cli.py`

---

## Description & Context

A per-module code review of the whole package at 424361f (psytrap asked for it on 2026-11-04 and
asked for one ticket per module group on 2026-11-04) found the issues below, most severe first.
Findings marked **(confirmed)** were reproduced by running the code; the rest come from reading
it and need a failing test first, then the fix. The suite passed (487 tests, 13 skipped), so
none of these is covered by a test today. No hardware was used. Some findings may turn out to be
wrong on closer look; close those with a one-line note instead of a fix.

1. **(confirmed)** `cli.py:1273`: `info`, `sessions`, `download` and `clear` define their own
   `-d/--device` (and `-v`) with default None/0, which overwrites the main parser's value. So
   `fiedle400 -d /dev/hidraw3 clear -y` auto-detects a device and erases whichever one it finds
   first. Only `-b` is safe, because it uses `argparse.SUPPRESS`.
2. `cli.py:1210`: after a wizard download, "Erase recordings from device flash? [Y/n]" calls
   `clear_memory(0)` and erases every recording, even when only some sessions were downloaded or
   `download_warnings` reported missing samples.
3. `cli.py:626`: `_erase_supported` returns True when `get_descriptor_info()` raises or gives no
   VID/PID, so the T-101 "erase only on 28E9:028A" guard fails open.
4. `cli.py:1162`: the wizard saves relative to the current directory and ignores
   `--workdir` / `FIEDLE400_WORKDIR` / `config --workdir` (README precedence).
5. `cli.py:729`: `set-time` ignores what `set_rtc_time` returns and always prints success with
   exit 0, even after Ctrl+C. `set_rtc_time` (`engine/device.py:920`) also returns True for any
   decoded event, including a stale stream or ACK report.
6. `cli.py:504`: Ctrl+C during `download` drops sessions already downloaded and prints "No
   recording data was received", exit 1. The wizard's per-session loop (~1224) does the same.
7. `cli.py:302`: `_open_spo2_viewer` deletes the temp page 2 s after `Popen` returns; a browser
   that starts cold opens a missing file.
8. `cli.py:1197`: after saving, the wizard branches on the chosen format, but `export_records`
   picks the format from the typed extension (pick html, type `night.csv`: a CSV is opened in the
   browser).
9. `cli.py:202`: `_resolve_windows_browser_argv` only replaces a standalone `%1`; with `%L` or
   `-url=%1` the browser starts with no file and the call still reports success.
10. `cli.py:148`: `_resolve_linux_browser_argv` splits `Exec=` with `str.split()`, so a quoted
    path with spaces fails and falls back to xdg-open. Use `shlex.split`.
11. `cli.py:694`: `read-time` exits 0 after Ctrl+C; `sessions`, `clear` and `info` exit 1.
12. `cli.py:1047`: the wizard re-implements the unlock handshake inline (sleep 0.15 vs 0.2 s)
    instead of calling `engine.unlock_handshake()`; overlaps T-110 #8.
13. `cli.py:1117`: every `continue` back to the wizard menu (typo, cancel) reconnects,
    re-handshakes and rescans the index; the connect-and-print block is copied into 7 handlers.
    A shared `_connect(args)` helper would remove both.

---

## Criteria

- [x] Each finding above is either fixed with a test that failed before the fix, or closed with
      a one-line reason in Execution Notes
- [x] Tests pass (`python3 -m unittest discover -s tests -t .`)

---

## Execution Notes

Cloud, 2026-11-05, patch 0043 (v0.5.10), built on aed72b4. All 13 findings were real; all are
fixed. Tests are in `tests/test_cli_review_t111.py` (one class per finding) each finding
except #7 has at least one test that fails on aed72b4.
Suite: 526 tests OK (13 skipped); 556 with T-112, which shares patch 0043. No hardware used.

1. Fixed. Reproduced first: `-d /dev/hidraw3 clear -y` parsed to `device=None`. The subcommand
   copies of `-d`/`-b`/`-v` now default to `SUPPRESS` (`_add_device_options`); every device
   command also accepts `-v` and `-b` after the command.
2. Fixed as psytrap chose (2026-11-05: "Keep [Y/n] always, add a warning"). The default stays
   `[Y/n]`. After a download of only some recordings, or one with warnings, the wizard first
   says how many recordings were not downloaded or how many warnings came, and that the erase
   deletes those too. Erasing only the downloaded ones is not possible: the device refuses
   single erase (T-074).
3. Fixed: `_erase_supported` returns False when the descriptor read raises or has no VID/PID.
   Both HID drivers always report a VID/PID, so a real PO-400 is not affected; test doubles now
   pass a PO-400 descriptor.
4. Fixed: the wizard saves into `FIEDLE400_WORKDIR`, else the stored setting (first-run prompt),
   else the cwd, and names the folder before the filename prompt. A typed relative name goes
   into that folder; absolute and `~` paths stay. A bad `FIEDLE400_WORKDIR` stops the wizard
   before it connects, as in `download`.
5. Fixed, needs a live check. `set_rtc_time` now returns True only for a report starting `F3`
   (the vendor's `F3 00 73`) within 0.5 s; the detector has no packet type for it, so the raw
   reports are checked. `set-time` exits 1 without the success line when that is missing or
   after Ctrl+C. fiedle400 sends its own `0x83` layout (PROTOCOL.md §3.3), so on a real PO-400
   `set-time` may now report "did not confirm"; that would show the layout is not accepted.
6. Fixed: `download_all_sessions` (both engines) takes `records_out`, filled session by
   session. `download` saves the finished sessions after Ctrl+C and exits 1; the wizard does the
   same and offers no erase. The session that was in progress is lost.
7. Fixed the simple way (psytrap, 2026-11-05: deferred clean-up was too complicated): the
   temp page is removed 5 s after the browser starts instead of 2 s (`VIEWER_PAGE_SECONDS`).
   A browser slower than that can still miss it; no test, the change is the constant.
8. Fixed: after saving, the wizard branches on the extension of the written file
   (`_saved_format`), not the menu choice.
9. Fixed: `_windows_command_argv` replaces `%1`/`%L`/`%l` anywhere in a token and appends the
   file when the command has no placeholder.
10. Fixed: `_desktop_exec_argv` uses `shlex.split`; unbalanced quotes return None (xdg-open
    fallback).
11. Fixed: `read-time` returns 1 after Ctrl+C.
12. Fixed: the wizard calls `engine.unlock_handshake()` for both protocols. T-110 #8 (one place
    that decides what a protocol supports) is not done here.
13. Fixed: the wizard connects, handshakes and reads device info once, and reads the session
    index again only after an erase. `_connect(args, purpose)` replaces the connect-and-print
    block in `info`, `sessions`, `download`, `clear`, `read-time`, `set-time` and `detect`
    (`selftest` keeps its own check-style connect).

Also: README (wizard folder, erase default, `-d` before the command, temp page), CHANGELOG
0.5.10, PROTOCOL.md §3.3 note on the `F3` check.
