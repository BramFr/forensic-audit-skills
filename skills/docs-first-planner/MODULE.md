---
summary: Docs-first planning skill-tree (L0..L1/L2) en stdlib docs_tool.py CLI voor check, index, verify, brief & sweep.
keywords: [docs-first-planner, skill-tree, docs_tool, web-evidence, playbook, sweep, inv-03]
depends_on: []
status: done
---
# skills/docs-first-planner

## Purpose
Levert de progressieve `docs-first-planner` skill-tree (`SKILL.md` router + `references/tree/` bladeren rond `l0-kernel-invariants.md`) en het stdlib CLI-gereedschap `scripts/docs_tool.py` om `./docs/` als Single Source of Truth te beheren: nummering (`next`), compact Active & Recent indexering (`index`, `modules`, `docs/archive/index.md`), schema-/evidence-/playbook-/INV-03-validatie (`check`), SQLite WAL quote-verificatie (`verify`), playbook-briefing (`brief`, `playbook`, `plan-search`) en veilige archivering (`sweep [--done-before N] [--keep ID] [--apply]`).

## Boundaries
- **Does**: Houdt `docs/index.md` gesynchroniseerd (volledig bij `<= 28` actieve items; Active & Recent venster bij `> 28` items met `planned`/`in-progress`, `playbook/*`, `Standing constraints`-citaties en nieuwste 2 `done` per categorie, plus `docs/archive/index.md` voor gearchiveerde/weggelaten oudere `done`-items); sluit `MODULE.md` uit van `INV-03`-scans op `skills/`; archiveert via `sweep` nooit `web_evidence/` of `playbook/`.
- **Does NOT do**: Doet geen netwerkrequests (`search_website` leeft in `mcp/web-search`), wijzigt buiten `--apply` / `--fix` / `index` / `modules` geen schijfbestanden, en voert bij `check --fix` uitsluitend veilige idempotente `related`-backlinks en indextabel-sync uit.
- **May depend on**: Python stdlib (`argparse`, `datetime`, `hashlib`, `json`, `os`, `pathlib`, `re`, `shutil`, `sqlite3`, `subprocess`, `sys`, `tempfile`, `urllib.parse`). **Must not depend on**: `fastmcp`, `pydantic`, `curl_cffi`, `playwright`.

## Interfaces
```text
python -B skills/docs-first-planner/scripts/docs_tool.py [--docs PATH]
  {next <cat>|index [--strict]|modules|check [--json] [--fix] [--dry-run]|lookup <q>|verify [--strict] [--judge-pack]|playbook|brief [--hook]|plan-search|sweep [--done-before N] [--keep ID] [--apply]}
```

## Checks
- `Check: .\mcp\web-search\.venv\Scripts\python.exe -m pytest skills/docs-first-planner/tests/test_docs_tool.py -q --tb=short`
