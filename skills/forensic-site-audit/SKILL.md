---
name: forensic-site-audit
description: Autonomously crawl a website or web app, test pages and interactive controls against live backend, capture PNG screenshots and HAR recordings, and judge functionality, ergonomics (Fitts' Law), accessibility, and fake success. Use for E2E site testing, visual regression, "walk through everything", "does everything work?", or building and verifying pages/routes/flows.
---

# Forensic Site Audit (Universal, Crawl-Driven, Zero-Hardcode)

Run crawl-driven E2E testing and UI/UX verification in **one continuous pass**: discover routes and controls at runtime, test against live backend (zero mocks), capture HAR + PNG screenshots, judge quantitatively and visually, and repair deviations via closed-loop rollback.

## Hard Constraints Summary (Load `skill:site/crawl` for full rules)

1. **Zero-Interruption:** Run continuously; read URLs, ports, credentials, and schemas from repo, config, or running app.
2. **Zero-Hardcode Discovery (`[HARDCODE_VIOLATION]`):** Discover routes (sitemap/router/OpenAPI/links), elements via Accessibility Tree (`getByRole`/`getByLabel`/`aria-*`), schema-derived inputs, and env/`.env.example` credentials.
3. **Zero-Trust Baseline:** Treat prior claims as unproven hypotheses.
4. **Live-Backend Proof (`⚙️/📏/🔎/🧮/🧠/👤`):** Live backend (0 mocks/stubs), persistence query (`⚙️`), inspected PNGs via `read_file`, runtime metrics (`📏`).
5. **Non-Destructive Safety:** Test destructive controls (`DELETE`/pay/send) in isolated sandbox tenants only; mask secrets (`type=password`), logs, and reports.
6. **Required HAR Recording:** Capture `record_har_path` + `record_har_content="embed"` per role (`<role>-session.har`; missing HAR = `⛔ Fail-closed`); analyse status/headers/CORS/PII and sanitise before sharing.
7. **Compact Output Contract:** Execute all steps fully; report conclusions concisely (1 line/step, 1-line `[VERIFIED_PASS]`, rollback delta on failure only). Compact default; full trail on `"full report"` / `"show audit trail"`.

## Skill-Tree Routing (`compress_context`)

- `skill:site/crawl` (`forensic-site-audit/references/tree/l1-site-crawl.md`): Hard Constraints 1-8, Phase 0 discovery (`site-inventory.json`, `./docs/` reuse, logged-out + per-role crawl, OpenAPI/`L0..L6` gap), Phase 1 (`P1..P5` Impact + `P6..P10` Uncertainty) & Phase 2 Steps 1-2 (`-initial`, `-interactive-*`, viewports).
- `skill:site/loop` (`forensic-site-audit/references/tree/l1-site-loop.md`): Phase 2 Steps 3-5 (Reference-First + `search_website(auto_open_top=1)` + `Path C` + 2-Stage FP, Red-team, PNG Vision + `>= 44x44 CSS px` `(Fitts' Law)` / Contrast / Alignment, `blind-mcp-judge` (`>= 1` edit/`push`), Path A/B rollback, 7-step diagnosis).
- `skill:site/handover` (`forensic-site-audit/references/tree/l1-site-handover.md`): Phase 3 red-green build (Pydantic V2, `LBYL`, 2-Wave Subagents), Phase 4 Handover (7 sections + `[100% VERIFIED_PASS]`), Context Block ([`EXAMPLES.md`](../../EXAMPLES.md)).
