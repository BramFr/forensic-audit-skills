# L1 Execution Handoff, Model Tiering & Waves (`skill:fp/execute`)

Load on execution (Phases 8-11 on `./docs/<cat>/NN-slug.md`).

## Model-Tiering & Portability

- **Wave 1 (`<= T2`):** Route `forensic-executor` & `forensic-docs` to `Model="flash"` for bounded/single-module tasks.
- **Wave 1 Escalation (`T3`/Circuit Breaker):** `forensic-executor` -> `Model="pro"` on T3 refactors, security fixes, multi-module logic, or after 2 failing `flash` rounds.
- **Wave 2 Blind Judge:** `blind-mcp-judge` (`Model="pro"`) on `>= 1` non-trivial edit & `push`/PR/delivery (distinct model if possible; pass goals, constraints, artifacts, 0 checklist).
- **Portability:** Antigravity `inherit|flash|pro`; Claude `haiku|sonnet|opus` ("workhorse" vs "frontier").

## 1. Handoff, Waves & Phase B (`max 3` subagents)

- Batch plan (`section="Decisions,Scope,Approach,Acceptance criteria"`) + `web_evidence/reference/structure/constraints` (pass to subagents; `<= 10`/call). Require `👤` pre-destructive. Edit `Scope In` (`Scope-Lock`; side notes -> `Risks`/`## Candidate (unreviewed)`). Visual leaves iff `Visual_Deliverable = true`.
- Delegate `>= 2` files / `>= 3` steps + `blind-mcp-judge` on `>= 1` edit/`push`/PR (`.agents/agents/`, `inheritMcp: true, inheritCustomizations: false`; standalone `max 2`: `forensic-executor` -> `blind-mcp-judge`; log `Subagents:`):
  1. **Wave 1 (`0` overlap):** `forensic-executor` slices (`--signatures` -> `--exact-symbol`/`--raw-lines`), `<= 2` `edit_file` or `1` atomic script (`2-3` if `>= 400` lines/`>= 4` stages) + `1` test/guard. Pre-bundle `<= 1` `library:<cat>/<skill>` leaf (`<= 10,240 B`; `0` `library-tree` turns). `forensic-docs` writes `./docs/` (`<= 3,200 B`/`<= 8,000 B` `--all`).
  2. **Phase B (`1` turn):** `forensic-docs` syncs `index.md`, `Verification`, `AC [x]`, runs `docs_tool.py modules/index/check/verify --strict/playbook` + `Check:`/`MODULE.md`.
  3. **Wave 2 (`blind-mcp-judge`, `Model="pro"`, max 1):** Pre-checks first; judge verifies via `search_website`, finds `>= 3` flaws (`4-Axis`, `Premise-Refutation`, `Triple Falsification`, `state_before != state_after`). `PASS` adds `Path C` `🔎` (without native `SubagentStop`, log `PASS` via `hooks/verification_gate_hook.py --subagent-stop` scoped to `conversationId`); `FAIL` max 1 patch.

## 2. `retro` & Honest Report

Save `SUPPORTS` `Path C` v2 (`EV-ID`) to `## Candidate (unreviewed)` (`playbook/`); propose `skills/**`/`Standing constraints` edits for approval. Outside clean outputs (0 badges), report `Subagents:`, `brief-id:`, check vs scope, `⚙️/📏/🔎/🧮/🧠`, minor flaws, Negative Declaration, `👤`, `retro`.
