# P126: Decide permanent "why" home (docs/DECISIONS.md vs. docs/ARCHITECTURE.md)

## Scope
- **Goal:** Settle where irreversible "why" decisions live before slimming `AGENTS.md` (`P125`), now that `docs/ARCHITECTURE.md` is 51 lines and closed `.planning/` plan files are deleted under minimal archival (`.planning/archive.md`).
- **Non-Goals:** Creating a multi-file `docs/adr/` directory, duplicating `CHANGELOG.md` investigation history, or changing product code/tests.
- **Files:** `docs/DECISIONS.md` (Option A), `docs/ARCHITECTURE.md` (Option A router or Option B section), `.planning/README.md` (optional closure reminder)

## Steps
1. Choose one of three concrete options with the user:
   - **Option A (`docs/DECISIONS.md`):** Create an append-only single-file decision log (`## D-01: ...` with `Decision` / `Why` / `Consequence`), link it in `docs/ARCHITECTURE.md` §4 (`Task -> Read Next`), and add a closure check in `.planning/README.md` (`Archival` bullet).
   - **Option B (`docs/ARCHITECTURE.md` §5):** Keep file count minimal by adding a compact `## 5. Key Decisions` table (~15–20 lines, keeping `ARCHITECTURE.md` ≤75 lines) for active non-obvious constraints.
   - **Option C (None):** Rely on `docs/ARCHITECTURE.md` contracts/traps + `CHANGELOG.md` + `.planning/archive.md`.
2. If Option A or B is chosen, seed only active non-obvious "why" decisions that cold sessions might otherwise undo: stdlib-only `hidraw` on Linux; self-contained HTML + inline JS default (replacing matplotlib); `clear` gated to PO-400 (`28E9:028A`); `CMS50*` refused by model name; `hid` vs `hidapi` fallback; static `0xF2` clock & `"not reported"` policy; active shims (`PO400_*`, `serial_engine.py`).

## Verification
- Chosen option applied (or Option C opt-out logged in `.planning/archive.md`), with links in `docs/ARCHITECTURE.md` and `.planning/README.md` consistent.
- No code affected.
