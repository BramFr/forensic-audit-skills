---
name: <domain-name>
compiled_domain: true
description: "<What this skill does + concrete triggers/extensions>. NOT_WHEN: <When NOT to load, e.g. one-off simple fixes or unrelated domains>."
---

# <Domain Name> (>8.5 Protocol)

## 1. Spec-First & Negative Constraints
- Lock hard acceptance criteria, scale/budgets, and forbidden patterns ("AI slop") before execution.
- Read `references/rubric.md` and `learnings.md`.

## 2. Model-Tiering & Execution
- **Builder (Workhorse):** Use the configured workhorse model for implementation and iterative fixes.
- **Judge (Frontier):** Use the configured frontier model exclusively for the blind final audit.

## 3. Dual Verification Gate
1. **Deterministic Check (Required for verifiable domains):** Run `scripts/verify.py` or the project test suite (`exit 0` required before judging). For non-trivial `.py` logic in Wave 1/pre-PR, run `skills/docs-first-planner/scripts/verify_ledger.py <target> <test> --root <dir> --ledger <file>` (default `--min-score 60`; 0 tokens on `HOLDS`/`SKIPPED`; 1-line fail-only on `PARTIAL`/`UNPROVEN`/`STALE`/`BROKEN`; check staleness via `--check-stale`).
2. **Blind Subagent Audit (`blind-mcp-judge`):** Invoke an isolated read-only subagent (zero build history) with only:
   - Original requirement + `references/rubric.md`
   - Produced target-medium artifact or verification log
   - Instruction: find at least 3 concrete defects before assigning a score (`1-10`).

## 4. Circuit Breaker & Honest Delivery (Max 3 Rounds)
- Score < 8.5 or blocking defect? Fix only the cited defects and repeat Step 3 (max 3 rounds).
- Score >= 8.5 (or 3 rounds reached)? Deliver with:
  1. **Verification Proof:** Which deterministic or perceptual checks passed (`exit 0`).
  2. **Negative Declaration:** What could *not* be tested automatically (manual check required).
  3. **Learnings:** Append new pitfalls to `learnings.md` (never mutate `SKILL.md` without user approval).
