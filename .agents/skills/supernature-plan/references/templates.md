# 📐 Plan Templates (`Compact` & `Full`)

Suggested stateless templates for `.planning/README.md` (no `Status:` or `Progress:` fields). Projects can **start minimal** with `Compact` alone, adopt the `Compact` + `Full` size-tiered pair, or adapt their own shape—hooking verification into the project's engineering practices and `supernature` checks.

## 1. ⚡ Compact Template

For routine multi-file changes with a clear implementation path:

```markdown
# P<NN>: <Title>

## Scope
- **Goal:** <What changes and why>
- **Non-Goals:** <What stays untouched>
- **Files:**
  - `<path/to/file>`
  - ...

## Steps
1. <Concrete, ordered step>

## Verification
- <Tests / checks to run per project practices>
- <Docs / contracts to sync, or "No docs affected">
```

## 2. 🏗️ Full Template

For cross-cutting, behavioral, or architectural changes where open decisions, design rationale, or edge cases need explicit framing:

```markdown
# P<NN>: <Title>

## Context & Open Decisions
- **Problem & Goal:** <Problem solved and intended outcome>
- **Boundaries & Non-Goals:** <Explicit scope limits>
- **Open Decisions:** <Trade-offs or questions to resolve before implementation; omit once settled>

## Approach & Target Files
- **Design:** <Chosen approach, invariants, and practice hooks>
- **Target Files:**
  - `<path/to/file>`
  - ...

## Steps
1. <Ordered, atomic implementation step>

## Verification & Doc Sync
- **Checks:** <Static, unit, integration, or gated staging checks per project practices>
- **Edge Cases:** <Key failure modes or boundary conditions>
- **Doc Sync:** <Exact docs/contracts to update, or rationale if none>
```

*(If the project uses **Full archive** (`archive/`), an optional `## Outcome` note can be appended when closing a plan.)*
