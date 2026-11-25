# Subject Playbook Template (`M7`)

Save to `./docs/playbook/NN-<slug>.md` (`<= 9,500 B`/file; split by facet cluster) with `category: playbook` (`docs_tool.py`).

- **Evidence & Depth:** Claims outside `## Hypotheses (🧠)` / `## Candidate (unreviewed)` cite `>= 1` `EV-ID`; `retro` enters `## Candidate (unreviewed)` (`EV-ID` + `SUPPORTS`). Depth Floor: `>= 1` mechanism, `>= 3` params, `>= 1` `Check:`, `>= 2` failures, `>= 1` expectation, `>= 1` contrastive row, T1/2 on safety. Record RFC 3986 hosts in `./docs/reference/NN-<slug>.md` (`#schema:body|host|tier|scope`).

```markdown
---
id: playbook/01
title: Short subject playbook title
category: playbook
status: done
summary: Mechanisms, parameters, procedures, and failure modes for <subject>.
tags: [playbook, <facet-tags>]
created: YYYY-MM-DD
updated: YYYY-MM-DD
related: [feature/NN, reference/NN, web_evidence/NN]
---

# Subject Playbook: <Subject> (`playbook/01`)

## Scope and applicability
- Jurisdiction / scale / medium / conditions (`🧠` gate per `EV-*`)

## Mechanism and first principles
- `<Mechanism>` (`EV-...`)

## Decision rules
- When `<condition>` -> `<action>` (`EV-...`)

## Procedures
1. `<Step>` — Precondition / Action / Check / Rollback (`EV-...`)

## Parameters
#schema:name|value|unit|range_or_tolerance|ev_id|tier|verified
`<param>`|`<val>`|`<unit>`|`<range>`|`EV-...`|`1`|`YYYY-MM-DD`

## Failure modes and early warnings
#schema:symptom|cause|fix|ev_id
`<symptom>`|`<cause>`|`<fix>`|`EV-...`

## Expectations
- Baseline: `<target/range>` (`EV-...`)

## Contrastive slop-vs-mastery
#schema:aspect|slop_antipattern|mastery_mechanism|ev_id
`<aspect>`|`<failure>`|`<mechanism>`|`EV-...`

## Conflicts and open questions
- `<Conflict or threshold gap>` (`EV-...`)

## Hypotheses (🧠)
- `<Unsourced heuristic>` (`🧠`)

## Candidate (unreviewed)
- `<Harvested retro; EV-linked + SUPPORTS>` (`EV-...`)

## Evidence index
#schema:ev_id|tier|stability|last_verified|facet
`EV-...`|`1`|`immutable`|`YYYY-MM-DD`|`<facet>`

## Relations
- Related: `web_evidence/NN`, `reference/NN`, `feature/NN`
```
