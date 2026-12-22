# L1 Execution Handoff & Waves (`skill:fp/execute`)

Phases 8-11 on `./docs/<cat>/NN-slug.md`.

## Model-Tiering
- **Wave 1 (`<=T2`):** `forensic-executor`, `forensic-docs` on `flash`.
- **Escalation (`T3`/Circuit Breaker):** `forensic-executor` -> `pro` (T3, security, multi-module, 2 fails).
- **Wave 2:** `blind-mcp-judge` (`pro`) on `>=1` edit & `push`/PR (5-field brief, 0 checklist).
- **Portability:** AGY `inherit|flash|pro`; Claude `haiku|sonnet|opus`.

## 1. Handoff, Waves & Phase B (`max 3`)
- Batch plan (`section="Decisions,Scope,Approach,Acceptance criteria"`) + `web_evidence/reference/structure/constraints` (`<=10`/call). `👤` pre-destructive. Edit `Scope In` (`Risks`/`## Candidate (unreviewed)` else); visual iff `Visual_Deliverable=true`.
- Delegate `>=2` files/`>=3` steps + judge on `>=1` edit/`push`/PR (`.agents/agents/`, `inheritMcp:true, inheritCustomizations:false`; log `Subagents:`):
  1. **Wave 1 (`0` overlap):** Confirm `references/golden_pipeline.json` / prior `PASS >= 8.5` run metadata and run `do_not_use.py read <subject>` before invoking runners (prevents drift after compactions or model switches). `forensic-executor` slices (`--signatures`/`--exact-symbol`/`--raw-lines`), `<=2` edits or `1` script + `1` test; `<=1` `library:<cat>/<skill>` (`<=10,240B`). `forensic-docs` writes `./docs/` (`<=3.2/8KB`).
  2. **Phase B:** `forensic-docs` syncs `index.md`, `Verification`, `AC [x]`, runs `docs_tool.py modules/index/check/verify --strict/playbook` + `Check:`/`MODULE.md`.
  3. **Wave 2 (`blind-mcp-judge`, `pro`, max 1):** Brief: `Subject slug`, `GOAL`, raw `ARTIFACTS`, `CLAIMS TO FALSIFY`, `KNOWN CONSTRAINTS` (Phase 1 role/threat/`>=10` fails pre-read). Returns `1-10` (`FAIL`/`CONDITIONAL PASS`/`PASS`, `TIPS:`, `LESSONS:`, `DO_NOT_USE:`). Only **`PASS`** clears gates (`CONDITIONAL PASS` blocks; `--subagent-stop` per `conversationId`); `FAIL` max 1 patch (`>=2` fails on the same root cause -> halt patching and revert to `golden_pipeline`). **Caller (DNU Persistence):** never drop judge `DO_NOT_USE:` rows; skip `none`, screen `POISON_RE` (`safe_sanitize.py`), append `LESSONS:` (`YYYY-MM-DD|`) -> `DO_NOT_REPEAT.md`, pipe `DO_NOT_USE:` -> `do_not_use.py append <subject> --stdin`, show `TIPS:` separately.

## 2. `retro` & Honest Report
Save `SUPPORTS` `Path C` v2 (`EV-ID`) -> `## Candidate (unreviewed)`; propose `skills/**` edits. Clean outputs (0 badges); report `Subagents:`, `brief-id:`, check/scope, `⚙️/📏/🔎/🧮/🧠`, flaws, Negative Declaration, `👤`, `retro`.
