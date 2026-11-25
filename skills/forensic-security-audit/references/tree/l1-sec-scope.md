# Security Principles, Attack Surface & 15 Categories (`skill:sec/scope`)

## Critical Section: Principles 1-8 & Authorities

1. **Scope first:** Touch only user-approved paths/components/branches; clarify in Phase 0.
2. **Ask first, one go:** Grill intake in Phase 0 (scope, exposure, users, sensitivity, compliance, accepted risks, active testing) and Phase 4 approval; skip answered items; run Phases 1-3 continuously.
3. **Claims = hypotheses:** Verify sanitization, auth, test keys in source, config, runtime.
4. **Reject fake security:** Linters, unused middleware, `.gitignore` on leaked secrets, client-only checks are non-proof; require failing-before/passing-after tests, runtime proof, or primary sources.
5. **Prove safely:** Demonstrate findings (failing test, local request, canary PoC) and label honestly.
6. **Testing safety:** Local/disposable targets default (prod only with permission); confirm destructive tests; mask secrets; rotate leaked repo/history secrets; avoid exfiltration.
7. **Cache-First & Provenance (`skill:evidence/self-learning`, `skill:execution/shared`):** Check `docs_tool.py lookup`, `docs/web_evidence`, `docs/reference/`, `./docs/security/` waivers first (skip `./docs/archive/`); verify `volatile-verify-t` CVEs at $t$; persist `SUPPORTS` `Path C` (`<= 25w`) + `#schema:node_a_id|node_b_id|...` (`Ref-ID` post-approval in planner mode); waivers in `./docs/security/`.
8. **7-Step Diagnosis:** Discover norm (`ISO/IEC 27001`, `NIST SP 800`, `OWASP ASVS`, `CWE/CVE`, RFCs; free equivalents for paid specs) -> Quote masked error -> Origin signal -> Guard (satisfy startup secret, CSRF/auth, cert check, rate limit, policy—preserve) -> Hypotheses `<= 3` -> Fix (env/vault, rotate) -> Confirm guard rejects invalid inputs.

Labels: `🔎 Sourced`, `📄 Abstract-Only/Gated` (`= 🔍` beyond text), `🔍 Snippet`, `⚠️ No source found`, `🚫 Not searched`, `⚙️/📏/🧮/🧠/👤` (`claim > evidence -> ❓`); cite ASVS, CWE, CVE, NIST/NCSC, RFCs, official docs (no blogs).

## Phase 0-1 Attack Surface & Phase 2 (`15` Categories -> `T1..T10`)

- **Phase 0-1:** Confirm scope, grill, detect stack/config/CI, check `./docs/{web_evidence,reference,structure,security}/`, list tools. Map **Entry points** (`L1..L6`), **Trust boundaries**, **Assets** (secrets/PII/tokens/admin), **Dependencies/CI**, **Cross-branch pairs** (`node_a_id <-> node_b_id`).
- **Phase 2 (`15` Categories -> `T1..T10`):** Reuse `./docs/` first, then search live (`search_website(auto_open_top=1)`) for target stack to derive **15 domain-specific categories** (injection, auth, authz, secrets, supply chain, config, crypto, sanitization, data protection, rate limits, agent safety, races, state integrity, exhaustion, isolation). Pick **`T1..T5` High-Impact** + **`T6..T10` High-Uncertainty**.
