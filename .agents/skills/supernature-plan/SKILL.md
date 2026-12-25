---
name: supernature-plan
description: >-
  Low-ceremony software planning setup and plan management for AI coding
  agents. Use when setting up repository planning or creating, updating, or
  closing work plans.
metadata:
  version: "0.3"
---

# 📋 supernature-plan

## 🧭 Workflow
1. **Check Setup *(read-only)*:** Inspect `AGENTS.md` (for `<!-- supernature:start -->` planning rules), `.planning/README.md`, and `PLAN.md` to see whether a planning level, `AGENTS.md` rules, and (when using `.planning/`) archival, roadmap, and plan-template decisions are configured.
2. **If Not Configured (or Incomplete):** Report what is already in place, present `## 📊 Levels of Planning` (and for `.planning/`: [references/planning-readme.md](./references/planning-readme.md) and [references/templates.md](./references/templates.md) with the option to start minimal, plus archival and `## Roadmap` options), and wait for user confirmation before creating files or updating the fenced `AGENTS.md` block.
3. **If Configured:** Create, update, or close plans per the repository's configured planning level and template, pausing for human approval before implementing non-trivial plans.

## 📊 Levels of Planning
Choose where and how plans are tracked based on project complexity:
- **Inline / Ephemeral:** Approved in chat, outcomes synced straight to docs (zero tracking files; record inline mode in `AGENTS.md`; best for tiny utilities or spikes).
- **Rolling `PLAN.md`:** Single root file holding an addressable queue of active and upcoming items; delete completed items on close (best for small single-stream repos; see [references/plan-md.md](./references/plan-md.md)).
- **Structured `.planning/` Directory:** Complex or multi-part projects (see section below).
- **External Tracker:** Work tracked in an external tool such as GitHub Issues, Linear, or Jira (record tracker in `AGENTS.md`; best for team repos with an existing tracker).

## 🔗 Always-On Rules
When setting up or updating planning, add or update this fenced section in `AGENTS.md` (adapting the second bullet to the chosen level and preserving any other `supernature` bullets inside the fence):
```markdown
<!-- supernature:start -->
## 🔗 supernature
- Plan before implementing non-trivial changes; take the fast-path without loading a workflow for clear, low-risk single-file fixes or pure Q&A.
- Track plans in `.planning/` per the `supernature-plan` skill.
<!-- supernature:end -->
```

## 📂 Structured `.planning/` Directory
- Flat `.planning/README.md` table (`1:1` with open `P<NN>-<slug>.md` files; plans stay stateless with no status or progress tracking) recording the project's archival and roadmap decisions (see [references/planning-readme.md](./references/planning-readme.md)).
- Plan template in `.planning/README.md` that hooks into the project's engineering practices (see [references/templates.md](./references/templates.md) for suggestions, with the option to start minimal).
- **Optional archival** (confirm with user):
  - Delete finished plans on completion (no archive).
  - Minimal archive: log completed plans with a short summary in `.planning/archive.md` and delete the plan files.
  - Full archive: move finished plan files to `.planning/archive/` (e.g., `<YYYY>-W<NN>/`).
- **Optional top `## Roadmap`** in `.planning/README.md` (`Now`/`Next`/`Later` or milestones citing bare `` `P<NN>` `` IDs rather than relative links that break on archival).
