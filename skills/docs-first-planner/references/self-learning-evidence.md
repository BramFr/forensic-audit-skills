# Universal Self-Learning Evidence, Playbooks & Judging (`skill:evidence/self-learning`)

Domain-neutral protocol for reuse, playbooks, currency, two-step verification, blind judging, and gap search.

## Critical Section: 2-Layer Storage & Two-Step Source-Truth Gate

1. **Layer 1A — Atomic Evidence (`./docs/web_evidence/NN-slug.md`):** Store `🔎 Sourced` facts under Schema v2 (`<= 25w` rule + `<= 25w` verbatim `quote`, `0` prose, `tier 1..3`, `<= 4,500 B` slim via `docs_tool.py next web_evidence`):
   `#schema:ev_id|canonical_url_or_id|date_and_version|question_or_topic_slice|atomic_extracted_rule_max_25w|stability_class|quote|retrieved_at|authority_tier`
   (`W3C prov:Bundle`; 6-col legacy emits `[WARN] legacy-unverified`).
2. **Layer 1B — Playbooks (`./docs/playbook/NN-<slug>.md`):** Use `references/playbook-template.md` (`<= 9,500 B`/file). Claims outside `## Hypotheses (🧠)` / `## Candidate (unreviewed)` cite `>= 1` `EV-ID`. Harvested `retro` enters `## Candidate (unreviewed)` (`EV-ID` + `SUPPORTS`). Depth Floor (`docs_tool.py playbook`): `>= 1` mechanism, `>= 3` params, `>= 1` `Check:`, `>= 2` failures, `>= 1` expectation, `>= 1` contrastive row, T1/2 on safety.
3. **Layer 2 Library & Transfer:** Query `docs_tool.py lookup "<q>" --evidence-root <path>` or `compress_context("docs/web_evidence", workspace_root="<proj>;<lib>", filter_query="<q>")` (skip `./docs/archive/`). Verify 4 `🧠` facets: *jurisdiction, scale, medium, condition*.
4. **Two-Step Gate (`OWASP ASI06`):**
   - *Step 1:* `docs_tool.py check` + `verify [--strict] [--judge-pack]` check syntax, `https` URIs, `<= 25w`, `tier 1..3`, non-quote `POISON_RE` (`quote` warns `[WARN]`), cache substrings.
   - *Step 2 (Blind Judge):* `--judge-pack` (`<= 4,500 B`) -> `SUPPORTS | OVERSTATES | UNSUPPORTED`; only `SUPPORTS` enters `web_evidence/` or `🔎`. `skills/**` updates need `retro` approval.

## Subject Pillars, Currency & Retrieval Loop

- **Pillars & Status:** Derive `15-20` facets (`ISO 25964-1`); store RFC 3986 hosts in `./docs/reference/` (`#schema:body|host|tier|scope`; `tier 1` law/std, `2` peer/accredited, `3` vendor needing T1/2 on safety, `4` blog excluded from `🔎`). Previews = `📄 Abstract-Only/Gated` (`= 🔍`); track `edition_or_date` + `immutable | mutable-90d | volatile-verify-t` + `shortcut: <boundary>, <review_trigger>`.
- **Judging & Loop:** Tag derived tables `🧠`; keep minor flaws verbatim; state judged scope; blind judges get goals/constraints/artifacts only; cite `brief-id:`. Loop: `brief/lookup` -> `plan-search` (`<= 8`) -> `search_website(auto_open_top=1)` -> `SUPPORTS` v2 -> `verify --strict`.
