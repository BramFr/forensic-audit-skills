# Plan Template

Save to `./docs/<category>/NN-slug.md` in user's language with exact YAML keys (`docs_tool.py`). Slim `compress_context` returns frontmatter + `Why`, `Decisions`, `Scope (Out)`, `Risks`, `Relations` (`section="Decisions,Scope,Approach,Acceptance criteria"` or `--all`).
- **T1 (`<= 3,200 B`):** Frontmatter + `Why`/`Decisions`/`Scope`/`Approach`/`Acceptance criteria` (`Check:`)/`Risks`/`Relations`.
- **T2 (`<= 4,500 B` slim / `<= 8,000 B` `--all`):** Add `Starting point`, `Plan A -> B -> C`, `shortcut:`.
- **T3 (+ `structure/` & `reference/`):** Add `4-Axis`, Slop-vs-Mastery, `L0..L6` / `Ref-ID` (visual blueprint if `Visual_Deliverable = true`).

```markdown
---
id: feature/01
title: Short specific title
category: feature
status: planned
summary: One-line summary (max ~120 chars).
tags: [area, component]
created: YYYY-MM-DD
updated: YYYY-MM-DD
related: [bugs/02]
---

# Title

## Why
Goal in 2-4 sentences aligned with `index.md`.

## Starting point (audit findings)
- Verified: `Measure > Derive > Ask` (`EV-ID`, `Ref-ID`, `⚙️/📏/🔎/🧮/🧠/👤`), Control Point 1, T3 `4-Axis` & Slop-vs-Mastery.
- Corrected / Unverified: Refuted claims / `❓`, Negative Declaration, `👤`.

## Decisions (Control Point 2)
| Question | Decision | Reason (2 pros, 2 cons, Node/Ref-ID) |
| --- | --- | --- |

## Scope
- In: `#schema:req|ac|evidence_class|reality_var|plan_A_B_C`, `shortcut:`, T3 `structure/` link.
- Out: Explicit exclusions.

## Scaffold (when creating/reshaping modules; else omit)

## Approach
`Plan A -> B -> C` & `End-State N -> Start-State N+1` (`skill:fp/execute` on `>= 2` files/`>= 3` steps).

## Acceptance criteria
Evidence Class (`⚙️/📏/🔎/🧮/🧠/👤`), Triple Falsification (`State 0`, `state_before != state_after`, invariants), Blind Judge.
- [ ] Criterion
  Check: `<read-only local command>` -> `<expected>`

## Risks and open points
- ...

## Relations
- Related: `bugs/02`
```

Missing `Check:` stays `👤`; omit writes/secrets. `bug`: replace `Why` with Symptom/Expected/Reproduce, add Root cause + 7 diagnosis steps. `index.md`: Vision, `Standing constraints` (`<= 15`), `Search keywords` (`30..80`), `Items`, `Modules`.
