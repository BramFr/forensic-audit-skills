# L1 Intake, Dual-Anchor & 5-Front Tree (Phases 0-1.5)

Scale by Risk Tier (`T0..T3`; `skills/first-principles-architect/SKILL.md` wins): skip `L0..L6`/facets on `T0/1`, `L1..L2` on `T2`, full `L0..L6` + 13 Qs on `T3`.

## Critical: Dual-Anchor Principle

Pair checks with anchor tags:
- **100% scope, 0 overlap (`WBS`):** Split `L1` branches to `L4..L6` executable leaves with 0 open choices.
- **Split + prune (`HTN`):** Prune colliding leaves (`node_a_id <-> node_b_id`) pre-build in `./docs/{reference,structure}/`.
- **Verified handoff (`Hoare`):** Stage `N` verified end state (`state_before != state_after`) = `N+1` precondition (visual only if `Visual_Deliverable = true`).
- **Triple falsification:** Verify `State 0`, `state_before != state_after`, and end-state invariants.
- **Preconditions & choices (`LBYL`, `Hick's Law`):** Check preconditions first; `3-5` options (`(Recommended)` first).

## `#schema:` Contracts (Phases 0-1.5)

- **Phase 0 Intent:** `#schema:field|value` -> `Risk_Tier`, `ASR_Disambiguation_Check`, `Core_Goal_and_Entity`, `Premise_Refutation_Check`, `Implicit_Archetype_Deconstruction`, `Illustrative_Examples_Hypothesis`, `Operator_Modality_and_Audience_Depth`, `Outcome`, `Deliverable`, `Visual_Deliverable`, `Stakeholders`, `Hard_constraints`, `Unknowns_{measurable|derivable|user_only}`. Run `Step 0A ASR`, `Intent-vs-Example`, refute false premises pre-tree.
- **Phase 0.5/1 Reality (`Measure > Derive > Ask`):** Run `skill:planner/skill-compiler` (`T1..T3`/`audit-skills`) & `library-tree`/`library:search` (honor `not_when`). Log `#schema:variable|value|origin|certainty` (`measured|derived|asked`; `⚙️/📏/🔎/🧮/🧠/👤/❓`). Check `./docs` (`skill:execution/shared`), `git log/diff`, `docs_tool.py check/verify`, `structure/` `Goal-Alignment`, `Check:`, `security/`. Pre-approval: `Path C` `🔎` (`<= 25w`) in `web_evidence/` & Phase 0.5 skills; `shortcut: <boundary>, <review_trigger>`.
- **Phase 1.5 Research (`T2/T3`):** Cache + `search_website(auto_open_top=1)` on factual/norm/schema gaps pre-Grill; `T3` adds 5 meta-queries (*guide, failures, regulation, best-in-class, debates*) -> `#schema:discipline|role|primary_source_type|typical_failure`, `15-20` facets, `#schema:body|host|tier|scope`, **4-Axis** (`substrate_hardware|env_load_delta|governing_mechanism|master_edge`), **Slop-vs-Mastery**, 4 safeguards. Expand `#schema:node_path|depth_L0_L6|q1_to_13_status|value_unit_source_date_ref_id|measurable_criterion|leaf_status` (5 Fronts, 13 Qs, 6 Leaves), `node_a_id <-> node_b_id`, 3-Fold Gap Check, `#schema:req|ac|evidence_class|reality_var|plan_A_B_C`.
- **Hook-Enforced Craft & Medium Gate (`hooks/_research_gate.py`):** Every new substantive prompt resets the gate and injects one compact `PreInvocation` directive; `PreToolUse` blocks mutations/`exit_plan_mode`/shell writes (and `Stop` nudges once on unresearched answers) until 1 batched `search_website(auto_open_top=1)` completes (`3-4` clean English queries, `4-6` domain terms, zero meta or ambiguous collision words): (1) best-in-class medium & first principles, (2) amateur mistakes vs top-1% craft, (3) measurable `8+/10` rubric & bottleneck. Rewrite once on off-domain/noisy hits; on `<7/10` critique, research that exact weak spot.
