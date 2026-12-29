---
name: meta-skill-compiler
description: Compiles recurring or quality-sensitive workflows into a 3-layer >8.5 domain skill (SKILL.md + references/ + scripts/) with security-gate validation and blind review, or runs 'audit-skills' sweeps. Trigger on >=3x tasks, <8.5 score, multi-session projects, or 'audit-skills'. NOT_WHEN: one-off Q&A, minor bugfix, or covered tasks.
---

# Meta-Skill Compiler (>8.5)

Router for `skill:planner/skill-compiler` (Phase 0.5/1 of `docs-first-planner`).

## Activation

Load `compress_context(file_path="skill:planner/skill-compiler")` (`--no-l0` on root; omit on subagents).

## Hard Gates

1. **Rule-of-3:** Compile if `>= 3x`, prior `< 8.5`, or multi-session; else run inline.
2. **Builder != Judge:** Read-only `blind-mcp-judge` (`>= 3` flaws before `1-10` score).
3. **No Blind Mutation:** Never overwrite `SKILL.md`; log to `learnings.md`, ask approval before promotion.
4. **Security Gate:** Run `python -B skills/docs-first-planner/scripts/security_gate.py <skills|domain-skills>/<domain>` (`exit 0`) pre-sync.

## Modes

- **Mode A (Compile / Enrich):** Deduplicate across `skills/`, `domain-skills/` (`domain-tree`), global skills, and `library-tree`; build 3-layer package (`compiled_domain: true`) via `skills/docs-first-planner/references/skill-blueprint.md` (hidden planner-routed in `domain-skills/<domain>/` + `index.md`; visible in `skills/<domain>/`), run `security_gate.py`, sync (plugin `domain-skills/` for hidden; `.agents/skills/`, `~/.gemini/config/skills/`, `~/.claude/skills/` for visible), and execute.
- **Mode B (`audit-skills`):** Report unused skills, stale versions, and unprocessed `learnings.md` across `skills/*/` and `domain-skills/*/`; move to `skills/_archive/` only after approval.
