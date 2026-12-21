# L1 Meta-Skill Compiler (>8.5 Hardened Architecture)

Early-activation leaf (`Phase 0.5/1`) for `docs-first-planner` and `meta-skill-compiler`. Compiles recurring/quality-sensitive workflows into 3-layer domain skills or runs `audit-skills` sweeps.

## Critical Gates (Mandatory)

1. **Rule-of-3:** Compile only if >= 1 holds: `(a)` recurs >= 3x, `(b)` prior score < 8.5, or `(c)` multi-session project. Else run inline (0 skill creation).
2. **Builder != Judge:** Never self-judge; invoke read-only `blind-mcp-judge` (frontier model) requiring >= 3 flaws before `1-10` score.
3. **No Blind Mutation:** Never silently overwrite existing `SKILL.md`; append to `skills/<domain>/learnings.md` and ask approval before promotion.
4. **Security Gate:** Run `python -B skills/docs-first-planner/scripts/security_gate.py skills/<domain>` (`exit 0`) before sync/activation.

## Phase 0.5 Immediate Compile Exception

Runs at `docs-first-planner` start (skip Tier 0 Q&A unless `audit-skills`). On Rule-of-3, immediately compile (`compiled_domain: true`), pass `security_gate.py`, sync, and activate pre-Phase 4. Hold `./docs/{feature,bugs,structure,reference}/` until approval; never blindly mutate existing `SKILL.md`.

## Mode A: Compile / Enrich Domain Skill

1. **Inventory & Deduplicate:** Scan `skills/`, `.agents/skills/`, `~/.gemini/config/skills/`, `~/.claude/skills/`, `library-tree`:
   - *Local compiled (`skills/<domain>/SKILL.md` + `NOT_WHEN:`):* read, append to `learnings.md`, jump to Step 4.
   - *Core framework skill (`docs-first-planner`, `forensic-*`, `first-principles-architect`):* use directly (skip Step 4).
   - *Global-only:* use inline; mirror to `skills/<domain>/` only with approval.
   - *`library:<cat>/<id>`:* load inline via `compress_context` (no `learnings.md`/`security_gate.py`).
2. **Abstract & Route:** Pick neutral kebab-case `<domain>`; set `compiled_domain: true`, `when`, and `NOT_WHEN:` in YAML `description`.
3. **Generate 3-Layer Package** (`references/skill-blueprint.md`): `skills/<domain>/SKILL.md` (`<= 4,000 B`), `references/rubric.md`, `scripts/verify.py` (`exit 0`), `learnings.md`.
4. **Gate, Sync & Activate:** Run `security_gate.py` (`exit 0`); sync byte-identically to `.agents/skills/<domain>/` + present global dirs (`~/.gemini/config/skills/`, `~/.claude/skills/`); read `SKILL.md` and execute.

## Mode B: Sweep (`audit-skills`)

Scan `skills/*/` for: (1) unused skills, (2) outdated tool/engine versions, (3) unprocessed `learnings.md`. Report findings; move to `skills/_archive/` only after approval.
