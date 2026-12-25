# 🧰 Engineering Practices Catalog

On-demand reference for `supernature` to make comprehensive engineering strategies manageable when bootstrapping `.agents/supernature.md` or addressing sanity-check findings.

## 🧭 Selection & Routing Rules
- **Objective:** Draw from three complementary pillars—**General Systems/Reliability Engineering** (`Poka-Yoke`, `Defense in Depth`, `Fail-Safe`, `Separation of Concerns`, `Idempotency`), **Classical Software Engineering** (`DORA / CD`, modularity, legacy seams, contracts), and **Agentic-AI Harness & Context Engineering**—filtered strictly for practices that improve reliability and steerability with cold-session AI coding agents.
- **Mandated Categories:** Cover all four categories below during discovery and in `.agents/supernature.md`—explicitly mark a category `N/A` if unused rather than silently omitting it (for non-SWE or hybrid repos, mark software-only rows `N/A` and surface domain-specific invariants, safety gates, and verification methods):
  1. **Problem Framing & Decomposition**
  2. **Design, Boundaries & Decisions**
  3. **Verification & Testing**
  4. **Delivery, Change & Safety Gates**
- **Proportionality Rule:** Never dump this catalog or prescribe a fixed methodology. Propose only `1–3` proportional options matched to repository scale, problem, risk profile, or specific findings, with explicit trade-offs.
- **Exclusion Filter (Do Not Propose):** Multi-agent orchestration frameworks or rigid DAGs, custom RAG/vector-DB code search layers, monolithic 1,000-line rule manuals, heavy enterprise governance processes, or baseline agent hygiene modern coding agents already perform automatically.

---

## 1. 🎯 Problem Framing & Decomposition

| Practice | Best For | Trade-Off |
| :--- | :--- | :--- |
| **Problem-Outcome Brief** | Ambiguous features or greenfield work where success criteria are unclear | Adds brief upfront writing; prevents agents solving the wrong problem |
| **Contract-First / Executable Specs** | APIs, CLIs, and I/O boundaries where schemas or edge cases matter | Requires maintaining specs alongside code; eliminates silent guessing |
| **Vertical Slicing / Tracer Bullets** | Multi-layer features needing runnable end-to-end increments early | Extra initial wiring; avoids unintegrated horizontal layers across sessions |
| **Default-Fail Acceptance Criteria** | Multi-step or cross-session tasks prone to premature completion | Requires explicit pass evidence per criterion before closing |
| **Example Mapping / Risk-First Spikes** | Complex business rules or high-uncertainty technical unknowns | Short discovery/spike timebox before committing to implementation |
| **Strangler Fig / Sprout & Wrap** | Legacy codebases needing incremental replacement behind seams | Temporary dual paths or wrapper seams during migration; avoids big-bang rewrites |
| **Multi-Perspective / Stakeholder Review (`6/7` Hats, Pre-Mortem)** | Ambiguous specs, irreversible design choices, or high-risk releases needing user, operator, maintainer, and security lenses | Heavy ceremony on routine changes; scope to the `2–3` affected stakeholder lenses rather than filling all hats mechanically |

## 2. 🏗️ Design, Boundaries & Decisions

| Practice | Best For | Trade-Off |
| :--- | :--- | :--- |
| **Architecture Views (`C4` / `4+1` Subset)** | Multi-process, distributed, or hardware-coupled systems where code layout differs from runtime/deployment topology | Document only views carrying real invariants (skip unused views to prevent doc rot) |
| **Deep Modules & Narrow Interfaces** | Libraries, packages, and services where shallow wrappers scatter logic across many files (information hiding) | Requires deliberate interface design upfront; cuts cold-session context load per change |
| **Functional Core / Imperative Shell** | Business logic entangled with I/O, network, or mutable state | Minor adapter boilerplate; makes core behavior trivially testable |
| **Ports & Adapters / Dependency Rule** | Systems with swappable external integrations or hardware/storage layers (dependencies point inward) | Extra interface indirection; isolates domain from vendor/driver churn |
| **Poka-Yoke (`Parse, Don't Validate`)** | Domain models, state machines, and boundary inputs using strong types/enums to make illegal states unrepresentable | Upfront boundary parsing and type definitions; turns logic bugs into immediate type errors |
| **Design by Contract / Invariants** | Hot paths, parsers, state machines, and safety-critical invariants | Runtime/type assertion overhead; surfaces violations immediately |
| **Fail-Safe / Fail-Secure Defaults** | Config, auth, and error boundaries (fail fast on invalid state; default-deny; no silent fallback guesses) | Requires explicit error handling at every failure point |
| **Locality of Behavior / Feature Colocation** | Repos where chasing indirection across horizontal folders slows cold sessions | Less uniform global layer tree in very large repos; keeps related logic, types, and tests adjacent |
| **Architectural Fitness Functions** | Growing or modular repos enforcing layer/dependency rules mechanically (`import-linter`, `ArchUnit`, `dependency-cruiser`, AST tests) | Setup cost and rule updates during intentional refactors; outperforms prose rules |
| **Lightweight ADRs** | Key or irreversible design trade-offs cold sessions would otherwise re-litigate | Must stay short (1 page) to avoid doc bloat |
| **Failure-Driven Harness Iteration** | Recurring agent mistakes across sessions | Small post-failure investment to fix a test, linter, or doc instead of re-prompting |
| **Non-Lintable Coding & Error Conventions** | Error, logging, or hot-path idioms linters cannot enforce (reference tool configs for lintable style/naming) | Keep to a few bullets so it never becomes a prose style guide |

## 3. 🧪 Verification & Testing

| Practice | Best For | Trade-Off |
| :--- | :--- | :--- |
| **Single-Command Verification Harness** | Every repo needing fast, deterministic agent self-correction with actionable failure output | Needs curation so runtime stays fast enough for edit-test loops |
| **TDD vs. Verify-After** | TDD for well-specified logic/bugs; verify-after for exploratory spikes | Strict TDD slows exploratory work; verify-after risks weak assertions |
| **Characterization Tests** | Undocumented legacy code prior to refactoring | Temporarily locks in quirky existing behavior; prevents silent regressions |
| **Unmocked Local Adapter / Container Integration** | I/O boundaries, DBs, HTTP services, and CLI subprocesses | Slower than mocked unit tests; catches real integration failures |
| **Schema / Consumer Contract Tests** | Producer/consumer boundaries (OpenAPI, JSON Schema, Protobuf) | Shared schema/contract upkeep; blocks silent breaking changes across sides |
| **Golden / Replay Fixtures** | Parsers, renderers, compilers, and deterministic transform outputs | Snapshot churn on intentional format changes; catches subtle regressions |
| **Property-Based / Fuzz Testing** | Parsers, serializers, math/DSP, and wide input domains | Harder generator authoring; uncovers edge cases examples miss |
| **Mutation Testing Gate** | Critical business logic prone to hollow/over-mocked tests (`Stryker`, `Pitest`, `cargo-mutants`, `mutmut`) | Slow on full repos; scope to changed modules or CI |
| **Fresh-Context Review & Test-Tampering Guardrail** | Multi-file changes or risky refactors (clean-context diff review against spec; flag edits to existing test assertions for human review) | Extra review turn; prevents confirmation bias and weakened assertions |
| **Target-Env Staging Smoke Checks** | Software deployed outside the dev workspace (containers, cloud, hardware) | Requires isolated staging target; prevents production-only surprises |

## 4. 🚀 Delivery, Change & Safety Gates

| Practice | Best For | Trade-Off |
| :--- | :--- | :--- |
| **Atomic Trunk Increments & Known-Good Checkpoints** | Keeping blast radius small and reverting cleanly instead of prompting out of broken multi-file state | Requires discipline to split large changes into small commits |
| **Expand-Contract Migrations & Feature Flags** | Evolving DB schemas or public APIs without breaking one-shot cutovers | Short-lived dual-schema or flag cleanup overhead |
| **Three-Tier Action Boundaries (`Always` / `Ask` / `Never`)** | Repos with shared envs, deployments, hardware, or sensitive data | Needs periodic updates as tooling evolves; removes ambiguity on risky actions |
| **Dry-Run Defaults & Explicit Live Flags** | Deployment, migration, and destructive maintenance scripts | Small CLI boilerplate; prevents accidental live mutations |
| **Idempotent Scripts & Reproducible Environments** | Setup, migration, and build flows (lockfiles, pinned toolchains, devcontainers/Nix) | Environment config upkeep; ensures cold sessions hit identical state |
| **Artifact / Bundle Allowlists & Rollback Runbooks** | Published packages, containers (`.dockerignore`), and release pipelines | Allowlist maintenance on new build outputs; prevents leaking dev/test files |
| **Trust-Boundary & Dependency Pinning (Defense in Depth)** | External inputs, third-party packages, and layered runtime/auth isolation | Periodic lockfile/dependency bump maintenance; reduces supply-chain and boundary drift |
| **Structured Observability & Health Probes** | Deployed services needing verifiable runtime health and actionable diagnostics | Instrumentation setup; enables fast root-cause triage in staging/production |

---

## 📝 Minimal `.agents/supernature.md` Outline

Keep `.agents/supernature.md` skill-internal and concise—treat it as an **audit index** where every active practice points to its project-level anchor (`AGENTS.md`, `docs/`, config, test/CI, or planning template) rather than duplicating configs or hiding active rules only in `.agents/supernature.md`:

```markdown
# 🎯 Engineering Practices
- **Sources:** [AGENTS.md](../AGENTS.md), [README.md](../README.md), `<build/lint/test configs>`
- **Problem Framing & Decomposition:** <active practice + project anchor, or N/A>
- **Design, Boundaries & Decisions:** <views, invariants, non-lintable idioms + project anchor, or N/A>
- **Verification & Testing:** <single-command harness, test tiers + config/CI anchor, or N/A>
- **Delivery, Change & Safety Gates:** <release gate, action boundaries, rollback + script/doc anchor, or N/A>
```
