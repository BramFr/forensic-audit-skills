---
name: <domain-name>
compiled_domain: true
description: "<What this skill does + concrete triggers/extensions>. NOT_WHEN: <When NOT to load, e.g. one-off simple fixes or unrelated domains>."
---

# <Domain Name> (>8.5 Protocol)

## 1. Spec-First, Positive Allowlist & Negative Constraints
- Lock hard acceptance criteria, scale/budgets, and forbidden patterns ("AI slop") before execution.
- Read `references/rubric.md`, `references/golden_pipeline.json` (when present), and `learnings.md`.
- **Golden Pipeline Allowlist (`references/golden_pipeline.json`):** Lock the proven entrypoint per artifact type with baseline metrics (`version: 1`, `pipelines.<type>.{entrypoint, evidence_run, score, invariants}`). Any entrypoint outside this allowlist is experimental and requires explicit user approval plus 1 canary run before batch execution.
- **Historical Winner Check:** Before drafting a new runner or rebuild, compare metadata from all existing `PASS >= 8.5` runs on disk and reuse that exact entrypoint; never pick an entrypoint from recent context or a TODO note alone.
- **Physical Deprecation & `do_not_use.py`:** Move retired scripts into `tools/_deprecated/` or `scripts/_deprecated/` behind an explicit `--allow-experimental` guard. Always run `do_not_use.py read <subject>` (`<= 2,048 B` full subject list) before runs (`docs_tool.py brief --hook` is only a `<= 500 B` cross-subject recency preview and does not replace it), and persist every judge `DO_NOT_USE:` finding via `do_not_use.py append <subject> --stdin`.

## 2. Model-Tiering & Execution
- **Builder (Workhorse):** Use the configured workhorse model for implementation and iterative fixes.
- **Judge (Frontier):** Use the configured frontier model exclusively for the blind final audit.

## 3. Dual Verification Gate
1. **Deterministic Check (Required for verifiable domains):** Run `scripts/verify.py` or the project test suite (`exit 0` required before judging). **Hard Pipeline Gate (Anti-Fake-Green):** `verify.py` must exit non-zero immediately whenever the producing entrypoint is not in `golden_pipeline.json` or required baseline metrics are missing, before any batch or judge runs. For non-trivial `.py` logic in Wave 1/pre-PR, run `skills/docs-first-planner/scripts/verify_ledger.py <target> <test> --root <dir> --ledger <file>` (default `--min-score 60`; 0 tokens on `HOLDS`/`SKIPPED`; 1-line fail-only on `PARTIAL`/`UNPROVEN`/`STALE`/`BROKEN`; check staleness via `--check-stale`).
2. **Blind Subagent Audit (`blind-mcp-judge`):** Invoke an isolated read-only subagent (zero build history) with only:
   - Original requirement + `references/rubric.md`
   - Produced target-medium artifact or verification log
   - Instruction: find at least 3 concrete defects before assigning a score (`1-10`).

## 4. Circuit Breaker & Honest Delivery (Max 3 Rounds for Compiled Domain Skills)
- Note: repo Wave 2 uses `FAIL max 1 patch` (`l1-execution-handoff.md`); compiled domain skills allow up to 3 repair rounds unless the systemic circuit breaker trips first.
- **Systemic Circuit Breaker:** If `>= 2` iterations or canaries fail on the same root cause, halt patching immediately and revert to the locked `golden_pipeline` entrypoint rather than running another patch round.
- Score < 8.5 or blocking defect (single cause, round 1)? Fix only the cited defects and repeat Step 3 (max 3 rounds).
- Score >= 8.5 (or 3 rounds reached)? Deliver with:
  1. **Verification Proof:** Which deterministic or perceptual checks passed (`exit 0`).
  2. **Negative Declaration:** What could *not* be tested automatically (manual check required).
  3. **Learnings:** Append new pitfalls to `learnings.md` and `DO_NOT_USE:` findings via `do_not_use.py append <subject> --stdin` (never mutate `SKILL.md` without user approval).
