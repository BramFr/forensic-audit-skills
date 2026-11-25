---
name: docs-first-planner
description: Turn a wish, feature, bug, refactor, or design idea into an audited, approved plan in ./docs and ./docs/index.md. Runs docs check, forensic audit, D1-D7 analysis, adaptive grill, web-verified loop, and Phase 5 persist. Use when user asks to plan, feature, bug, grill me, audit first, check the docs, adhoc work, or scaffold modules. Switches to forensic-security-audit + ./docs/security on security wishes; use first-principles-architect for one-off builds without ./docs tracking.
---

# Docs-First Planner

Route changes via risk-tiered phases, keep `./docs` SSoT (skip `./docs/archive/`), scaffold `MODULE.md`, load leaves via `skill-tree` (`compress_context`; `section="--no-l0"` on root, omit on subagents). Output & `./docs` in user's language with exact YAML.

## Risk Tiers (Decide First)

| Tier | Scope | Path | Skipped |
| --- | --- | --- | --- |
| **Tier 0** | Read-only / Q&A | `Measure > Derive` + search -> answer | Tree, P1-P10, Grill, `./docs/` |
| **Tier 1** | `<= 2` files / small fix | `Measure > Derive`, `0-2` Qs, compact plan + `Check:` | `L0..L6`, facets, `P1..P10`, `structure/`/`reference/` |
| **Tier 2** | Standard feature | `L1..L2` + risks (`3-10`) + `0-5` Qs + plan (+ `web_evidence/`) | `L3..L6` padding, 15-20 facets |
| **Tier 3** | Multi-module / safety / security / visual | Full `L0..L6` + `4-Axis` + `structure/` & `reference/` | Keep safety/oracle gates |

## Flow & Boundaries

`0 Intake & Tier -> 1 Reality Discovery -> 1.5 Research & Verify -> 2 Audit -> 2.5 Conflict Gate [0-2.5 silent] -> 3 Grill <-> 3.5 Verify -> 4 Plan & Approval -> 5 Persist -> End (load skill:fp/execute only if execution requested)`

- **Silent Pre-Grill (`0-2.5`):** Run `docs_tool.py brief/lookup/plan-search` + `search_website(auto_open_top=1)` on T2/T3 factual/norm/schema claims pre-Grill; open `### Phase 3 — Grill` with 1-2 line **Pre-flight Receipt** (0 badges; tables on `"full report"`).
- **Pre-Approval `./docs` Gate:** Hold `{feature,bugs,structure,reference}/` until approval; pre-approval writes only failed checks & `Path C` `🔎` v2 rows in `./docs/web_evidence/`.
- **Routes:** *Vague:* 1 Q. *Security:* `category: security` + `forensic-security-audit`. *Bug:* `category: bug`, masked signal, 7-step P6 + guard/opposite test.

## Skill-Tree Routing (`compress_context`, `section="--no-l0"` on root)

- **Phases 0-1.5:** `skill:execution/shared`, `skill:evidence/self-learning`, `skill:fp/intake`, `skill:fp/dimensions`.
- **Phase 2:** `skill:audit/brief`, `skill:audit/principles`.
- **Phases 2.5-3.5:** `skill:fp/grill`. **Phase 4:** `skill:fp/gates`. **Phase 5:** `skill:planner/persist`.
- **Execution (if requested):** `skill:fp/execute` (`blind-mcp-judge` on `>= 1` non-trivial edit & `push`/PR).
- **Visual (`Visual_Deliverable = true` only):** `skill:visual/tree`, `skill:visual/gate`.
- **Library (Zero-NPX):** `library-tree` (`library:<cat>/<skill>`, `library:search`) via `compress_context`.
