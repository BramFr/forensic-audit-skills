# Forensic Audit Phase 2 Closed-Loop Execution & Statuses (`skill:audit/loop`)

Work sequentially through the selected `3-10` risk points, running all 5 steps internally per point.

## Critical Section: Phase 2 Steps 1-5

1. **Step 1 — Baseline (Before):** Separate proven facts from assumptions; record starting state, hard constraints (laws, tolerances, capacity), expected change, and pre-mortem failure modes.
2. **Step 2 — Simulation (After):** Choose the fitting archetype (*Physical/Chemical*, *Digital runtime*, *Process/Workflow*, *Quantitative/Normative*, *Adversarial/Stress*), execute it, and record measured results with method labels.
3. **Step 3 — Primary Source Check:** Pick authority (*Legal/Normative*, *Technical*, *Scientific*, *Trade/Guild*, *Safety/Audit*). Check `./docs/web_evidence/` and `./docs/reference/` first (skip `./docs/archive/`); for uncached/stale points, run `search_website(auto_open_top=1)` (`skill:execution/shared`), open primary URLs, verify cross-branch compatibility, and persist `Path C` `🔎 Sourced` rows (`<= 25w`) + `Ref-ID`.
4. **Step 4 — Red-Team & Step 2B Disconfirmation:** Test *Edge-case stress*, *Ageing/deprecation* (**Step 2B:** verify existence at $t$, binding obligation vs guideline, higher authority), *Silent failures & side effects*, *Adversarial abuse*, and *Efficiency* (**Simplicity Ladder**: YAGNI -> DRY -> built-in -> existing -> minimal + `LBYL`). Compare Before/After against Step 3 sources.
5. **Step 5 — Decide & Target-Medium Pass:**
   - *No deviation:* assign status below and continue.
   - *Deviation:* repair (redesign, tighter bounds, substitute, recalibrate, fail-closed fallback) and restart from Step 1; after 2 failed repair rounds, set `⛔ Fail-closed`.
   - *Post-build target-medium check:* Verify `State 0`, `state_before != state_after`, end-state invariants, negative guards, 0 leaked badges, and `4-Axis` + Cross-Branch matrices directly in target medium (plus visual gates only if `Visual_Deliverable = true`), recalibrating if short.

## Statuses & Counting Rule

| Status | Criteria |
| --- | --- |
| `✅ Confirmed` | No deviation, backed by `🔎 Sourced` or `⚙️ Executed` |
| `🟡 Plausible` | No deviation found, backed only by `🔍 Snippet`, `🧮`, or `🧠` |
| `🔁 Corrected` | Deviation found, repaired, and retested |
| `⛔ Fail-closed` | Cannot be made correct or safe; do not use as is |
| `❓ Unverified` | Missing input, or `⚠️ No source found` / `🚫 Not searched` with no test |

**`🔁 Corrected` rule:** On the corrected-version verdict, `🔁 Corrected` counts as `✅` when retest rests on `🔎`/`⚙️`, and as `🟡` when resting on `🔍`/`🧮`/`🧠` only.
Full-mode Phase 2 row: `| # | Type | Before | After | Source (+ status) | Red-team | Method | Status |`.
