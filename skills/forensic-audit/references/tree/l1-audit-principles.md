# Forensic Audit Principles 1-7, Phase 1 & Pre-Build (`skill:audit/principles`)

Principles and Phase 1 selection for `forensic-audit`. Run Phases 1 & 2 internally in Compact and Full modes.

## Critical Section: Principles 1-7 & Evidence Labels

1. **One go:** Pause if missing input shifts verdict (jurisdiction, version, dosage, load, year); ask 1 Q first, else 1-line assumption.
2. **Hypothesis & Step 0A ASR:** Check unfamiliar tokens via workspace + `search_website(auto_open_top=1)` (0 unverified neologisms).
3. **Target-Medium Triple Falsification & 4-Axis:** Syntax, HTTP 200 stubs, regex, mocks, adjectives, uncoupled advice ignoring `4-Axis`/`node_a_id <-> node_b_id`, or leaked badges cannot establish `⚙️`/`📏`. Measure `State 0`, `state_before != state_after`, end-state invariants + negative guards (visual checks only if `Visual_Deliverable = true`), else `❓` + `👤`. Report Blind Judge outcome.
4. **Cache-First, Labels & `Path C` (`skill:evidence/self-learning`, `skill:execution/shared`):** Check `./docs` (skip `./docs/archive/`), run `<= 8` uncached `search_website(auto_open_top=1)` (`> 8` -> read-only MCP subagent), reject `ERROR:`/stubs, persist `SUPPORTS` `Path C` v2 (`<= 25w`) + `Ref-ID`. Labels: `🔎 Sourced` (opened), `📄 Abstract-Only/Gated` (`= 🔍` beyond text), `🔍 Snippet`, `⚠️ No source found` (`>= 2` queries), `🚫 Not searched`, `⚙️ Executed`, `🧮 Hand-calculated`, `🧠 Reasoned`. No search tool -> `🚫 Not searched` (`⚠️ No external sources consulted`). No runtime -> `🧮` + confirming test.
5. **Preserve gaps:** Show warnings, gaps, open points, and `DO NOT USE` in full.
6. **7-Step Diagnosis:** Discover norm (`docs_tool.py lookup` + primary law/ISO/NEN/IEC/RFC/vendor/guild; free equivalents for paid specs) -> Quote masked error -> Origin signal -> Guard (preserve) -> Hypotheses `<= 3` -> Fix (`Ref-ID` + delta) -> Confirm failure gone, guard holds, `👤` on high stakes.
7. **Dual-Channel & Subagents:** Batch `compress_context(file_path=[...])` (`<= 10`/call, `--no-l0` on root, `--signatures`); delegate via `skill:fp/execute`.

## Phase 1 Selection (`3-10` Points) & Pre-Build Use

- **Selection (0 filler):** Split real risks into **High-Impact (`P1-P5`**, crash/safety/failure) & **High-Uncertainty (`P6-P10`**, assumptions, missing sources, bounds, fake-success risk); split multi-risk items cleanly. Full table: `# | Type (Impact/Uncertainty) | Audit point | Reason (<= 10w)`.
- **Pre-Build:** Treat request as subject: `Step 0A ASR`, `./docs/` reuse, `3-10` points orthogonal to `D1-D7` (thresholds, modality, legibility, audience depth, `node_a_id <-> node_b_id`, `Intent-vs-Example`, `Premise-Refutation`, `state_before != state_after`), **Slop-vs-Mastery** (`>10k stars`/top-1%), `Path C` `🔎`, Criteria Register (`<details>`) + **Control Point 1 (`2 pros / 2 cons`)**.
