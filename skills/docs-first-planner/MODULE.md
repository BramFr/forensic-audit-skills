---
summary: Docs-first planning skill-tree (L0..L1/L2) and stdlib docs_tool.py CLI for check, index, verify, brief, and sweep.
keywords: [docs-first-planner, skill-tree, docs_tool, web-evidence, playbook, sweep, inv-03]
depends_on: []
status: done
---
# skills/docs-first-planner

## Purpose
Provides the progressive `docs-first-planner` skill-tree (`SKILL.md` router + `references/tree/` leaves around `l0-kernel-invariants.md`, including early Phase 0.5/1 `skill:planner/skill-compiler` + `references/skill-blueprint.md`), the stdlib `security_gate.py` skill validator, and the stdlib CLI `skills/docs-first-planner/scripts/docs_tool.py` to manage `./docs/` as a Single Source of Truth: numbering (`next`), compact Active & Recent indexing (`index`, `modules`, `docs/archive/index.md`), schema/evidence/playbook/`INV-03` validation (`check`), SQLite WAL quote verification (`verify`), playbook briefing (`brief`, `playbook`, `plan-search`), and safe archiving/restoration (`sweep [--done-before N] [--keep ID] [--apply]`, `archive-get`, `restore`).

## Boundaries
- **Does**: Keeps `docs/index.md` synchronized (full list at `<= 28` active items; Active & Recent window above `28` items keeping `planned`/`in-progress`, `playbook/*`, `Standing constraints` citations, and the newest 2 `done` items per category, plus `docs/archive/index.md` for archived/omitted older `done` items); excludes `MODULE.md` from `INV-03` scans on `skills/`; never archives `web_evidence/` or `playbook/` via `sweep`.
- **Does NOT do**: Performs no network requests (`search_website` lives in `mcp/web-search`), modifies no files outside `--apply` / `--fix` / `index` / `modules`, and executes only safe idempotent `related` backlinks and index-table sync on `check --fix`.
- **May depend on**: Python stdlib (`argparse`, `datetime`, `hashlib`, `importlib`, `json`, `os`, `pathlib`, `re`, `shutil`, `sqlite3`, `stat`, `subprocess`, `sys`, `tempfile`, `unicodedata`, `urllib.parse`) and sibling `safe_sanitize.py`. **Must not depend on**: `fastmcp`, `pydantic`, `curl_cffi`, `playwright`.

## Interfaces
```text
python -B skills/docs-first-planner/scripts/docs_tool.py [--docs PATH]
  {next <cat>|index [--strict]|modules|check [--json] [--fix] [--dry-run]|lookup <q>|verify [--strict] [--judge-pack]|playbook|brief [--hook]|plan-search|sweep [--done-before N] [--keep ID] [--apply]|archive-get <q>|restore <id>}
python -B skills/docs-first-planner/scripts/security_gate.py <path/to/skills/domain>
```

## Checks
- `Check: uv run --directory mcp/web-search pytest -o pythonpath=. ../../skills/docs-first-planner/tests/ -q --tb=short`
