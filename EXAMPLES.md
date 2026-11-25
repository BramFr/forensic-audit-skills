# Examples

Concrete before/after illustrations of the principles and skills in this repo.

---

## 1. No Fake Green

**Request:** "Verify that saving the API token works."

❌ **Fake green**
```
POST /settings/token -> 200 OK
Screenshot file exists: settings.png
Result: PASS
```

✅ **Verified**
```
BEFORE  token column: NULL
AFTER   token column: ciphertext (not equal to input), decrypts to input
UI      success message visible, shown after reload
LOG     no plaintext token in app log, console or HAR
Result: PASS
```

---

## 2. Zero-Hardcode Discovery

**Request:** "Test the settings page."

❌ **Hardcoded**
```python
page.goto("/settings")
page.click("#save-btn")
expect(page.locator(".toast")).to_have_text("Saved!")
```
Breaks on a renamed route, id or copy change.

✅ **Discovered at runtime**
```python
for url in crawl(base_url):                       # routes from nav, sitemap, router, OpenAPI
    page.goto(url)
    for control in accessibility_tree(page):      # role + accessible name
        classify(control)                         # input | submit | tab | destructive ...
        interact(control, data=from_schema(control))
```

---

## 3. Closed-Loop Repair (visual)

**Finding:** primary button measured at 32×36 px, below the 44×44 px target.

❌ **Loosen the check**
```python
assert box.height >= 32
```

✅ **Fix the component, re-run, re-capture**
```
Deviation  button 32×36 px           (threshold ≥ 44×44)
Changed    button min-height/width -> 44px via shared design token
Retest     44×44 px ✅   new screenshot captured: settings-interactive
Status     🔁 ROLLBACK→✅
```

---

## 4. Compact Report

```
| # | Type        | BEFORE              | AFTER                 | Source          | Red-team | Screenshots | Status |
|---|-------------|---------------------|-----------------------|-----------------|----------|-------------|--------|
| 1 | Impact      | no session          | JWT stored, 401 on bad| RFC 7519        | token reuse blocked | login-initial, login-interactive | ✅ PASS |
| 2 | Impact      | secret col NULL     | ciphertext in DB      | OWASP ASVS V6   | no plaintext in logs | settings-interactive | ✅ PASS |
| 3 | Uncertainty | target 32×36 px     | 44×44 px              | WCAG 2.5.8      | mobile viewport ok | settings-mobile | 🔁 ROLLBACK→✅ |
```

---

## 5. Project Context Block (site audit)

```
PROJECT: InfraDoc
GOAL: Implement missing Login and Settings pages and verify them visually.
BACKEND: Pydantic V2 + PostgreSQL (SSOT), POST /api/v1/auth/login, JWT + tenant context in a reactive state store.
UX REQUIREMENTS: Hick's Law with smart defaults from INFRADOC_ADMIN_USER / INFRADOC_ADMIN_PASS (local only);
                 Fitts' Law ≥ 44×44 px; inline error messages; progressive disclosure on Settings
                 (1. VCS/GitHub auth: PAT primary, SSH key, username/password;
                  2. tenant & roles: Tenant Admin, Engineer, Viewer, RLS isolation;
                  3. system & database status: PostgreSQL SSOT, encryption).
SECURITY: LBYL; secrets encrypted at rest; never logged in plain text.
ACCEPTANCE: No mocks; SQL proves persistence and encryption; initial + interactive screenshots per page
            stored in test-artifacts, reviewed and approved; 100% coverage of discovered pages.
```

The skill reads this block as **parameters**. Page routes, field names and button labels are still discovered at runtime.

---

## 6. Diagnose Before You Fix (domain-neutral discovery + live standards)

> **Illustrations of the method only.** Never copy numbers or meanings from this table as facts; on every run the agent must execute step 1 (**Discover**) and search live (`search_website`) for the specific make, model, species, stack or jurisdiction and open the primary source (`🔎 SOURCED`). Compact report block: `Symptom | Root cause | Fix | Confirm | Source`.

| # | Topic | 1. Discover & live source hierarchy (`search_website`) | 2–4. Quote, Signal & Guard | 5–7. Hypotheses (cheap test), Fix & Confirm |
|---|-------|-------------------------------------------------------|----------------------------|---------------------------------------------|
| 1 | Software / IT | Derive framework and config from project files; open framework docs + OWASP ASVS / NIST SP 800-63B (free open primary counterpart to ISO/IEC 27001) | Quote the raised exception at its origin frame (`config.py:110`); "startup failed" is only the wrapper. Guard: deliberate fail-closed secret check | Test variable presence/length without printing the secret. Fix: user generates and stores a high-entropy secret in the environment/secret manager. Confirm: startup succeeds AND empty/short values are still rejected |
| 2 | Food / Baking | Derive dough type and process; search food-safety and guild authorities (NVWA / Bakery Hygiene Code / Codex Alimentarius as open counterpart to ISO 22000) | Quote user observation; decisive signal is the first deviation (dough never rose during bulk fermentation), not the flat baked loaf. Guard: food-safety temperature/hygiene limits | Test fermentation activity (levain float/rise test, dough thermometer, salt ratio check). Fix per guild standard; Confirm: measurable volume increase in a marked vessel before baking |
| 3 | Automotive / Mechanical | Ask or derive make/model/VIN; open UNECE Regulation R90 (free full PDF on `unece.org`) and RDW APK handbook (`apk-handboek.rdw.nl`) | Quote symptom (part does not fit / squeals, or diagnostic trouble code). Guard: type approval (ECE R90) and braking safety — never modify a friction part to make it fit | Check OEM/VIN part number and ECE R90 marking; for a trouble code, run the manufacturer's diagnostic swap test. High consequence: stop and have a qualified mechanic fit and test |
| 4 | Animal / Veterinary | Derive species, age and behaviour cue; search veterinary and behaviour guidelines (KNMvD / LICG / peer-reviewed veterinary literature) | Quote behaviour; decisive signal is the pain indicator (whining when touched on the back), not ignoring the cue. Guard: animal welfare and pain exclusion before training | Rule out physical pain first. High consequence (animal in pain): stop training and refer to a veterinarian; only test training variables (distraction, reward timing) after medical clearance |
| 5 | Electrical / Appliance | Derive appliance brand/model and error code; open official manufacturer service/error documentation and electrical safety rules (`wetten.overheid.nl` Bbl / Arbobesluit as open counterpart to NEN 1010 / NEN 3140) | Quote displayed code and symptom; decisive signal is the drain failure + live mains hazard. Guard: de-energise (pull the plug) before touching internal components | After unplugging, inspect filter and hose per manufacturer manual; if the fault is in wiring or internal pump assembly, refer to a certified technician. Confirm: test drain cycle with zero error code |

---

## 7. First-Principles Intake Before You Build (domain-neutral)

> **Illustration of the method only.** `[subject]` and `[parameter]` stand for whatever the request is about. On every run the agent derives the real subject, vocabulary and numbers from the request and from live sources, and never copies them from an example.

**Request:** "Help me design (or tune, or set up) `[subject]`."

❌ **Straight from the wish**
```
Plan: step 1 ... step 12.
[parameter] was guessed, the hard limits were never asked, and the effect on [another part of the system] went unnoticed.
```

✅ **Intake first, delivery later**
```
D1 Baseline      known    current state taken from what you supplied
D2 Target        assumed  "better" is not measurable yet
D3 Constraints   missing  limit that decides everything: asked
D4 Failure modes missing  what breaks if the assumption is wrong: asked
D5-D7            known    side effects, budget and undo path mapped

Questions (3): each with a recommended answer first, or "tell me to decide".
Gate A  chosen mode needs sub-parameter [Y], not supported by the layer below
        -> research loop, matrix repaired from that point, then deliver.
Gate B  numbered list of quality upgrades you did not know to ask for -> you pick.
```

❌ **Deliverable with scaffolding**: step labels, internal parameter dumps and extra captions that nobody asked for.

✅ **Clean deliverable**: only the supplied or approved content; open points and assumptions sit in a short note around it.

---

## 8. Principles Research Before Building (domain-neutral)

> **Illustration of the method only.** Every `[...]` stands for something the agent must look up on every run with live sources. The agent never copies thresholds, rules of thumb or examples from here or from memory.

**Request:** "Make me `[a deliverable of some kind]` for `[an audience]`."

❌ **Built from the wish and from memory**
```
Result is complete, but nobody asked what a good [deliverable] must satisfy:
too much content per unit, details too small for the audience, nothing measured.
```

✅ **Seven dimensions researched first, then the forensic audit, then build, then measure**
```
Phase 0 (or phase 1.5 in docs-first-planner): at least one live search per dimension
  D1 baseline      [what must be known about the starting point]      | [source] 🔎
  D2 target        [success criteria and standards, how measured]     | [source] 🔎
  D3 constraints   [limits and their values]                          | [source] 🔎
  D4 failure modes [where such results usually fail]                  | [source] 🔎
  D5 dynamics      [side effects of one choice elsewhere]             | [source] 🔎
  D6 budget        [normal effort or capacity, what drives it]        | unverified 🔍
  D7 reversibility [one-way steps, safe order, undo]                  | [source] 🔎
Forensic audit supplements: extra criteria, authoritative examples, weak sources challenged
Build    intake, analysis and delivery use the register as evidence
Check    the result is measured against every criterion before delivery;
         a miss goes back for repair; the register stays internal
Note     one short note around the result: criteria met (🔎/⚙️), open points, source gaps
```


---

## 9. Universal Zero-Hardcode Flow Across Domains (Phases 0–11)

> **Illustration of the universal 12-phase flow only.** None of the roles, sources, variables or fallback ladders below are hardcoded in the skills; on every request the agent induces them dynamically via Phase 0 Intent Card, Phase 1.5 5-Query Domain Induction, `Measure > Derive > Ask`, and the Variation Matrix (`Plan A -> Plan B -> Plan C`).

| Phase | Universal Action | Example A: Dog Training (*"Leer mijn pup alleen thuis blijven"*) | Example B: Home Renovation (*"Draagmuur doorbreken voor open keuken"*) | Example C: Culinary (*"Authentieke carbonara voor 6 personen"*) | Example D: Software / Hardware Pipeline (*"Lokale spraak-naar-tekst pipeline"*) |
|---|---|---|---|---|---|
| **0. Intent Card** | `Deliverable: thing\|plan\|process\|advice\|decision`; Unknowns: `MEASURABLE \| DERIVABLE \| USER-ONLY` | `process`; `USER-ONLY`: age, breed, current max duration alone, vocalisation trigger | `plan + process`; `MEASURABLE`: municipal permit rules; `USER-ONLY`: floor span, wall material, upper load | `process`; `DERIVABLE`: scaled ratios for 6 portions; `USER-ONLY`: pan width, heat source, guanciale/pecorino availability | `thing`; `MEASURABLE`: OS, GPU/NPU/CPU/RAM, Python/FFmpeg; `USER-ONLY`: latency vs. accuracy preference |
| **1.5 Domain Induction (5 meta-queries)** | `#schema:discipline\|role\|primary_source_type\|typical_failure` | Veterinary behaviourist, LICG / KNMvD guidelines; failure: flooding panic above threshold | Structural engineer (*constructeur*), Bbl (`wetten.overheid.nl`) / Eurocode NEN-EN 1993; failure: deflection & crack propagation | Traditional Roman culinary guild / food science (egg coagulation thermodynamics); failure: scrambled albumen `> 68 °C` | Systems/ML engineer, ONNX/CUDA/OpenVINO primary docs; failure: OOM crash or silent audio truncation at chunk handoff |
| **1–2. Reality Discovery (`Measure > Derive > Ask`)** | `#schema:variable\|value\|origin\|certainty` | Derive sub-threshold step increments from baseline seconds; ask only `USER-ONLY` home context | Look up Bbl permit rules (`🔎`); calculate beam load envelope (`🧮`); ask `USER-ONLY` span & support measurements | Calculate yolk-to-pecorino emulsion mass for 6 portions (`🧮`); ask `USER-ONLY` stove/pan type | Measure hardware & environment directly via tools (`📏`) before asking any question |
| **3. Variation Matrix (`Plan A -> B -> C`)** | *"Which property of reality can vary and would break this requirement?"* | Stress signal var -> **Plan A**: +15% duration step; **Plan B**: drop to last calm duration; **Plan C**: stop & veterinary pain check | Load/span var -> **Plan A**: HEA steel profile with temp props; **Plan B**: wider flange + portal column; **Plan C**: abort wall removal | Pan temp var -> **Plan A**: off-heat residual emulsion (`58–62 °C`); **Plan B**: double-boiler (*bain-marie*) tempering; **Plan C**: starch-water rescue | Compute var -> **Plan A**: NPU/GPU `float16`; **Plan B**: iGPU `int8`; **Plan C**: CPU streaming chunks with safe load cap |
| **4. 3 Lenses (🛡️ / ⭐ / 😈) + P1–P10 Audit** | 🛡️ Safety/Law, ⭐ Best-in-class, 😈 Red-team (Step 2B) + Fake-green check | 🛡️ Welfare guard (rule out pain first); 😈 debunk "let them cry it out" via peer-reviewed behaviour science (`🔎`) | 🛡️ Mandatory structural calculation & Bbl notification (`👤`); 😈 debunk visual-only non-load-bearing guesses (`🔎`) | 🛡️ Food-safety pasteurisation/freshness; ⭐ glossy starch-fat-protein emulsion without cream; 😈 debunk cream/garlic myths | 🛡️ Cap active load (`<= 65%`), mask secrets; ⭐ zero-drop async handoff; 😈 test whether exit `0` actually wrote all segments |
| **6. Adaptive Grill** | Ask **only** `USER-ONLY` unknowns + trade-offs + `👤` safety confirmations (Smart Default first + Control Point 2) | 3 questions (age/health clearance `👤`, current calm baseline, camera/setup) | 4 questions (structural engineer report `👤`, span/material, shoring access, finish) | 3 questions (heat source & pan capacity, ingredient substitutions, serving timing) | 3 questions (target turnaround vs. accuracy, speaker diarisation choice, output format) |
| **8–11. Evidence Gate, Anti-Slop (`End-State N -> Start-State N+1`, `>10k stars` / Guild Benchmark) & Honest Report** | `⚙️\|📏\|🔎\|🧮\|🧠\|👤` (`claim > evidence -> ❓`, Source-Instruction vs. Target-Medium Separation), $N/N$ Proportion/Collision Audit + Critical Assessor Veto, `./docs/reference/` & Honest Final Report | Protocol scored against ⭐ desensitisation rubric (`End-State N -> Start-State N+1` calm duration handoff); `👤` checklist: daily calm-sign log & vet check if distress persists | Plan scored against ⭐ structural safety rubric ($N/N$ propping -> beam -> load-transfer continuity); `👤` mandatory sign-off by accredited structural engineer before propping | Step-by-step thermal protocol scored against ⭐ guild emulsion rubric (`End-State N -> Start-State N+1`); `👤` visual gloss & `60 °C` probe check | Executed (`⚙️`) and measured (`📏`) end-to-end in target medium (benchmarked against `>10k stars` reference architectures); Negative Declaration + `👤` audio spot-check |

### The 6 Universal Evidence Classes (Phase 4 & Phase 9 Gate)

| Class | Label | Definition | Upgrade / Downgrade Rule |
|---|---|---|---|
| `⚙️` | **Executed** | Command, test, simulation or procedure actually run with real observed output | Highest empirical proof for executable steps |
| `📏` | **Measured** | Direct physical, file (`file:line`), sensor or environment measurement | Highest empirical proof for existing state |
| `🔎` | **Sourced** | Primary authority source (law, formal standard, regulator, primary spec, peer-reviewed science) opened and verified | Highest proof for external norms & mechanisms |
| `🧮` | **Calculated** | Verified mathematical, thermodynamic, structural or tool calculation from proven inputs | Valid when inputs are `📏`/`🔎`; otherwise `❓` |
| `🧠` | **Reasoned** | Logical inference or first-principles expectation without direct execution or primary source | Never counts as `✅`; must be labeled `🧠` / `🟡` |
| `👤` | **User-verified** | Placed on the explicit checklist for confirmation by the user or an accredited specialist | Required for physical/safety-critical steps outside AI tool reach |

> **Hard Gate (`claim > evidence -> ❓`):** Any claim presented with higher certainty than its achieved evidence class is automatically downgraded to `❓` and listed in the **Honest Final Report** alongside the **Negative Declaration** (what could not be tested and why) and the **`👤` verification checklist**.

---

## 10. Depth-4 Recursive Tree Decomposition (`L0 -> L1 -> L2 -> L3 -> L4`), 13 Node Questions & 6 Leaf Criteria Across 5 Domains

> **Illustration of the Depth-4 Tree (`WBS 100% Rule` + `HTN Primitive Leaf`) and `./docs/structure/NN-slug.md` persistence.** Every composite request is expanded from `L0` (Root Goal) -> `L1` (Main Branches: 3–6 sub-topics + 4 lifecycle safeguards) -> `L2` (Sub-parts) -> `L3` (Components) -> `L4` (Executable Leaf Nodes), checked against the **13 Universal Node Questions**, **6 Leaf Termination Criteria**, **Web-Verified Leaf Pruning** (`search_website`), and **3-Fold Gap Check**.

| Domain (`L0` Root Goal) | `L1` Main Branch -> `L2` Sub-part -> `L3` Component -> `L4` Executable Leaf Node | 13 Node Questions Coverage (incl. Cost Q9, Maintenance Q11, Signaling Q12) | 6 Leaf Criteria (`Value + Unit + Primary Source + Date` & Target-Medium Metric) |
|---|---|---|---|
| **1. Software & Local Hardware** (*Local speech recording, translation & summary app*) | `L0` App -> `L1.2` Inference Pipeline -> `L2.2.1` Compute Routing & VAD -> `L3.2.1.2` Streaming Chunk Handoff -> `L4.2.1.2.1` Silero-VAD `30 s` window with `2.0 s` overlap + `NPU float16 -> iGPU int8 -> CPU int8` fallback (`<= 65%` load cap) | Q1–Q8: real-time transcription without clipping; Q9 (Cost): `<= 4.2 GB` RAM / `0 EUR` cloud API; Q11 (Maintenance): model hash pin + thermal throttle cooldown; Q12 (Signaling): WER/RTF drift alert when `RTF > 0.85` | Value/Source: `RTF <= 0.85`, `overlap = 2.0 s` (ONNX Runtime / Silero VAD docs, 2026-11); Metric: `0` dropped boundary words across `60 min` stream (`⚙️/📏`) |
| **2. Interactive Simulation** (*Single-file HTML Solar System Explorer*) | `L0` Explorer -> `L1.1` Astrodynamics Engine -> `L2.1.2` Kepler Solver -> `L3.1.2.1` Newton-Raphson Iteration -> `L4.1.2.1.1` Solve $M = E - e\sin E$ to $|f(E_k)| \le 10^{-12}\text{ rad}$ (`max 12` steps) on JPL Standish (1992) Table 1 elements | Q1–Q8: exact 2-body heliocentric state; Q9 (Cost): `< 0.4 ms/frame` CPU budget, `<= 160k` tokens; Q11 (Maintenance): J2000 secular rates $\dot{a},\dot{e},\dot{I},\dot{L},\dot{\varpi},\dot{\Omega}$ valid `1800–2050 AD`; Q12 (Signaling): console/trace invariant fail if residual `> 1e-12 rad` | Value/Source: `tol <= 1e-12 rad`, epoch `J2000.0` (NASA JPL Standish 1992, verified 2026-11); Metric: Playwright headless oracle `10/10` stages (`⚙️/📏`) |
| **3. Living Organism / Person** (*Dog training: overcoming puppy separation anxiety*) | `L0` Calm Alone Training -> `L1.2` Sub-Threshold Desensitisation -> `L2.2.1` Departure Cue Neutralisation -> `L3.2.1.1` Micro-Absence Ladder -> `L4.2.1.1.1` Start at `0.70 × baseline_calm_seconds`, increment `+15%` only after `3/3` sessions with `0` vocalisation/pacing/panting | Q1–Q8: stress-free solitude; Q9 (Cost): `20 min/day` owner time + webcam; Q11 (Maintenance): weekly random-duration maintenance reps; Q12 (Signaling): return to previous step immediately on first lip-lick/yawn/freeze cue | Value/Source: sub-threshold `<= 70%` baseline, `0` distress signals (KNMvD / LICG / Overall 2013 veterinary behaviour guidelines, 2026-11); Metric: video log `👤` |
| **4. Physical Construction** (*Home renovation: removing load-bearing wall for open kitchen*) | `L0` Wall Removal -> `L1.2` Structural Support & Shoring -> `L2.2.2` Steel Portal Installation -> `L3.2.2.1` HEA Beam & Dry-Pack Mortar -> `L4.2.2.1.1` Install `HEA 200 S235` on `150×150×15 mm` bearing plates with `K70` shrink-free mortar (`28-day >= 60 N/mm²`) + `60 min` fire-board casing | Q1–Q8: load transfer & fire safety; Q9 (Cost): engineer calc + steel + Bbl notification budget; Q11 (Maintenance): `60 min` fire resistance (Bbl) + corrosion primer; Q12 (Signaling): laser level deflection check `<= L/500` (`<= 7.2 mm` on `3.6 m` span) before prop removal | Value/Source: `w_max <= L/500` (NEN-EN 1993-1-1 / Bbl `wetten.overheid.nl`, 2026-11); Metric: accredited structural engineer sign-off + laser measurement (`👤/📏`) |
| **5. Organization & Process** (*24/7 incident & onboarding workflow for operations team*) | `L0` 24/7 Ops Workflow -> `L1.3` Shift Handoff & Escalation -> `L2.3.1` Structured Shift Transfer -> `L3.3.1.1` I-PASS Handoff Protocol -> `L4.3.1.1.1` Written + verbal `I-PASS` sync (`<= 10 min`) at shift boundary with mandatory read-back of active Sev-1/Sev-2 incidents and `MTTA <= 5 min` | Q1–Q8: zero dropped incidents at shift change; Q9 (Cost): `10 min` overlap per `8 h` shift; Q11 (Maintenance): monthly blameless post-mortem & runbook pruning; Q12 (Signaling): pager escalation to backup lead if unacknowledged at `T + 300 s` | Value/Source: `I-PASS` read-back reduces handoff errors by `23–30%` (NEJM Starmer et al. 2014 / SRE Workbook, 2026-11); Metric: `100%` signed handoff log & `MTTA <= 5 min` (`📏/👤`) |
