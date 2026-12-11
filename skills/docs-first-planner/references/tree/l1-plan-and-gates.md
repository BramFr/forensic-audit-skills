# L1 Plan Check & Evidence/Oracle Gates (Phase 4)

Phase 4 Plan Check criteria and pre-persist gates. For execution, waves, blind judging, and reporting (Phases 8-11), load `skill:fp/execute`.

## Critical Section: Phase 4 Plan Check & Master-Spec Gate

- **Master-Spec Gate:** On *"beslis jij"*, *"you decide"*, or brief T3 requests, lock `(Recommended)` defaults and expand **4-Axis Matrix** + **`L4..L6` leaf specs** (+ visual blueprint only if `Visual_Deliverable = true`) pre-approval; never write `./docs/adr/` or `./docs/GLOSSARY.md` silently without the **Plain-Language Confirmation Gate**.
- **Tier Coverage:**
  - `Tier 1`: target files, `Measure > Derive` baseline, `Out:`, smallest safe fix, `Check:` lines (skip `L0..L6`/4-Axis/facets).
  - `Tier 2`: `L1..L2` structure, `3-10` real risks (0 filler), `Plan A -> B -> C`, `Out` + `shortcut:`, `Check:` / evidence classes.
  - `Tier 3`: `D1-D7`, 5-Front `L4..L6` tree (13 Qs, 6 leaf criteria, cross-branch pruning, `./docs/structure/` `Goal-Alignment`, 3-Fold Gap Check), `End-State N -> Start-State N+1` (`state_before != state_after`), Zero-Adjective Law, 4 safeguards.
- **Controls & Plain-Language Confirmation Gate:** Map `#schema:req|ac|evidence_class|reality_var|plan_A_B_C`, fill `Out` + `shortcut:`, wire *selection -> validation -> sub-settings -> execution*. Confirm Control Points 1 & 2 (`2 pros / 2 cons`), Simplicity Ladder, Step 2B currency, post-2-Stage-FP findings, bug blast-radius/guard/opposite test, `👤` gates, `retro`. Present a slim summary in everyday, non-specialist language (translate internal fields like scope, why, risks, and lessons into plain sentences): (1) what is planned & why, (2) any proposed `./docs/GLOSSARY.md` updates (exact term verbatim + 1-line plain meaning), and (3) any optional decision record `./docs/adr/NN-slug.md` (only on genuine, hard-to-reverse trade-offs, naming the trade-off in 1 line; skip on `T0`/`T1`; never write unapproved) -> single approval (`"akkoord"`, `"approved"`, `"go"`).

## Gate 9 — 6 Evidence Classes & Triple Falsification Oracle

- Classes: `⚙️ Executed` | `📏 Measured` | `🔎 Sourced` | `🧮 Calculated` | `🧠 Reasoned` | `👤 User-verified` (`📄 Abstract-Only/Gated` = `🔍` beyond preview; `claim > evidence -> ❓` + `👤`).
- **Triple Falsification Oracle:** Every AC is falsifiable in target medium via `state_before != state_after` + invariants across 3 states:
  1. **Baseline (`State 0`):** Initial state, capacity, prerequisites hold.
  2. **Transition (`state_before != state_after`):** Steps yield measurable, non-placebo delta without regressions.
  3. **End-State Invariants:** Output meets domain norms, safety bounds, negative guards (`Visual_Deliverable = true` for visual checks).

## Gate 8 & 10 — Pre-Persist Hygiene & Clean Surface

Hold `./docs/{feature,bugs,reference,structure,adr}/` and `./docs/GLOSSARY.md` pre-approval (except `Path C` `🔎` v2 rows in `web_evidence/` or failed regression checks). Batch `compress_context(file_path=[...])` (`<= 10`/call). Keep audit badges (`🔎`, `⚙️`, `Ref-ID`) in `./docs/` and Phase 11 Report, off user deliverables.
