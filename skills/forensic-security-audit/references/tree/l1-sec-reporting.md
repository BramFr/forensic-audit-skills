# Security Phase 5: Attribution, Verdicts & Reports (`skill:sec/report`)

## Critical Section: Verdict Rules (Both Modes)

- **Original:** `SECURE ENOUGH` (no `🔴`/`🟠` Critical/High; list Medium/Low) | `CONDITIONAL` (no `🔴` Critical/High; `🟠`/`❓` Critical/High listed) | `NOT SECURE` (`>= 1` `🔴 Proven` or `⛔ Fail-closed` Critical/High).
- **Fixed:** Re-evaluate post-Phase 4 (`🔁 Fixed` counts resolved only on `⚙️ Executed` retest; remaining `🔴/🟠/❓/⛔` Critical/High keeps `NOT SECURE`/`CONDITIONAL`).
- **Thin-Evidence Cap & Coverage:** Unchecked category or `❓`/`🚫` Impact caps verdict at `CONDITIONAL` with gap named. Confidence = High/Medium/Low (`🚫 Not searched` on Critical/High caps Low). Source gaps = `⚠️` + `🚫` count (`⚠️` prefix if non-zero) or `"none"`. Coverage states checked vs skipped (`"Not found"` = `"not found in checked scope"`).

## Compact Report (Default, ~1 Page)

1. **Tools & scope:** audited scope + tools (or `⚠️ No external sources consulted — reasoning only`).
2. **Verdict (2 lines):** original + fixed (`SECURE ENOUGH` / `CONDITIONAL` / `NOT SECURE`) + Confidence.
3. **Findings by severity (Critical first, `<= 4` lines/item):** `severity · status · title`, `file:line`, proof, fix, retest (secrets masked).
4. **Before you go live (`<= 5`):** secret rotations, conditions, assumptions, all gaps (`❓`, `🟠`, `⚠️`, `🚫`, failed URLs, specialist confirmation for non-`⚙️` high stakes).
5. **Coverage, gaps & counts:** `🔴 x · 🟠 x · ❓ x · 🔁 x · ⛔ x · ✅ x | 🔎 x · 🔍 x · ⚠️ x · 🚫 x | date`.
6. **Limitation + Last line:** disclaimer (absence of findings != proof of security; does not replace compliance/pen-test sign-off) + `"Say 'full report' for the complete audit trail."` (Omit attack surface, category tables, logs, protocol in Compact.)

## Full Report (On Request Only)

Attack surface map, category checklist, 5-step findings, and 6 attribution sections (`<= 15w` quote limit):
1. **Evidence & Attribution Matrix:** `Ref-ID`, org/author, standard/URL, governed `L0..L6` nodes, `<= 15w` quote (no fabricated percentages).
2. **Red-Team & Cross-Branch Log:** Failure modes, `node_a_id <-> node_b_id` checks, mitigations.
3. **Conflicting Sources:** Justification on conflict (recency, jurisdiction, strictness); else `"n/a"`.
4. **Negative Declaration:** Complete unshortened unverified/untested items and simulation limits.
5. **Execution Protocol:** `<= 10` steps + Guard Clauses (`<= 5` Do's / `<= 5` Don'ts).
6. **Forensic Audit Seal:** Verdicts (original & fixed), 15 categories, 10 topics (`T1-T5` + `T6-T10`), total sources, `Subagents:` (if edited), date.
