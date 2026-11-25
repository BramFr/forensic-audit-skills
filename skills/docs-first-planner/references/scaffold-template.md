# Scaffold Template

Use when creating or reshaping modules; skip for small edits inside one module. Includes a plan **Scaffold section** (linked to `./docs/structure/NN-slug.md` `L0..L6` & `./docs/reference/NN-slug.md` `Ref-ID`) and post-approval `MODULE.md` contracts. Work out options, recommend one, and ask in plain language during Grill using `Ref-ID` sources.

## 1. Scaffold Section in the Plan

```markdown
## Scaffold
| Choice | Decision | Why (`L0..L6` Node & `Ref-ID`) |
| --- | --- | --- |
| Storage / state | <option> | <rationale + L0..L6 + Ref-ID> |
| Stack / runtime | <option> | <rationale + L0..L6 + Ref-ID> |

Tree: `src/<mod_a>/ (MODULE.md, <file>)`, `src/<mod_b>/ (MODULE.md)`. Dependency (acyclic): `<mod_b> -> <mod_a>`.

| Module | `L0..L6` & `Ref-ID` | Does | Does NOT do | May depend on |
| --- | --- | --- | --- | --- |
| src/<mod_a> | `L3.x / REF-01` | <in -> out> | <excluded> | (none) |
| src/<mod_b> | `L3.y / REF-02` | <in -> out> | <excluded> | src/<mod_a> |

Key interfaces: `<DataShape> { <fields> }`; `<op>(<in>: <T>) -> list[<DataShape>]`
Overlap search: `<pattern, hits, reuse / extend / new>`
```

**Check:** Choices cite `Ref-ID`; modules stay single-purpose and non-overlapping; dependency graph is acyclic; interfaces defined once; each `Does NOT do` / forbidden edge has a read-only local `Check:`.

## 2. `MODULE.md` per Module Folder (Post-Approval)

`docs_tool.py modules` indexes `MODULE.md` via 1-line `summary` (`<= 120` chars) and `keywords`:

```markdown
---
summary: One line: module scope and exclusion.
keywords: [<k1>, <k2>, <k3>]
depends_on: [src/other]
related_refs: [reference/01, structure/01]
status: planned
---
# <module name>

## Purpose
2-3 lines (`L0..L6` node & `Ref-ID`).

## Boundaries
- Does: ...
- Does NOT do: ... (and target module)
- May depend on: ... Must not depend on: ...

## Interfaces
Signatures and shapes (no bodies/secrets; optional diagram).

## Checks
- `Check: <read-only local command> -> <expected result>`
```

Add `# Boundaries: see MODULE.md` in key files; set `status: planned` until checks pass, then `done`. Keep deep detail in plan/`reference/` docs.
