# AGENTS.md

`fiedle400` is a small open-source CLI for the Pulsox PO-400 / Contec pulse oximeters. Keep changes small, boring and tested; do not over-engineer.

## Guardrails

- **Hardware safety:** Never erase device flash or run `clear` / destructive opcodes in tests or tooling — stored sessions are real user data.
- **Source of truth:** Real captures (`tests/fixtures/`, `analysis/*.pcap`) > `docs/PROTOCOL.md` > `docs/ARCHITECTURE.md` (architecture & `docs/` router) > code; mark unrecorded protocol claims as hypotheses.
- **Workspace & deps:** Add no dependencies without asking (Linux is stdlib-only); put scratch/temp files in `output/`.
- **Delegation:** Execute plans via `/swarm` (load `~/.gemini/antigravity/builtin/skills/native_swarm/SKILL.md` and `swarm_pane/SKILL.md`); delegate other complex tasks (tests, builds, CI, hardware runs, multi-file edits, audits) to parallel background subagents; handle only Q&A, quick lookups, and single-file edits directly.

<!-- supernature:start -->
## 🔗 supernature
- Plan before implementing non-trivial changes; take the fast-path without loading a workflow for clear, low-risk single-file fixes or pure Q&A.
- Track plans in `.planning/` per the `supernature-plan` skill.
<!-- supernature:end -->
