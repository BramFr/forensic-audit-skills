# Site Audit Phase 3 Build, Phase 4 Handover & Context Block (`skill:site/handover`)

## Critical Section: Phase 3 Build Order (Zero-Hardcode E2E)

Delegate missing-page/feature builds and E2E tests (`>= 2` files / `>= 3` steps / new deliverable) via `skill:fp/execute` (Wave 1 `forensic-executor` || `forensic-docs` -> Phase B -> Wave 2 `blind-mcp-judge` `Model="pro"`; standalone `max 2`; log inline edits in `Subagents:`) using `compress_context(file_path=[...])` (`<= 10`/call) under `Compact-First` 1-Pass (`2-3` passes only `>= 400` lines / `>= 4` stages):
1. **Red:** Write failing Zero-Hardcode E2E test first and observe failure.
2. **Green:** Implement minimally reusing shared components, tokens, and API client. Validate backend contracts via Pydantic V2 (`extra='forbid'`, `str_strip_whitespace=True`), check preconditions before persistence (`LBYL`), protect stored secrets, keep them out of logs.
3. **Ergonomics:** Limit options to `3-5` with env smart defaults (`Hick's Law`), enforce `>= 44x44 CSS px` interactive targets (`Fitts' Law`), layer disclosure, show inline feedback.
4. **Verify & Lint:** Loop through Phase 2 (`skill:site/loop`) on new pages until `[VERIFIED_PASS]`. Lint pre/post-edit and roll back on new lint errors.

## Phase 4: Forensic Attribution & Handover (Compact)

Close with 7 sections:
1. **Evidence & Attribution:** `Ref-ID`, org/author, URL/standard ID, governed `L0..L6` nodes, `<= 1` literal quote `<= 15w`/source.
2. **Red-Team & Cross-Branch Log:** `node_a_id <-> node_b_id` deviations neutralized + total mechanisms checked.
3. **Conflicting Sources:** Justification on conflict; else `"n/a"`.
4. **Screenshot Register:** `Page | State (initial/interactive/viewport) | Path | Verdict | Reason` (`>= 2` PNGs/page, named from discovered title/route).
5. **Negative Declaration:** Complete unshortened list of untested/unsubstantiated items (unreachable pages, refused destructive actions, external links, absent roles).
6. **Execution Protocol:** `<= 10` rerun steps (incl. Phase 0 crawl) + `<= 5` Do's & `<= 5` Don'ts (keep zero hardcoded selectors, routes, or text).
7. **Audit Stamp:** `[100% VERIFIED_PASS]`, HAR files (names, requests, sanitised yes/no), page/element coverage, 10 points (`5` Impact + `5` Uncertainty), rollbacks, PNG count, date, `Subagents:`, minor flaws.

## Appendix: Project Context Block (Optional Parameters, Zero Selectors)

```text
Project: <name> | Goal: <deliverable> | Backend: <stack, auth, tenant>
UX: <3-5 choices, >=44x44 CSS px targets> | Security: <preconditions, protected secrets>
Acceptance: <live backend, persistence proof, reviewed PNGs, 100% page coverage>
```

See [`EXAMPLES.md`](../../../../EXAMPLES.md) for a filled-in example.
