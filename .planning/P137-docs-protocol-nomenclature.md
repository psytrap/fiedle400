# P137: Harmonize Protocol A vs C nomenclature across docs (P132 follow-up)

## Scope
- **Goal:** Eliminate the protocol-letter naming collision where `README.md` and `docs/ARCHITECTURE.md` call the PO-400 wire protocol **Protocol A**, while `docs/PROTOCOL_B.md` and `docs/CMS50_COMPATIBILITY.md` call the PO-400 wire protocol **Protocol C** (reserving **Protocol A** for legacy 19200-baud CMS50).
- **Non-Goals:** No wire-protocol, engine, or CLI code changes.
- **Files:**
  - `README.md`
  - `docs/ARCHITECTURE.md`
  - `docs/PROTOCOL.md`
  - `docs/PROTOCOL_B.md`
  - `docs/CMS50_COMPATIBILITY.md`
  - `docs/DECISIONS.md` (if a canonical naming decision is added)

## Steps
1. Choose one consistent nomenclature across all docs (e.g., descriptive names like `PO-400 / SpO2 Assistant protocol` vs `Protocol B (Contec V7.0 / CMS50F v3.7)` vs `Legacy CMS50 (19200 8O1)`, or uniform `A`/`B`/`C` numbering everywhere).
2. Update `README.md`, `docs/ARCHITECTURE.md`, `docs/PROTOCOL.md`, `docs/PROTOCOL_B.md`, and `docs/CMS50_COMPATIBILITY.md` so every cross-reference uses the same protocol label with zero ambiguity.
3. Grep all docs, comments, and `AGENTS.md`/`.agents/` for `Protocol A`, `Protocol B`, and `Protocol C` to confirm consistency.

## Verification
- `grep -rn "Protocol [ABC]" README.md docs/ fiedle400/ .agents/` shows one consistent naming scheme.
- `python3 -m unittest discover -s tests -t .`
