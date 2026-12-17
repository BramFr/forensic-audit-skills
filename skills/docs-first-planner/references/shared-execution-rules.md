# Shared Execution Rules (`skill:execution/shared`)

Cross-phase retrieval, verification, and batching rules (paired with `skill:evidence/self-learning`).

## Critical Section: Cache-Before-Search & Retrieval Discipline

1. **Lookup First (`docs_tool.py` + `compress_context`):**
   - Check `docs_tool.py brief/playbook/lookup "<q>" [--evidence-root <lib>]` or `compress_context(["docs/web_evidence","docs/constraints"], filter_query="...")`, `docs/index.md` (`section="Product vision,Search keywords,Items,Modules"` + `filter_query`; `Standing constraints` separately `<= 10,240 B`), `./docs/playbook/` (`<= 9,500 B`), `./docs/reference/` (`#schema:body|host|tier|scope`); skip `./docs/archive/`.
   - Run `docs_tool.py plan-search`, then `1` `search_website` batch copying quotes to v2 EV rows.
2. **Currency & Transfer:** Reuse `immutable` or `mutable-90d` (`<= 90d`) rules after 4 `🧠` facets (*jurisdiction, scale, medium, condition*); re-verify `[STALE]`/`[VERIFY-T]` at $t$. Log `edition_or_date` + `authority_tier` (`1` law/std, `2` peer/accredited, `3` vendor needing T1/2 on safety, `4` blog excluded from `🔎`).
3. **Concept Search & Verified URLs:** Read `docs/index.md` (`section="Search keywords"`) and add `1-2` abstract concepts (`SKOS`; 0 = `🚫 Not searched`), avoiding meta-words, IDs, numbers, case-slugs; relax 1 step on 0 hits via RFC 3986 hosts. Use `search_website(queries_or_urls=[...], auto_open_top=1)` (`<= 10`/call, outline `<= 1,200 B` `u1#k` -> `section="u1#3"` `<= 3,000 B` or `filter_query` `<= 9,500 B`). Inspect roots first; reject stubs (`ERROR:` != `🔎`); `📄 Abstract-Only/Gated` = `🔍` beyond preview.

## Verification, Batching & Delegation

4. **Two-Step Gate & `<= 8` Cap:** Separate `docs_tool.py check/verify` from blind Claim-Support judging (`--judge-pack <= 4,500 B` -> `SUPPORTS | OVERSTATES | UNSUPPORTED`; only `SUPPORTS` enters `Path C`; `skills/**` via `retro` approval). Bundle uncached queries in `1` batch (`<= 8` uncached; cache = `0`); `> 8` -> read-only MCP subagent (`search_website` MCP/CLI; `WebSearch` fallback -> `#schema:` + Negative Declaration).
5. **Step 2B & Choices:** Verify currency at $t$, binding law vs guideline, higher authority (😈). Offer `3-5` options (`Hick's Law`, `(Recommended)` first) with 0 safety shortcuts. Visual leaves load only if `Visual_Deliverable = true`.
6. **Dual-Channel & Split:** Planners stop at Phase 5 (`skill:fp/execute` on execution: `max 3` subagents). Batch `compress_context(file_path=[...])` (`<= 10`/call, `--no-l0` when `L0` pinned), `--signatures` -> `--exact-symbol`/`--raw-lines` (`>= 80` lines), path-scoped checks.
