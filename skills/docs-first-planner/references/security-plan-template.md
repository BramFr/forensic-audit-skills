# Security Plan Template

Used on `docs-first-planner` security route. Save plans to `./docs/security/NN-slug.md` (`category: security`), norms + cross-branch checks to `./docs/reference/NN-slug.md`, and `L0..L6` boundaries to `./docs/structure/NN-slug.md`. Keep secrets out of docs.

## Security Plan

```markdown
---
id: security/02
title: Short specific title
category: security
status: planned
summary: One-line summary (max ~120 chars).
tags: [security, area, component]
created: YYYY-MM-DD
updated: YYYY-MM-DD
related: [security/01, reference/01, structure/01]
---

# Title

## Why
Risk/goal in 2-4 sentences aligned with Product vision.

## Scope
- In: paths, components, `L0..L6` boundaries (`structure/`), cross-branch checks (`reference/`).
- Out: excluded targets and unowned systems.
- Context: exposure, sensitivity, roles, assumptions.

## Findings (Audit)
| # | Severity | Status | Title | Where (`L0..L6`) | Proof | Source + `Ref-ID` |
| --- | --- | --- | --- | --- | --- | --- |

Statuses: `🔴 Proven`, `🟠 Likely`, `❓ Unverified`, `✅ No finding`. Log categories + `🔎` norms (`OWASP ASVS`, `NIST SP 800`, `CWE/CVE`).

## Decisions (Control Point 2)
| Question | Decision | Reason (2 pros, 2 cons, `L0..L6` & `Ref-ID`) |
| --- | --- | --- |

Include accepted risks (owner, expiry) and deadlines.

## Approach
Steps (highest severity first): fix, cross-branch check, proof re-test.

## Acceptance criteria
- [ ] Fixed findings: proof fails and tests pass (`⚙️`, `Check: <cmd> -> <expected>`).
- [ ] Secrets: rotated (`👤`) and removed from repo/agreed history.
- [ ] Open `❓`/`🟠` resolved or accepted risk.

## Risks and open points
- Unverified gaps and specialist sign-off (`👤`).

## Relations
- Related: `security/01`, `reference/01`, `structure/01`
```

## Security Baseline (`./docs/security/01-security-baseline.md`, `status: in-progress`)

Living rules (`Context`, `Rules for every change` citing verified mechanisms + `Ref-ID` + `👤` gates, `Known/accepted risks`, `Verification` `Check:`) from verified findings/decisions; unverified items stay under known risks.
