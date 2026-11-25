---
name: forensic-security-audit
description: Scoped security audit of a repository or target system. Reads, reasons about, and tests for vulnerabilities, leaked secrets, risky dependencies, weak auth/authz, unsafe AI/agent behaviour, and misconfigurations, proves findings, proposes fixes, applies with approval, and re-tests. Use for security scans, reviews, hardening, secret scans, threat models, "is this secure/safe?", or docs-first-planner security routes.
---

# Forensic Security Audit

Audit source artefacts and config like an attacker and sceptical reviewer: assume vulnerable until verified, delivering **proven exploitable**, **plausibly risky**, and **unverified** findings with concrete fixes in user's language. Reuses `forensic-audit` evidence discipline (`⚙️/📏/🔎/🧮/🧠/👤`, Cache-Before-Search, skip `./docs/archive/`).

## Output Modes

Run Phases 0-4 internally; Phase 5 length only: **Compact (default)** (verdict, severity findings, gaps) vs **Full** (`"full report"`/`"volledig rapport"`/`"audit trail"`/`"alle details"`): attack surface, categories, 5-step findings, 6 attribution sections.

## Core Security Principles (Load `skill:sec/scope` for full rules)

1. **Scope first:** Stay inside user-approved paths/components/branches; clarify in Phase 0.
2. **Ask first, one go:** Grill intake in Phase 0 (and Phase 4 approval); skip answered items; run Phases 1-3 continuously.
3. **Claims = hypotheses:** Verify sanitization, auth, and test keys in source, config, runtime.
4. **Reject fake security:** Linters, unused middleware, `.gitignore` on leaked secrets, client-only checks are non-proof.
5. **Prove safely:** Reproduce exploitable findings (`🔴 Proven`); label unverified risks (`🟠 Likely`).
6. **Testing safety:** Local/disposable targets default; confirm destructive tests; mask & rotate leaked secrets; avoid exfiltration.
7. **Cache-First & `Path C` (`skill:evidence/self-learning`):** Check `docs_tool.py lookup`, `docs/web_evidence`, `docs/reference/`, `./docs/security/` waivers first (`volatile-verify-t` CVEs at $t$); `search_website(auto_open_top=1)` + `<= 25w` `Path C` v2 + `Ref-ID <-> L0..L6 <-> Decision-ID`.
8. **7-Step Diagnosis:** Discover -> Quote (masked) -> Origin signal -> Guard (preserve) -> Hypotheses `<= 3` -> Fix (env/vault, rotate) -> Confirm guard rejects invalid inputs.

## Skill-Tree Routing (`compress_context`)

- `skill:sec/scope` (`forensic-security-audit/references/tree/l1-sec-scope.md`): Principles 1-8, labels, authorities, Phase 0-1 (`L0..L6`), Phase 2 (`15` categories & `T1..T10`).
- `skill:sec/loop` (`forensic-security-audit/references/tree/l1-sec-loop.md`): Phase 3 loop (`>= 10` sources, 2-Stage FP, `shortcut:`, `node_a_id <-> node_b_id`, 5 Repair Archetypes, max 5 rollbacks), Phase 4 fixes, `blind-mcp-judge` (`>= 1` edit/`push`) & planner mode.
- `skill:sec/report` (`forensic-security-audit/references/tree/l1-sec-reporting.md`): Phase 5 attribution (6 sections, 15w quotes), verdicts, Compact & Full reports.
