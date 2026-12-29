# `context-compressor` MCP Server (`compress_context`)

> Deterministic, 100% lossless context compression for orchestrator progressive reading (Phase 1), code/config audits (Phase 2), and clean code-subagent context packs (Phase 4/5).

## Features

- **Progressive Skill, Library & Domain Routing (`skill-tree`, `library-tree`, `domain-tree`)**: Resolves `skill:<node>`, `library:<target>`, and hidden `domain:<name>` / `domain:<name>/<subfile>` (auto-bundling L0 invariants unless `section="--no-l0"`, plus `# Resolved Domain Paths` for hidden domain skills) within `<= 10,240 B`.
- **Workspace-Bounded, Multi-Root & Multi-Path (`<= 10` paths/call, `<= 10,240 B`)**: Resolves `file_path` (`str | list[str]`, supporting `AliasChoices("file_path", "paths", "files", "path", "file", "filepath")`) strictly inside `workspace_root` (single or `;`/`,` multi-roots, rejecting outside traversals). Single-element lists unwrap identically to single strings; multi-path calls format `# === <path> ===` blocks, preserve exact-edit slices (`--raw-lines`/`LA-LB`, `--exact-symbol`, `--raw-section`) unclipped with `# ERROR: Batch budget (10240 B) reached before ...` on overflow (never rejecting `idx_item == 0` `<= 10,240 B` prematurely), redistribute slack in normal/summary reads, and append `## Playbook brief (auto)` at most once.
- **Dual-Channel Stdlib CLI (`0` `fastmcp`/`pydantic` import overhead)**: Run `python server.py <file_path ...> [-s section] [-q filter_query] [-w workspace_root] [--no-dsv]` (`nargs="+"`); catches exceptions as clean `ERROR:` on `stderr` + exit `1` without tracebacks, and exits `1` only on real errors or `# ERROR: Batch budget` notices (leaving valid files whose contents include `ERROR:` text at exit `0`).
- **Python & TS/JS AST Source Code Extraction (`.py`, `.ts`, `.tsx`, `.js`, `.jsx`)**:
  - `section="--signatures"` (or `--outline`): extracts Python AST imports, top-level constants, classes, and function/method signatures with type annotations, 1st docstring line, and `# L<start>-L<end>` line ranges (and TS/JS `import`/`export`/`interface`/`type`/`class`/`function` signatures with line numbers).
  - `section="func1,ClassA"` / `--exact-symbol:fn`: extracts the exact verbatim source lines (including decorators) prefixed with `# L<start>-L<end>`.
  - Without `section`: collapses multiple consecutive blank lines outside multiline strings into at most 1 blank line.
- **Lossless Markdown & Text Compaction (`.md`, `.txt`)**:
  - `section="--frontmatter"`: extracts only the YAML frontmatter block (`--- ... ---`).
  - `section="--headings"`: extracts all `#`–`######` headings outside code fences with line numbers (`L<nr>: <heading>`).
  - `section="Why,Scope,Acceptance criteria"`: extracts one or multiple comma-separated sections in a single call, with **exact-match heading precedence** before substring fallback and **multi-section `(start, end)` line-range deduplication** (`0` duplicate sections across overlapping headings).
  - **Automatic Slim Plan-Read**: when reading `./docs/<cat>/NN-*.md` with `section=None`, defaults to YAML frontmatter + 2-col `Decisions` + `Scope (Out)` (`<= 4,500 B`; pass `section="--all"` for full historical verification blocks, while `category: playbook` & `web_evidence` remain unstripped).
  - **Tiered Table Projection (`filter_query="<keywords>"`)**: on `docs/index.md` (`> 60` rows with `>= 1` match), omits non-matching `done`/`superseded` rows with 1 summary line while keeping active rows (falling back to 3-column projection for `0` matches or `<= 60` rows); on unfiltered `> 75`-row reads, projects older `done`/`superseded` rows to 3 columns and strips `Tags` from `#schema:` when all kept `>3`-column rows had tags stripped so `filtered < unfiltered <= 10,240 B`.
  - **Reversible Link Compaction & Never-Larger Guard**: compacts `docs/index.md` `[cat/NN](cat/NN-slug.md)` links losslessly, registers `@mcp.tool(output_schema=None)` for a slim MCP tool list, and guarantees compressed output never exceeds raw input byte size.
  - Converts Markdown tables with $\ge 2$ data rows into Positional Pipe-DSV (`#schema:Col1|Col2` + `val1|val2`) when `dsv_for_flat_lists=True`, while preserving 1-row tables (`|col|`), YAML frontmatter, code fences, URLs, IPs, and identifier casing verbatim.
- **Lossless JSON, CSV/TSV, YAML & TOML Compression (`.json`, `.csv`, `.tsv`, `.yaml`, `.yml`, `.toml`)**:
  - Supports `section="key1,key2"` on JSON objects, converts top-level or nested dict flat lists ($\ge 2$ scalar objects) and `.csv`/`.tsv` files into Positional Pipe-DSV (`#schema:col1|col2...`), minifies general JSON via RFC 8259, and strips full-line `#` comments and extra blank lines from `.yaml`/`.toml`.
- **Grep selector (ctx_search for big files/logs)**: `section="--grep:term1,term2@N"` returns BM25-ranked (in-memory SQLite FTS5, porter) hit lines with line numbers and +-N context (default 2, max 10), hard-capped at <= 9,500 B incl. headers; each comma/space term is one phrase. Falls back to substring match without FTS5.

## Verify

```powershell
uv run --directory mcp/context-compressor pytest tests/test_server.py ../../tests/test_sync_library.py ../../tests/test_verification_gate.py -q
```
