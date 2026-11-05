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

- [ ] Each finding above is either fixed with a test that failed before the fix, or closed with
      a one-line reason in Execution Notes
- [ ] Tests pass (`python3 -m unittest discover -s tests -t .`)

---

## Execution Notes

<!-- Filled in on completion -->
