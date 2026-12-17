# Domain Constraints Template (`./docs/constraints/`)

Use for recurring subsystem or cross-cutting "do not" rules so root routers (`GEMINI.md`, `CLAUDE.md`, `AGENTS.md`) and `./docs/reference/` stay clean. One unnumbered file per domain (`<domain>.md`, never `NN-*.md` so `docs_tool.py` does not require plan frontmatter) + optional cross-cutting files (e.g. `performance.md`, `safety.md`) — no intermediate `do-not-use.md` hop.

## 1. File Format (`./docs/constraints/<domain>.md`)

`compress_context` directory mode extracts **only** YAML frontmatter (`title`, `summary`, `tags`) and `#schema:` / Markdown tables (`>= 2` rows or `>= 4` cols; prefer `#schema:` directly; prose/bullets/fences outside tables are skipped):
- **Inline YAML `tags` only:** Single-line `tags: [a, b, c]` (multi-line YAML lists are not matched).
- **Full rule in cols 1..3:** Partial row matches on `>= 4`-col tables project non-matching rows to `topic|do_not|do_instead`, dropping only `check`.
- **No tag collisions:** Avoid cross-cutting words (e.g. `performance`) in unrelated domain files, or use explicit batch `file_path=["docs/constraints/<domain>.md", "docs/constraints/<cross-cutting>.md"]`.

```markdown
---
title: <Domain> Constraints
summary: Hard do-not rules and required replacements for <domain>.
tags: [<domain>, <synonym-1>, <synonym-2>]
---
# <Domain> Constraints

#schema:topic|do_not|do_instead|check
<Topic A>|<Forbidden pattern>|<Required replacement>|check_constraints --<domain>
```

## 2. 1-Hop Root Router Block & Deterministic Guard

Add only this router block to root rules (0 domain rules in root):
```markdown
## Domain Constraints (Mandatory Before Edits)
Before editing a subsystem, load constraints in 1 call:
- `compress_context(file_path="docs/constraints", filter_query="<domain> <cross-cutting>")` (pass loaded rules to subagents).
- Run `scripts/check_constraints.<ext>` after edits.
```

Encode every measurable prohibition in a local read-only guard (`scripts/check_constraints.<ext>`) and optionally wire it to the post-edit hook (Antigravity/Gemini: JSON + exit `0`; Claude: exit `2` to block) so missed reads are still caught outside LLM memory.
