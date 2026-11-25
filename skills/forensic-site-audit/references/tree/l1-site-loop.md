# Site Audit Phase 2 Steps 3-5, Visual Oracle & Diagnosis (`skill:site/loop`)

## Critical Section: Step 3 Sourcing, Step 4 Red-Team & Step 5 Vision Gate

- **Step 3 — Verification:** Check *Normative* (WCAG 2.2 SC 2.5.8, WAI-ARIA APG, ISO 9241-112), *Technical* (Playwright/Pydantic/RFC 6749/7519), *Security* (OWASP ASVS/Top 10, NIST SP 800-63B), *Trade* (NN/g). Check `./docs/` (`skill:execution/shared`), then `search_website(auto_open_top=1)` (`📄 Abstract-Only/Gated` = `🔍`, reject stubs). Save `Path C` `🔎` v2 (`<= 25w`), run 2-Stage FP, link `Ref-ID` + compatibility in `./docs/reference/`, report 1 line.
- **Step 4 — Red-Team & Cross-Branch:** Test *Edge stress*, *Deprecation*, *Silent failures* (swallowed errors, UI-vs-store drift, secret in logs/HAR/PNG, leaked badges), *Adversarial abuse* (IDOR, token reuse, escalation, CSRF, brute force), *Efficiency & `node_a_id <-> node_b_id` compatibility*. Compare Before/After vs Step 3 norms (1 line).
- **Step 5 — PNG Inspection, Runtime Metrics & Gate:** Inspect every PNG (`State 0`, `25%/50%/85%`, `State 1..N`) via `read_file` + `getBoundingClientRect`/`getComputedStyle`:

| Criterion | Runtime check (zero fixed selectors) | Threshold |
| --- | --- | --- |
| Target size (`Fitts' Law`) | Bounding box across interactive controls | `>= 44x44 CSS px` |
| Contrast | Computed fg/bg per text node | `>= 4.5:1` text, `>= 3:1` large/UI |
| Alignment & padding | Overlap, overflow, clipping, h-scroll (`skill:visual/tree`, `skill:visual/gate`) | `0 px` overlap/overflow; `0` leaked badges |
| Feedback & errors | Focus/hover/active/disabled/loading; `aria-describedby` | Visible focus; inline errors |
| Health & viewports | Console/network errors; mobile/tablet/desktop | `0` errors; zero lost features |

## Independent Quality Gate, Rollback & 7-Step Diagnosis

- **Blind Gate & Recovery:** Wave 2 `blind-mcp-judge` (`Model="pro"`; goals + PNGs + metrics + `reference/` only, no checklist; `max 3` rounds/defect); keep minor flaws verbatim, state judged scope on `PASS`, tag derived tables `🧠`.
  - *Path A (Deviation):* Fix archetype, delegate (`skill:fp/execute`) via `compress_context` Context Pack, rerun suite + PNGs, return to **Step 1**. Circuit breaker: 3 identical errors or 10 stalled rounds -> switch route or `⛔ Fail-closed`.
  - *Path B (Verified):* Assign `[VERIFIED_PASS]`.
- **7-Step Site Diagnosis (Principle 6):** Norm (`W3C WCAG/WAI-ARIA`, `WHATWG`, `RFC`, `OWASP ASVS`) -> Masked error -> Origin (*test*/*product*/*env*) -> Guard (satisfy 401/403/422/disabled, preserve test) -> Hypotheses `<= 3` -> Root fix -> Re-verify from Step 1 + PNGs.
- Phase 2 row: `| # | Type | Before | After | Source (Ref-ID) | Red-team | Screenshots | Status |` (`✅ PASS`, `🔁 Rollback→✅`, `⛔ Fail-closed`).
