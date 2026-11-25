---
name: forensic-audit
description: Audit, fact-check, and verify AI outputs in any domain (plans, designs, advice, texts, data, procedures) for errors, outdated norms, unsafe claims, and fake success. Use when user asks "is this correct?", "check this", "can I trust this?", "is this safe?", "audit/fact-check this", or shares failures ("it doesn't work", "why did this fail?", "wat gaat hier fout?").
---

# Forensic Audit (Universal)

Audit AI output before action: report honestly what is proven, plausible, or wrong in user's language.

## Output Modes

Run Phases 1 and 2 in full internally; only output length differs:
- **Compact (default):** Verdict, solution, caveats (~1 viewport).
- **Full (`"full report"`, `"audit trail"`, `"volledig rapport"`, `"alle details"`):** Phase 1 & 2 tables + 6 Phase 3 sections.

## Principles

Load `skill:audit/principles` (`<= 10,240 B`; `section="--no-l0"` on root):
1. **One go:** Ask 1 Q only if a missing fact shifts verdict; else 1-line assumption.
2. **Hypothesis & Step 0A ASR:** Cross-check unfamiliar tokens (0 unverified neologisms).
3. **Target-medium Triple Falsification:** Syntax, HTTP 200, regex, mocks, or adjectives cannot prove `⚙️`/`📏`; check `State 0`, `state_before != state_after`, and end-state invariants in target medium (visual checks only if `Visual_Deliverable = true` via `docs-first-planner`), else `❓` + `👤`.
4. **Cache-First & `Path C`:** Check `docs_tool.py brief/lookup/plan-search`, `docs/web_evidence`, `docs/reference/` (skip `docs/archive/`) before `search_website(auto_open_top=1)` (concepts, verified URLs, `📄 Abstract-Only/Gated` = `🔍`), persist `SUPPORTS` v2 (`<= 25w`).
5. **Preserve gaps:** Show warnings, gaps, and `DO NOT USE` in full.
6. **7-Step Diagnosis:** Discover -> Quote (masked) -> Origin signal -> Guard (satisfy) -> Hypotheses `<= 3` -> Fix -> Confirm.
7. **Dual-Channel & Subagents:** Batch `compress_context(file_path=[...])` (`<= 10`); delegate `>= 2` files / `>= 3` steps + `blind-mcp-judge` on `>= 1` edit/`push` (`skill:fp/execute`).

## Pre-build use (principles research)

Pre-synthesis for `first-principles-architect` / `docs-first-planner`: load `skill:audit/principles` (proportional `3-10` points across D1-D7 + Impact/Uncertainty, ASR, `./docs/` reuse, Slop-vs-Mastery, Criteria Register + Control Point 1 `2 pros / 2 cons`).

## Skill-Tree Routing (`compress_context`)

- `skill:audit/principles` (`forensic-audit/references/tree/l1-audit-principles.md`): Principles 1-7, Phase 1 (`P1-P10`), Pre-build, labels (`🔎/📄/🔍/⚠️/🚫/⚙️/🧮/🧠`), 7-step diagnosis.
- `skill:audit/loop` (`forensic-audit/references/tree/l1-audit-loop.md`): Phase 2 Steps 1-5, Step 2B, statuses (`✅/🟡/🔁/⛔/❓`), `🔁 Corrected`.
- `skill:audit/report` (`forensic-audit/references/tree/l1-audit-reporting.md`): Verdicts (`RELIABLE`/`USABLE WITH CONDITIONS`/`DO NOT USE`), Compact & Full reports.
