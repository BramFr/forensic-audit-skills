# Phase 5: Persist, Status & Regression (`skill:planner/persist`)

Load post-approval (`"akkoord"`, `"approved"`, `"go"`), on status updates, or regression checks.

## Critical Section: Pre-Approval Gate & Risk-Tiered Persist

Hold `./docs/{feature,bugs,structure,reference,constraints,adr}/` and `./docs/GLOSSARY.md` untouched pre-approval (except failed regressions & `Path C` `🔎` v2 rows in `web_evidence/`):
- **T1:** `1` compact plan (`<= 3,200 B` slim) + `Check:` + `index.md` + `docs_tool.py index/check` (`web_evidence/` if searched; skip `structure/`/`reference/`).
- **T2:** `1` plan (`<= 4,500 B` slim/`<= 8,000 B` `--all`) + `index.md` (+ `web_evidence/` if searched; `reference/`/`structure/` on cross-module edges).
- **T3:** `forensic-docs` (`Wave 1` Phase A `0` overlap || `forensic-executor` -> `Phase B`, or solo plan) writes all 4 docs + `index.md` + checks in **1 `Compact-First` pass**.

## Persistence Order

1. **Plan:** Lowercase `./docs` dirs (`security` on security), `docs_tool.py next <cat>`, `plan-template.md` (`scaffold-template.md`/`security-plan-template.md`).
2. **Supporting & Zero-Orphan SSoT:** Never leave raw sources (PDFs, `.txt` emails, images) loose in the repo root outside `./docs/`: store originals unchanged in `./docs/raw_files/`, transcribe verbatim to `./docs/reference/NN-slug.md` with structured metadata (date, subject, sender/source) and bidirectional `related:` links to all connected docs. `web_evidence/` (`SUPPORTS` `Path C` v2 `<= 25w`, `tier 1..3`, `<= 4,500 B`, 4 facets, `verify --judge-pack`); `reference/` (`Ref-ID`, `#schema:body|host|tier|scope`, `node_a_id <-> node_b_id`, `4-Axis`, Slop-vs-Mastery); `constraints/` (`constraints-template.md`: inline `tags` + `#schema:` + guard); `playbook/` (`<= 9,500 B`, EV-cited, Depth Floor, `retro` in `## Candidate (unreviewed)`); `structure/` (`L0..L6`, `Goal-Alignment`, leaves, blueprint if `Visual_Deliverable = true`); approved `./docs/GLOSSARY.md` updates (check for overlapping terms first) & approved `./docs/adr/NN-slug.md` (`docs_tool.py next adr`, standard YAML frontmatter `id: adr/NN`, `title`, `category: adr`, `status`, `summary`; skip on `T0`/`T1`; only when confirmed at the **Plain-Language Confirmation Gate** for genuine, hard-to-reverse trade-offs; never write unapproved).
3. **Links & Verify:** Bidirectional `related:` (`docs_tool.py check --fix` repairs backlinks & index). Set replaced docs `superseded`; Synchronous Prose Update + `docs_tool.py sweep --apply`. Update `index.md` (`<= 15` `Standing constraints`, `30..80` `Search keywords`), `MODULE.md` -> `docs_tool.py modules/index/check/verify --strict/playbook` (+ `security/NN-security-baseline.md`, 0 secrets).
4. **Regression & Handoff:** Re-run `Check:` on related `done` + `MODULE.md`. Stop if plan-only; load `skill:fp/execute` on execution.

## Status Updates & Regression Rules

- **Mark `done`:** Read ACs (`section="Acceptance criteria,Verification"`), run `Check:` + `MODULE.md` (`⚙️/📏/🔎/🧮/🧠/👤`; missing `Check:` = `👤`), log in `## Verification`, update `status` + `updated`, check related active/`done` + `./docs/security/` (skip `archive/`).
- **Failed Checks:** Read-only checks run unprompted; writes/network/secrets require `needs approval`. On fail: `in-progress` + `updated`, log masked failure in `## Verification`, add `bugs/NN-regressie-<slug>.md` (`related:`), run `docs_tool.py index/check` without editing implementation.
- **Periodic Human `/retro`:** Sample recent transcripts manually (never an unattended loop) to review navigability, missing checks, standards, global rules health, tool economy, no-op instructions, info access, and domain-bias warnings.
