---
name: first-principles-architect
description: First-principles research, intake, and design engine for any domain. Use when building, designing, calibrating, optimising, or reworking any system where parameters, constraints, and side effects govern outcomes. Researches D1-D7 with live sources and forensic-audit, runs intake and analysis, verifies outcomes, and delivers cleanly. Use docs-first-planner for ./docs plans, or forensic-audit to audit existing outputs.
---

# First-Principles Architect

Turn a wish into a researched, verified deliverable scaled by **Risk Tier (`Tier 0..3`)**: separate goal from examples (`Intent-vs-Example`), reuse `./docs/web_evidence/` and `./docs/reference/`, verify `D1..D7`, and deliver cleanly. Pass `section="--no-l0"` on root `compress_context("skill:...")` calls when `L0` is pinned; omit on isolated subagents.

## Where This Skill Fits

| Goal | Skill |
| --- | --- |
| Built/calibrated deliverable without `./docs` tracking | **this skill** |
| Plan tracked in `./docs` (Tier-scaled tree & `D1..D7`) | `docs-first-planner` |
| Existing output checked or failure fixed (Principle 6) | `forensic-audit` |
| Security review | `forensic-security-audit` |

## Dual-Anchor & 7 Universal Dimensions (`D1..D7`)

Derive mechanisms, vocabulary, and metrics from request + sources without unrelated domain priors. Pair anchors (`WBS`, `HTN`, `Hoare continuity`, `Triple Falsification Oracle`, `LBYL`, `Hick's Law`) with plain checks (`skill:fp/intake`). Apply visual checks only if `Visual_Deliverable = true` (`docs-first-planner`).
`D1` Baseline | `D2` Target | `D3` Hard constraints | `D4` Failure modes | `D5` System dynamics | `D6` Resource budget | `D7` Reversibility.

## Phase 0: Principles research (always, whatever the request)

Keep Phases 0-1 silent in chat (tables only on `"full report"`), scaled by `Tier 0..3`:
- **Steps 0A-0C (`skill:fp/intake`, `skill:evidence/self-learning`):** ASR Gate, `Intent-vs-Example`, Premise-Refutation, Cache-Before-Search (`docs_tool.py brief/lookup/plan-search`, skip `docs/archive/`), `Measure > Derive > Ask`, `Goal-Alignment`, `Plan A -> B -> C`; Tier 3 adds 5 meta-queries, `15-20` facets, `4-Axis`, and 5-Front `L0..L6` tree (13 Qs, 6 leaf criteria, cross-branch pruning).
- **Step 0D (`skill:fp/dimensions`, `skill:audit/principles`):** D1-D7 + 3 lenses + proportional risk points (`<= 8` uncached `search_website(auto_open_top=1)` batch), Slop-vs-Mastery, 3-Fold Gap Check, Control Point 1 (`2 pros / 2 cons`).

## Phases 1-3 Routing (`compress_context`)

- **Phase 1 (`skill:fp/grill`):** Tier-scaled `user-only`/`Route A/B/C` questions (`0-2` T1, `0-5` T2, `3-10` T3; `3-5` options, `(Recommended)` first + Control Point 2).
- **Phase 2-2.5 (`skill:fp/dimensions`):** Simplicity Ladder (carrier/deps), 8-part analysis, Master-Spec Gate, Gates A/B.
- **Phase 3 (`skill:fp/execute`):** 2-wave subagents, `Compact-First`, Triple Falsification Oracle, `blind-mcp-judge` (`>= 1` edit/`push`), `retro` harvest, Honest Report.
- **Skill-Library (Zero-NPX):** `library-tree` (`library:<cat>/<skill>`, `library:search`) via `compress_context`.
