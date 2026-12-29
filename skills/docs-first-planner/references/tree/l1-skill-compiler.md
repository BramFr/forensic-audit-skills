# L1 Meta-Skill Compiler (>8.5 Hardened Architecture)

Phase 0.5/1 leaf for `docs-first-planner` & `meta-skill-compiler`. Compiles recurring/quality-sensitive workflows into 3-layer domain skills or runs `audit-skills` sweeps.

## Critical Gates (Mandatory)

1. **Rule-of-3:** Compile if >= 1 holds: `(a)` recurs >= 3x, `(b)` prior score < 8.5, `(c)` multi-session. Else run inline.
2. **Builder != Judge:** Read-only `blind-mcp-judge` (frontier model) requiring >= 3 flaws before `1-10` score.
3. **No Blind Mutation:** Never overwrite `SKILL.md`; append to `<skill-dir>/learnings.md` (`skills/` or `domain-skills/`) and ask approval before promotion.
4. **Security Gate:** Run `python -B skills/docs-first-planner/scripts/security_gate.py <skills|domain-skills>/<domain>` (`exit 0`) pre-sync.

## Phase 0.5 Immediate Compile Exception

Runs at `docs-first-planner` start (skip Tier 0 Q&A unless `audit-skills`). On Rule-of-3, compile (`compiled_domain: true`), pass `security_gate.py`, sync, and load pre-Phase 4. Hold `./docs/{feature,bugs,structure,reference}/` until approval; never blindly mutate `SKILL.md`.

## Mode A: Compile / Enrich Domain Skill

1. **Inventory & Deduplicate:** Scan `skills/`, `domain-skills/` (`domain-tree`), `.agents/skills/`, `~/.gemini/config/skills/`, `~/.claude/skills/`, `library-tree`:
   - *Local compiled (`<skills|domain-skills>/<domain>/SKILL.md` + `NOT_WHEN:`):* read, append `learnings.md`, jump to Step 4.
   - *Core (`docs-first-planner`, `forensic-*`, `first-principles-architect`):* use directly (skip Step 4).
   - *Global-only:* use inline; mirror only with approval.
   - *`library:<cat>/<id>`:* load inline via `compress_context` (no `learnings.md`/`security_gate.py`).
2. **Abstract & Route:** Neutral kebab-case `<domain>`; set `compiled_domain: true`, `when`, `NOT_WHEN:` in YAML `description`. Put planner-routed hidden skills in `domain-skills/<domain>/` + `index.md`; visible skills in `skills/<domain>/`.
3. **3-Layer Package** (`references/skill-blueprint.md`): `SKILL.md` (`<= 4,000 B`), `references/rubric.md`, `scripts/verify.py` (`exit 0`), `learnings.md`.
4. **Gate, Sync & Load:** Run `security_gate.py` (`exit 0`). Sync hidden `domain-skills/` to plugin `domain-skills/` and load via `domain:<domain>`; sync visible `skills/<domain>/` to `.agents/skills/<domain>/` + global dirs; read `SKILL.md` and run.

## Mode B: Sweep (`audit-skills`)

Scan `skills/*/` and `domain-skills/*/` for unused skills, stale versions, and unprocessed `learnings.md`. Move to `skills/_archive/` only after approval.
