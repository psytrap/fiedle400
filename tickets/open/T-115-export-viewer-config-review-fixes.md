# T-115: Fix the code-review findings in export, viewer, recording and config

- **Priority:** Normal
- **Owner:** Cloud
- **Related:** [T-110](T-110-po250-engine-review-fixes.md) (PO-250 review findings, not repeated here), [T-060](T-060-reevaluate-spo2-viewer-architecture.md)
- **Scope & Relevant Files:**
  - `fiedle400/spo2_viewer.py`
  - `fiedle400/export.py`
  - `fiedle400/recording.py`
  - `fiedle400/console.py`
  - `fiedle400/config.py`
  - `fiedle400/cli.py`

---

## Description & Context

A per-module code review of the whole package at 424361f (psytrap asked for it on 2026-11-04 and
asked for one ticket per module group on 2026-11-04) found the issues below, most severe first.
Findings marked **(confirmed)** were reproduced by running the code; the rest come from reading
it and need a failing test first, then the fix. The suite passed (487 tests, 13 skipped), so
none of these is covered by a test today. No hardware was used. Some findings may turn out to be
wrong on closer look; close those with a one-line note instead of a fix.

1. **(confirmed)** `spo2_viewer.py:488`: `stats()` uses `Math.min.apply`/`Math.max.apply` over all
   readings, which throws RangeError past about 125k samples (V8; 65,536 in Safari). It runs
   before `render()`, so the page is blank. Use a loop or reduce.
2. **(confirmed)** `export.py:110`: `pad_records` dates filler records as first + index, which
   ignores a skipped break over 12 h; fillers after such a break are dated days too early.
3. `export.py:87`: a record earlier than the next free slot is placed right after the previous
   one with no warning; `cli.py` joins sessions in the order the user picked them ('3,1'), so the
   .SpO2 shifts the older session by hours while CSV/JSON keep the real times.
4. `recording.py:349`: `read_csv_file` uses 'utf-8', not 'utf-8-sig'; a CSV saved by Excel
   ("CSV UTF-8", with BOM) is rejected as having no timestamp.
5. `export.py:233`: the HTML and JSON branches truncate the output file before building the
   content, so an exception leaves an empty file in place of the old one. The `view --convert`
   path in `cli.py` has the same pattern. Build first, then write.
6. `export.py:174`: `build_spo2_binary` uses `int(spo2)`, which raises on '97.0' or NaN;
   `recording._value` already handles these.
7. `console.py:630`: `pause_before_exit_if_owned` never checks whether it owns the console, so
   every error exit in a script or CI sleeps 10 s.
8. `export.py:229`: the output directory is created before the format is checked, so a bad
   format leaves stray directories.
9. `config.py:324`: `load_config` runs the legacy po400 migration check on every read.
10. `spo2_viewer.py:478`: `stats()` rebuilds full spo2/hr arrays on every parameter keystroke;
    `spo2Series` and `pulseSeries` (lines 109-110) already exist.

---

## Criteria

- [ ] Each finding above is either fixed with a test that failed before the fix, or closed with
      a one-line reason in Execution Notes
- [ ] Tests pass (`python3 -m unittest discover -s tests -t .`)

---

## Execution Notes

<!-- Filled in on completion -->
