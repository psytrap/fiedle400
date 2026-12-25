# 📋 Rolling `PLAN.md` Template

Addressable single-file queue designed to pair with native agent `/plan <id>` without duplicating in-session execution steps.

```markdown
# 📋 Plan

Addressable queue for `/plan <id>`. Delete finished items on close; add indented sub-bullets only when an item needs explicit constraints or handoff notes.

- `P01` — <Title> — <Short description>
- `P02` — <Title> — <Short description>
- `P03` *(next ID)*
```

## 🔗 Matching `AGENTS.md` Rule

Inside the fenced `<!-- supernature:start -->` block in `AGENTS.md`:

```markdown
- Track work items in `PLAN.md`; run `/plan <id>` to plan an item and delete it on close.
```
