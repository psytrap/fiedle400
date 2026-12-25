# P155: Clean up `.agents/rules/` (remove obsolete rules, deduplicate review rubric)

## Scope
- **Goal:** Trim obsolete and duplicated agent rules in `.agents/rules/` so only high-signal, non-lintable, actively used project rules remain, and sync references in `.agents/supernature.md` (also adding the optional `G15` row from the `f2e01dd..e62d508` diff review).
- **Non-Goals:**
  - Do not weaken `coding-conventions.md` or `implausible_data_warning.md`.
  - Do not modify `AGENTS.md` always-on guardrails.
- **Files:**
  - `.agents/rules/coordinator-and-model-checks.md` *(delete — obsolete legacy Claude Code `/clear` & model-check rule, unused)*
  - `.agents/rules/progress-blocks.md` *(delete — obsolete manual `✓`/`✱`/`○` status-panel rule, superseded by built-in `update_steps` / `update_focus`, unused)*
  - `.agents/rules/code-review-standards.md` *(slim down to unique test-smell & coverage-proportionality rubric, dropping duplicated `coding-conventions.md`/`ruff` items and stale `patch 0014`/`T-001`/`refdiff` history — or fold into `.agents/supernature.md`)*
  - `.agents/rules/coding-conventions.md` *(keep; verify zero stale references)*
  - `.agents/rules/implausible_data_warning.md` *(keep as-is; referenced by `docs/RELEASE_PLAN.md` `G7` and `.agents/supernature.md`)*
  - `.agents/supernature.md` *(sync rule links and add optional `G15` row to Verification Matrix)*

## Steps
1. Check `git grep` across the repo for any remaining references to `coordinator-and-model-checks.md`, `progress-blocks.md`, and `code-review-standards.md`.
2. Delete `.agents/rules/coordinator-and-model-checks.md` and `.agents/rules/progress-blocks.md`.
3. Slim `.agents/rules/code-review-standards.md` to ~20 lines covering only unique periodic review criteria (dead code, duplicated logic, test smells, coverage proportionality) with zero stale ticket/patch history (or fold into `.agents/supernature.md` and delete the file if preferred).
4. Sync `.agents/supernature.md` (add optional `G15` row to Verification Matrix and verify all links resolve cleanly).
5. Close & archive `P155`.

## Verification
- `git grep -n "coordinator-and-model-checks\|progress-blocks\|code-review-standards"` confirms zero broken links.
- `.planning/README.md` `1:1` parity preserved.
