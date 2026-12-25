# 📐 Plan Templates

Suggested stateless templates for `.planning/README.md` (no `Status:` or `Progress:` fields). Projects can **start minimal** with `Compact` alone, adopt the `Compact` + `Full` size-tiered pair, add `Issue / Investigation` or `Spike / Research` for unknown-cause work, or adapt their own shape—hooking verification into the project's engineering practices and `supernature` checks.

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

## 3. 🔎 Issue / Investigation Template

For bug triage, diagnostics, and cross-session or async handoffs where reproduction evidence, ruled-out leads, unknowns, and safety limits must travel with the item:

```markdown
# P<NN>: <Issue Title>

## Reproduction & Boundaries
- **Symptom:** <Observed vs. expected behavior, exact command, and measured numbers>
- **Environment & Repo State:** <Relevant runtime/hardware facts and branch/uncommitted state>
- **Safety Boundaries:** <Non-destructive limits during investigation and testing>

## Epistemic State
- **Verified Facts:** <Confirmed observations and measurements>
- **Ruled Out:** <Hypotheses already eliminated — prevents cold sessions repeating dead ends>
- **Unknowns:** <Explicit statement of what is NOT yet known>

## Exit Criteria
- <Root cause confirmed or fix verified>
- <Verification / test command passes>
```

## 4. 🧪 Spike / Research Template

For open technical questions, unknown-cause triage, or feasibility checks whose deliverable is an answer, measurement, or follow-up implementation plan rather than a direct patch:

```markdown
# P<NN>: <Investigation Title>

## Question & Constraints
- **Question:** <Concrete question or anomaly this investigation must resolve>
- **Observed Context:** <Repro command, measurements, and current repo/environment state>
- **Unknowns:** <What is not yet known>
- **Safety Boundaries:** <What must not be mutated or reset>

## Findings
- <Confirmed evidence, measurements, or ruled-out hypotheses>

## Exit Condition
- <Deliverable that closes the investigation — e.g., root-cause report, benchmark numbers, or follow-up plan>
```

*(If the project uses **Full archive** (`archive/`), an optional `## Outcome` note can be appended when closing a plan.)*
