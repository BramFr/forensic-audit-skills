# Forensic Audit Verdicts, Compact & Full Reports (`skill:audit/report`)

## Critical Section: Verdict Rules (Both Modes)

- **Original:** `RELIABLE` (all `✅ Confirmed`, 0 fixes) | `USABLE WITH CONDITIONS` (0 Impact deviations; Uncertainty `🟡`/`❓`/deviations listed) | `DO NOT USE` (any Impact `P1-P5` is `🔁 Corrected` or `⛔ Fail-closed`).
- **Corrected** (`🔁 Corrected` rule first): `RELIABLE` (all `✅`) | `USABLE WITH CONDITIONS` (no `⛔`/Impact `❓`, `>= 1` `🟡` + conditions + primary source/specialist per Impact `🟡`) | `DO NOT USE` (any Impact `P1-P5` stays `⛔ Fail-closed` or `❓ Unverified`).
- **Confidence & High-Stakes:** High/Medium/Low (`🔎`/`⚙️` vs `🔍`/`🧮`/`🧠`; Impact `🚫 Not searched` caps Low). Source gaps = `⚠️` + `🚫` count (`⚠️` prefix if non-zero) or `"none"`. High-stakes domains (health/safety/law/finance/irreversible) cannot be `RELIABLE` if any Impact point is non-`✅`; state confirming specialist/source.

## Compact Report (Default, ~1 Viewport)

1. **Tools:** available search/exec tools (or `⚠️ No external sources consulted`).
2. **Verdict (2 lines):** original + corrected (`RELIABLE` / `USABLE WITH CONDITIONS` / `DO NOT USE`) + Confidence. Tag derived tables `🧠`; treat `📄 Abstract-Only/Gated` as `🔍` beyond preview.
3. **Solution / answer:** corrected ready-to-use output with limits (or safe alternative / escalation on `DO NOT USE`).
4. **What was wrong (`<= 5`):** fixed deviations, 1 line each (`Ref-ID` + `🔎`/`🔍`/`📄`), or `"No deviations found."`.
5. **Before you act (`<= 5`):** conditions, assumptions, minor judge flaws verbatim, `brief-id:` & deterministic vs adherence scope, `Subagents:` (if files edited), judged scope on `PASS`, gaps (`⚠️`/`🚫`/`🟡`/`❓`/`📄`, failed URLs, Impact `🟡` confirmations).
5b. **Diagnosis (Principle 6 failure, `<= 5` lines):** `Symptom | Root cause | Fix | Confirm | Source` before "What was wrong".
6. **Gaps + counts:** `✅ x · 🟡 x · 🔁 x · ⛔ x · ❓ x | 🔎 x · 🔍 x · ⚠️ x · 🚫 x | corrections: x | date`.
7. **Limitation + Last line:** disclaimer + `"Say 'full report' for the complete 10-point audit trail."` (Omit Phase 1/2 tables, logs, attribution table, protocol, restatement in Compact.)

## Full Report (On Request Only)

Phase 1 & 2 tables + 6 sections: (1) **Evidence & attribution** (`Ref-ID`, org/URL, status, `<= 15w` quote if read, else `"no quote, page not opened"`); (2) **Falsification log** (deviation mechanisms + total checked); (3) **Conflicting sources** (recency/authority/strictness, else `"n/a"`); (4) **Negative Declaration** (unshortened assumptions, `🔍/⚠️/🚫`, queries, `🧠/🧮/🟡/❓`, missing tools); (5) **Execution protocol** (`<= 10` steps + `<= 5` Do/Don'ts); (6) **Audit summary** (verdicts, confidence, gaps, counts, `Subagents:`, limitation).
