# L1 Dimensions, 8-Part Analysis & Gates (Step 0D, Phases 2-3)

Shared with `skills/first-principles-architect/SKILL.md`. Phases 0-1 live in `skill:fp/intake` & `skill:fp/grill`. Skip `D1-D7`/`15-20` on `T0/1`; gaps on `T2`, full on `T3`.

## Critical Section: Step 0D, 3 Lenses & D1-D7

Research **D1-D7** (`>= 1` query/dim on T3; gaps on T2) across induced roles and 3 lenses:
- 🛡️ **Safety / Law:** Physical, biological, cognitive, legal, financial, or irreversible harm?
- ⭐ **Best-in-Class & Slop-vs-Mastery:** Top-1% benchmarks (`>10k stars`, Step 2B) -> `#schema:aspect|slop_antipattern|top_1pct_mechanism|measurable_parameter|target_medium_oracle`. Choose the highest-leverage medium before building; calibrate contrast/lighting explicitly when rendering, and self-check against your `8+/10` rubric pre-handoff.
- 😈 **Red-Team:** Check Step 2B withdrawal/supersession at $t$, binding law vs guideline, stubs. Run `2-Stage FP Filter`, prune `node_a_id <-> node_b_id`, run **3-Fold Gap Check** (gaps, skipped Qs, contradictions).

**D1-D7:** **D1 Baseline** (state, metrics) | **D2 Target** (objective & experienced norms) | **D3 Constraints** (physical, cognitive, legal, safety limits) | **D4 Failure modes** (breaking points, early warnings) | **D5 Dynamics** (coupled shifts, side effects) | **D6 Budget** (time, capacity, cost) | **D7 Reversibility** (one-way steps, sequence, rollback).

Bundle uncached queries (`<= 8` in `1` `search_website(auto_open_top=1)` batch; `> 8` -> MCP subagent; `skill:execution/shared`); log **Control Point 1** (`2 pros / 2 cons`).

## Phase 2: 8-Part Analysis & Gates

Use subject metrics (`<details>` for long tables). Apply **Simplicity Ladder** to carrier/deps (keeping domain rigor): *YAGNI -> DRY -> standard -> built-in -> existing -> minimal + `LBYL`*.
1. **First principles:** Physical, chemical, economic, legal, cognitive, or math mechanism.
2. **Zero-Adjective Law:** Measurable specs (`value + unit + Ref-ID + date`).
3. **Input audit:** Ratio-shift degradation & isolation (safeguard 1).
4. **Causal chain & `Plan A -> B -> C`:** *Choice -> params -> execution*, `End-State N -> Start-State N+1`, **Control Point 2** (`Node` + `Ref-ID`), 0 duplicate boilerplate.
5. **Ergonomics:** Modality, legibility, hierarchy (`Visual_Deliverable = true` for visual rules).
6. **Scalability:** Yield on throughput/density (safeguard 3).
7. **Breaking points:** Load/handoff failures + early warnings.
8. **Falsification:** Misconception refuted by Step 2B (`Ref-ID`).

Gates: *Master-Spec Gate* (*"beslis jij"*/brief T3 locks `(Recommended)` + `4-Axis`/`L4..L6`/matrices); *Gate A* loops on D3-D6 breach or resets Phase 1 on deadlock; *Gate B* suggests upgrades. Next: `skill:fp/gates`, `skill:fp/execute`.
