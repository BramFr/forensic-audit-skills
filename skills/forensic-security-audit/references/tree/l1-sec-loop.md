# Security Phase 3 Loop, Remediation & Planner Mode (`skill:sec/loop`)

## Critical Section: Phase 3 5-Step Loop (`T1..T10`)

Run sequentially per topic `T1..T10`:
1. **Step 1 — Baseline (`Before`):** Audit assumptions; record baseline (source/config/constraints), expected delta, pre-mortem risks.
2. **Step 2 — Dynamic Activation (`After`):** Pick archetype (Digital runtime, Workflow, Quantitative/Normative, Physical/Thermal, Adversarial stress), run, record outcomes.
3. **Step 3 — Primary Sources (`>= 10` total):** Check `./docs/` first; search uncached/stale/`volatile-verify-t` norms (`skill:execution/shared`), persist `Path C` `🔎` (`<= 25w`) + `Ref-ID`. Consult **>= 10 distinct primary sources** (`>= 5`/High-Impact `T1-T5`, `>= 2`/High-Uncertainty `T6-T10`; 0 blogs/filler).
4. **Step 4 — Red-Team, 2-Stage FP & `N^2`:** *Stage 1:* concrete exploit path inside scope. *Stage 2:* `./docs/security/` waivers + 4 facets (*jurisdiction, scale, exposure, runtime*); log compromises as `shortcut: <boundary>, <review_trigger>`. Probe CVEs/deprecations, compare Before/After vs Step 3 norms, verify `node_a_id <-> node_b_id`.
5. **Step 5 — 5 Repair Archetypes & Rollback (`max 5`):** Pick *Refactoring*, *Boundary Tightening*, *Component Substitution*, *Recalibration*, or *Fail-Closed Fallback*; verify pre-approval on scratch/reasoning, roll back to Step 1 (`max 5` rollbacks/topic; else `⛔ Fail-closed`). `[VERIFIED_PASS]` requires `⚙️`/`🔎`.
- **Statuses:** `🔴 Proven` (reproduced `⚙️`) | `🟠 Likely` (strong source/reasoning, not reproduced) | `❓ Unverified` (missing env/input/access/source) | `🔁 Fixed` (applied & retested) | `⛔ Fail-closed` (cannot fix safely) | `✅ No finding` (verified check).

## Phase 4 Remediation, Isolation & Planner Mode

- **Approval & Delegation:** Present fixes by severity (1 Q + recommendation); skip Phase 4 execution in planner mode. Apply smallest guard-preserving fix (`Model="pro"` for T3 security fixes via `skill:fp/execute`). Batch `compress_context(file_path=[...])` (`<= 10`/call); deep scans (`>= 3` files) -> read-only MCP subagent (`#schema:point|status|file_line|evidence`); fixes (`>= 2` files / `>= 3` steps) -> `skill:fp/execute`.
- **Re-Test, Gate & Secrets:** Re-run exploit proof (fails) + suite; pass Blind Judge vs norm (`max 3` rounds -> `⛔ Fail-closed`). Rotate leaked secrets; keep secrets out of chat/source/docs. In planner mode, merge Phase 0 into Grill, persist `./docs/{security,reference,structure}/` post-approval (`Ref-ID <-> Node-ID <-> Decision-ID`), maintain `./docs/security/01-security-baseline.md`.
