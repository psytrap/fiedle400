# Rule: Coding Conventions (Non-Lintable)

## Trigger
- When writing or reviewing code in `fiedle400/`, `tests/`, or `scripts/`.
- Covers conventions that `ruff` and `mypy` cannot enforce. Tests, `ruff`/`mypy`, DoD, and delivery live in `.agents/supernature.md`.

## 1. Names & Terminology
- **Spell identifiers out** in this project's words: `descent_start`, `nadir_index`, `serial_number`, `session`, `device`, `heart_rate`, `error`, `timestamp`, `metadata` — not `st`, `en`, `sn`, `s`/`sess`, `dev`, `hr`, `e`, `ts`, `meta` (including comprehensions and tests).
- **Allowed short names:**
  - Integer loop indices: `i`, `j`, `k`.
  - Python conventions: `self`, `cls`, `args`, `kwargs`, `argv`, `_` (ignored value).
  - External/spec terms copied verbatim: `m0`..`m2`, `b0`..`b3`, `eb`/`ec`/`ed` opcodes, termios `cc`/`iflag`, Win32 `DCB`/`DWORD` (cite source if non-obvious).
  - Standard acronyms: `spo2`, `ppg`, `rtc`, `hid`, `usb`, `vid`/`pid`, `crc`, `csv`, `json`, `html`, `iso`, `tty`, `sysfs`, `js`, `py`.
- **Same concept, same word across files:** Do not mix synonyms for the same domain value (e.g., `offset` vs `page` vs `window`, or Protocol A/B/C per `docs/DECISIONS.md` `D-09`).
- **JS & owned keys:** Viewer JS uses `camelCase` (`formatSeconds`, `plotWidth`, `EVENT_MAX_TIME`); HTML ids and `fiedle400`-owned CSV/JSON keys are spelled out. External keys (`hidapi` attributes, third-party CSV columns like `pr`, recorded probe `expected.json` keys) keep their upstream spelling.

## 2. Magic Numbers & Constants
- **Name** wire opcodes, bitmasks/shifts (`Framing.SEVEN_BIT_MASK`, `Framing.MSB_BIT`), frame/subframe lengths, sentinel/escape bytes, physiological bounds, binary header offsets, and pacing/retry/poll timeouts. Reuse existing `Opcode`, `StorageSubcommand`, `Series`, `ResponseHeader`, `Framing`, and `Decompression` definitions.
- **Keep inline** trivial/self-evident literals: `0`/`1`/`2` indices or loop steps, fixed positional byte indices inside documented frame parsers, standard calendar/clock math (`60`, `3600`, `24`), CLI column widths, and GUI/SVG layout pixels.

## 3. Function Shape & Decomposition
- Keep functions flat and single-purpose. Split when nesting exceeds ~3–4 levels or a function mixes I/O/retry orchestration with parsing, state transitions, or UI widget layout.
- Prefer **private `_`-prefixed helpers in the same module** over new files or wrapper classes. Do not split already-short, linear functions.

## 4. State, Timing & Resource Safety
- **Validate before mutating:** Check frame integrity/checksums before updating carried decoder or transfer state; guard state checks across block/mode switches.
- **Fail closed on hardware identity:** Return `None` when VID/PID or device descriptors are missing — never fall back to a known device ID (`D-03`).
- **Release handles before re-opening:** Always `close()` an active device/engine handle before calling `scan()` or opening another handle (required for exclusive Windows/macOS handles).
- **Testable timing:** Route engine sleeps through `self._sleep(...)` so `VirtualClock` patches keep tests fast while hardware pacing stays real.

## 5. Layer Boundaries & Error Handling
- Respect architecture boundaries (`docs/ARCHITECTURE.md`, `docs/DECISIONS.md`): `protocol/` stays pure/stateless; `wizard.py` imports neither `tkinter` nor `cli.py` (`D-07`); Linux runtime stays stdlib-only (`D-01`).
- Never silently drop `OSError`/I/O failures on save or device operations — propagate or return a structured error/warning outcome.

## 6. Comments & Docstrings
- Comment **why**, invariants, and wire-spec citations (`PROTOCOL.md §...`, `DECISIONS.md D-NN`) — not what obvious syntax does.
- Mark unrecorded or unverified protocol behavior explicitly as a hypothesis.
- Keep docstrings concise and update them whenever function behavior, arguments, or return semantics change.
