---
name: meta-skill-compiler
description: Compiles quality-sensitive or recurring workflows into a 3-layer >8.5 domain skill (SKILL.md + references/ + scripts/) with security-gate validation, model-tiering, and blind verification, or runs an 'audit-skills' lifecycle sweep. Trigger on recurring domain tasks (>=3x), prior score <8.5, multi-session projects, or 'audit-skills'. NOT_WHEN: one-off simple question, minor typo/bugfix, or a task already covered by an active domain skill.
---

# Meta-Skill Compiler (>8.5 Hardened Architecture)

Standalone router for the progressive tree leaf `skill:planner/skill-compiler` (also activated automatically at Phase 0.5/1 of `docs-first-planner`).

## Mandatory Activation

Load the full protocol via `compress_context(file_path="skill:planner/skill-compiler")` (pass `section="--no-l0"` on root calls where L0 is pinned; omit on isolated subagents).

## Summary of Hard Gates

1. **Rule-of-3 Threshold:** Compile only if recurring `>= 3x`, prior output `< 8.5`, or multi-session project; otherwise run inline.
2. **Builder != Judge:** Isolated read-only `blind-mcp-judge` (frontier model), `>= 3` flaws before `1-10` score.
3. **No Blind Mutation:** Never silently overwrite an existing `SKILL.md`; log to `learnings.md` and ask approval before promotion.
4. **Zero-Trust Security Gate:** Run `python -B skills/docs-first-planner/scripts/security_gate.py skills/<domain>` (`exit 0` required) before cross-client sync (`.agents/skills/`, `~/.gemini/config/skills/`, `~/.claude/skills/`) or activation.

## Modes

- **Mode A (Compile / Enrich):** Deduplicate across local/global skills + `library-tree` (handling local compiled, core, global-only, and `library-tree` leaves distinctly), generate 3-layer package (`compiled_domain: true`) from `skills/docs-first-planner/references/skill-blueprint.md`, run `security_gate.py`, sync, and execute.
- **Mode B (`audit-skills` Sweep):** Report unused skills, outdated tool/engine versions, and unprocessed `learnings.md`; archive to `skills/_archive/` only after user approval.
