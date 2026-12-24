# 📋 `.planning/README.md` Template

Records **Archival** and **Roadmap** decisions at the top (so cold sessions can distinguish an intentional `Roadmap: None` opt-out from an unconfigured setup) and keeps a monotonic next-ID terminator row at the bottom of `## Open Plans`.

```markdown
# 📋 Planning

- **Stateless `1:1` index:** Open `P<NN>-<slug>.md` files match `## Open Plans` `1:1` (no `Status:` or `Progress:` fields inside plan files).
- **Archival:** <Delete finished plan on close | Log summary in `.planning/archive.md` and delete plan | Move finished plan to `.planning/archive/<YYYY>-W<NN>/`> and remove its row from `## Open Plans`.
- **Roadmap:** <Active below (cite bare `P<NN>` IDs; sync on close) | None>.

## Roadmap
*(Include only when `Roadmap` is active; omit section when `Roadmap: None`)*
- **Now:** `P01` — <current focus>
- **Next:** <upcoming focus>
- **Later:** <future focus>

## Open Plans

| Plan | Summary |
| :--- | :--- |
| `P01` | *(next ID)* |

## Plan Template

<Chosen plan template(s) — e.g., `Compact` alone or `Compact` + `Full` from `templates.md` — hooked into project practices and `supernature` checks>
```
