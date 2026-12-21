---
name: docs-first-planner
description: Turn a wish, feature, bug, refactor, or design idea into an audited, approved plan in ./docs and ./docs/index.md. Runs docs check, forensic audit, D1-D7 analysis, adaptive grill, web-verified loop, and Phase 5 persist. Use when user asks to plan, feature, bug, grill me, audit first, check the docs, adhoc work, or scaffold modules. Switches to forensic-security-audit + ./docs/security on security wishes; use first-principles-architect for one-off builds without ./docs tracking.
---

# Docs-First Planner

Route via risk-tiered phases, keep `./docs` SSoT (skip `archive/`), scaffold `MODULE.md`, load leaves via `skill-tree` (`compress_context`; `--no-l0` on root). Output in user's language.

## Risk Tiers (Decide First)

| Tier | Scope | Path | Skipped |
| --- | --- | --- | --- |
| **Tier 0** | Read-only / Q&A | `Measure > Derive` + search -> answer | Tree, P1-P10, Grill, `./docs/` |
| **Tier 1** | `<= 2` files / small fix | `Measure > Derive`, `0-2` Qs, compact plan + `Check:` | `L0..L6`, facets, `P1..P10`, `structure/`/`reference/` |
| **Tier 2** | Standard feature | `L1..L2` + risks (`3-10`) + `0-5` Qs + plan (`web_evidence/`) | `L3..L6` padding, 15-20 facets |
| **Tier 3** | Multi-module / safety / security / visual | Full `L0..L6` + `4-Axis` + `structure/` & `reference/` | Keep safety/oracle gates |

## Flow & Boundaries

`0 Intake -> 0.5 Skill Check -> 1 Reality -> 1.5 Research -> 2 Audit -> 2.5 Conflict [0-2.5 silent] -> 3 Grill <-> 3.5 Verify -> 4 Plan & Approval -> 5 Persist -> End (skill:fp/execute on exec)`

- **Skill Check (`0.5`):** Load `skill:planner/skill-compiler` (`T1..T3`/`audit-skills`): scan skills + `library-tree`; on Rule-of-3, compile (`compiled_domain: true`), `security_gate.py`, sync & activate pre-Phase 4 (no blind `SKILL.md` edits).
- **Silent Pre-Grill (`0-2.5`):** Run `docs_tool.py brief/lookup/plan-search` + `search_website(auto_open_top=1)` on T2/T3 claims; open `### Phase 3 — Grill` with 1-2 line **Pre-flight Receipt** (0 badges).
- **Pre-Approval Gate:** Hold `{feature,bugs,structure,reference}/` until approval; allow only failed checks, `Path C` `🔎` (`web_evidence/`), and Phase 0.5 compiled skills.
- **Routes:** *Vague:* 1 Q. *Security:* `category: security` + `forensic-security-audit`. *Bug:* `category: bug`, masked signal, 7-step P6 + guard test.

## Skill-Tree Routing (`compress_context`, `--no-l0` on root)

- **0-1.5:** `skill:planner/skill-compiler`, `skill:execution/shared`, `skill:evidence/self-learning`, `skill:fp/intake`, `skill:fp/dimensions`.
- **2:** `skill:audit/brief`, `skill:audit/principles`. **2.5-3.5:** `skill:fp/grill`. **4:** `skill:fp/gates`. **5:** `skill:planner/persist`.
- **Exec:** `skill:fp/execute` (`blind-mcp-judge` on `>= 1` edit & `push`/PR). **Visual (`Visual_Deliverable=true`):** `skill:visual/tree`, `skill:visual/gate`. **Lib:** `library-tree` (`library:<cat>/<skill>`, `library:search`).
