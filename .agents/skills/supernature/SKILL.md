---
name: supernature
description: >-
  Engineering practices discovery, repository sanity checks, and diff review
  for AI coding agents. Use when framing a software problem, discovering or
  codifying engineering practices, auditing docs, tests, or release readiness,
  or reviewing git diffs.
metadata:
  version: "0.3"
---

# 🧭 supernature

Keep process and planning ceremony low while holding documentation clarity and automated test rigor high—cold-session AI agents lack cross-session memory and rely on explicit contracts, decisions, and unmocked tests.

## 🧭 Workflow
When triggered, stay read-only and cite files before editing anything (if the user asks directly for a specific aspect or a comprehensive check, run it right away):
1. **Baseline:** Run `## 🎯 Practices & Planning` and report what is **in place**, **implicit**, or **missing**.
2. **Pick Next Step:** Show a clean numbered list of options—putting the best fit for current repo and `git status` first—covering `Docs`, `Testing & Delivery`, `Diff Review`, `Comprehensive Check`, and any missing planning or practices setup, then ask the user to reply with an option number, combination, or `all`.
3. **Run Sanity Checks & Evaluate Practices Fit:** Evaluate the selected aspects read-only, assess how well the project's active or codified practices (`.agents/supernature.md`) fit the project's problem, scale, and risk profile (flagging both gaps and unnecessary ceremony) and address the findings, report results, and wait for the user to decide what to refine in practices, fix directly, or track as plans.

## 🎯 Practices & Planning
- **Planning:** Check whether proportional planning is configured (`AGENTS.md`, `.planning/README.md`, or `PLAN.md`); cross-reference `supernature-plan` to set up or adjust planning.
- **Practices (`.agents/supernature.md`):** Skill-internal file loaded on demand by `/supernature` only—never reference it from project files (`AGENTS.md`, `README.md`, `.planning/`, `docs/`, etc.):
  - **If present:** Read `.agents/supernature.md` directly as the codified practices baseline for `/supernature` sanity checks and diff review, skipping a full-repository discovery scan unless asked to refresh.
  - **If missing (or refreshing):** Scan `AGENTS.md`, `README.md`, `docs/`, planning files, build/lint/test/CI configs, tests, and representative source files read-only to collect explicit and implicit practices (architecture, work breakdown & delivery workflow, verification, and release), present the draft and ask what is missing or inaccurate, then codify agreed practices into `.agents/supernature.md` (referencing existing configs/docs without duplicating them).
- **Lifecycle Hooks:** Check for hooks ensuring `supernature` runs during the project lifecycle (e.g., `AGENTS.md` rules inside `<!-- supernature:start -->` / `## 🔗 supernature` / `<!-- supernature:end -->`—creating the block if absent and preserving existing bullets—plan-closure steps in `.planning/README.md`, or PR/release checklists for diff review and sanity checks); ask the user before adding them.

## 🩺 Sanity Checks

### 📄 Docs
- Check that the problem statement is properly framed, decomposed, and addressed by the project.
- Check that intent, boundaries, non-goals, and external contracts are explicitly documented and accurate to the codebase.
- Check that architecture, structure, and key or irreversible design decisions are explicitly documented so AI agents do not have to infer them from code alone.
- Check `AGENTS.md` and workspace docs for oversized rules, duplicated guidance, or paraphrased build/test configs.
- Check that planning and plan execution are low ceremony.
- Close by offering to evaluate [references/practices.md](./references/practices.md) against the documented problem, boundaries, and risk profile.

### 🧪 Testing & Delivery
- Check for thorough multi-tier verification (static/type/lint, unit, and unmocked integration or end-to-end tests rather than mocked-only suites).
- Check for target-environment staging verification when software ships or runs outside the dev workspace, with live or shared environment checks separated behind explicit flags or human approval.
- Check that release and delivery are properly documented and gated.

### 🔀 Diff Review
- Review pending or recent git diffs against codified practices (`.agents/supernature.md`, or active repo rules if absent).
- Check pending or recent git diffs for AI agent failure modes such as silent guessing, uncontrolled blast radius, and artifact drift.
