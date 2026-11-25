# Site Audit Constraints, Phase 0 Crawl & Phase 1 (`skill:site/crawl`)

## Critical Section: 8 Hard Constraints

1. **Zero-Interruption:** Run continuously; read URLs, ports, credentials, schemas from repo, `.env.example`, compose, router, OpenAPI, or running app.
2. **Zero-Hardcode (`[HARDCODE_VIOLATION]`):** Discover routes (sitemap/`robots.txt`, router, OpenAPI, `<a href>`, `<nav>`/`role=navigation`, same-origin crawl), elements (**Accessibility Tree**: `getByRole`, `getByLabel`, `aria-*`, `<form>`, `input`/`button`/`select`/`textarea`/`[role=tab|switch|dialog|menuitem]`), inputs (HTML/Pydantic/OpenAPI/JSON Schema), and env/`.env.example` credentials at runtime.
3. **Zero-Trust:** Treat prior claims as hypotheses.
4. **Live-Backend (`⚙️/📏/🔎/🧮/🧠/👤`):** Live backend (0 mocks), persistence (`⚙️`), inspected PNGs (`read_file`), runtime metrics (`📏`); blank/error pages fail.
5. **Non-Destructive Safety:** Destructive actions (`DELETE`/pay/send) in sandbox only; mask secrets (`type=password`), logs, reports.
6. **Required HAR:** Per-role HAR (`record_har_path`, `record_har_content="embed"`, `<role>-session.har`; missing = `⛔ Fail-closed`); check status, 4xx/5xx, slow/dup calls, headers, CORS/cookies (`Secure`/`HttpOnly`/`SameSite`), PII, OpenAPI, UI-vs-API; sanitise before sharing.
7. **Compact Mode:** Run all steps; report concisely (`<= 1` line/step, 1 line `[VERIFIED_PASS]`, rollback delta only on failure). Full trail only on `"full report"` / `"show audit trail"`.
8. **Zero Guessing:** Avoid invented URLs/selectors; mark unreachable/untested items in Negative Declaration.

## Phase 0 Discovery, Phase 1 (`P1..P10`) & Phase 2 Steps 1-2

- **Phase 0 (`site-inventory.json`):** Read env + Playwright runner; check `./docs/` (`skill:execution/shared`). Crawl logged-out + per role (URL, title, `h1`, landmarks, forms, links, roles, network), verify OpenAPI/`L0..L6` (`node_a_id <-> node_b_id`) gaps, classify controls (`navigation|input|submit|toggle|tab|destructive|download|external`).
- **Phase 1 (`10` Points + Coverage):** Pick **5 High-Impact (`P1..P5`**, auth, tenant isolation, secrets, mutations, nav) + **5 High-Uncertainty (`P6..P10`**, errors, validation, viewports, a11y, reload, untested pages). Table `# | Type | Audit point | Reason (<= 10w)` + **Coverage** (`x/y pages, x/y elements`, aiming for 100%).
- **Phase 2 Steps 1-2 (`-initial`, `-interactive-*`, Viewports):** Capture DOM/a11y tree/network/persistence + `<page>-initial` PNG post-`networkidle`. Test *Input/Form*, *Nav/Tab/Modal* (`Close -> Move -> Open` `25%/50%/85%`, reload), *Mutation* (persistence + protected secrets), *Auth/Tenant*, *Adversarial* (XSS, double-click, offline, 401/403/500); capture `<page>-interactive-<archetype>` across mobile/tablet/desktop.
