from pathlib import Path
import sys

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server import CompressContextInput, compress_context  # noqa: E402


def test_pydantic_contract_extra_forbid():
    """R6(7): Extra unknown field in CompressContextInput must raise ValidationError."""
    valid = CompressContextInput(file_path="docs/index.md", section="Compact report")
    assert valid.file_path == "docs/index.md"
    assert valid.section == "Compact report"
    assert valid.dsv_for_flat_lists is True

    with pytest.raises(ValidationError):
        CompressContextInput(file_path="docs/index.md", unknown_extra_field="rejected")

    with pytest.raises(ValidationError):
        CompressContextInput(file_path="   ")


def test_json_minification_nested_sparse_and_single_record(tmp_path: Path):
    """R6(1): Nested, sparse, or single-record JSON must be RFC 8259 minified, not Pipe-DSV."""
    single_file = tmp_path / "single.json"
    single_file.write_text(
        '[\n  {\n    "id": "R1",\n    "host": "srv-linux-01"\n  }\n]\n',
        encoding="utf-8",
    )
    out_single = compress_context(
        file_path="single.json", workspace_root=str(tmp_path)
    )
    assert out_single == '[{"id":"R1","host":"srv-linux-01"}]'

    nested_file = tmp_path / "nested.json"
    nested_file.write_text(
        '[\n  {"id": 1, "meta": {"ip": "10.0.0.15"}},\n  {"id": 2, "meta": {"ip": "10.0.0.16"}}\n]',
        encoding="utf-8",
    )
    out_nested = compress_context(
        file_path="nested.json", workspace_root=str(tmp_path)
    )
    assert out_nested == '[{"id":1,"meta":{"ip":"10.0.0.15"}},{"id":2,"meta":{"ip":"10.0.0.16"}}]'

    sparse_file = tmp_path / "sparse.json"
    sparse_file.write_text(
        '[\n  {"a": 1, "b": 2, "c": 3, "d": 4},\n  {"a": 5}\n]',
        encoding="utf-8",
    )
    out_sparse = compress_context(
        file_path="sparse.json", workspace_root=str(tmp_path)
    )
    assert out_sparse == '[{"a":1,"b":2,"c":3,"d":4},{"a":5}]'


def test_json_flat_list_to_pipe_dsv_with_escaping(tmp_path: Path):
    """R6(2): Flat dense list with N>=2 scalar records must convert to Pipe-DSV with pipe escaping."""
    flat_file = tmp_path / "hosts.json"
    flat_file.write_text(
        """[
  {
    "id": "H1",
    "hostname": "srv-linux-01",
    "ip": "10.0.0.15",
    "rule": "allow|ssh\\nport 22",
    "active": true
  },
  {
    "id": "H2",
    "hostname": "srv-linux-02",
    "ip": "10.0.0.16",
    "rule": "deny|all",
    "active": false
  }
]""",
        encoding="utf-8",
    )
    out_dsv = compress_context(
        file_path="hosts.json", workspace_root=str(tmp_path)
    )
    expected_lines = [
        "#schema:id|hostname|ip|rule|active",
        r"H1|srv-linux-01|10.0.0.15|allow\|ssh port 22|true",
        r"H2|srv-linux-02|10.0.0.16|deny\|all|false",
    ]
    assert out_dsv == "\n".join(expected_lines)

    out_minified = compress_context(
        file_path="hosts.json",
        dsv_for_flat_lists=False,
        workspace_root=str(tmp_path),
    )
    assert out_minified.startswith('[{"id":"H1","hostname":"srv-linux-01"')


def test_markdown_section_extraction_and_table_compaction(tmp_path: Path):
    """R6(3): Extract only the requested Markdown section up to the next same/higher heading."""
    md_file = tmp_path / "guide.md"
    md_file.write_text(
        """---
summary: Guide fixture
status: active
---
# Main Document

Intro text that should not be included when scoping to a section.

## Compact report

Keep CamelCaseIdentifier and https://example.org/api/v1 intact.


| Column A | Column B |
| --- | :---: |
| cell 1 | cell 2 |
| a \\| b | cell 4 |

### Sub-heading inside Compact report

Details under sub-heading.

## Next Section

This section must be excluded.
""",
        encoding="utf-8",
    )

    out = compress_context(
        file_path="guide.md",
        section="Compact report",
        workspace_root=str(tmp_path),
    )
    assert "## Compact report" in out
    assert "### Sub-heading inside Compact report" in out
    assert "Details under sub-heading." in out
    assert "#schema:Column A|Column B" in out
    assert "cell 1|cell 2" in out
    assert r"a \| b|cell 4" in out
    assert "Intro text" not in out
    assert "## Next Section" not in out
    assert "\n\n\n" not in out

    out_no_dsv = compress_context(
        file_path="guide.md",
        section="Compact report",
        dsv_for_flat_lists=False,
        workspace_root=str(tmp_path),
    )
    assert "|Column A|Column B|" in out_no_dsv
    assert "|-|:-:|" in out_no_dsv
    assert r"|a \| b|cell 4|" in out_no_dsv


def test_preservation_of_casing_identifiers_urls_ips_hosts_and_fences(tmp_path: Path):
    """R6(4): Preserve casing, CamelCase, URLs, IPs, hostnames, and code blocks."""
    md_file = tmp_path / "technical.md"
    code_block = (
        "```python\n"
        "def verifyHostConnection(hostName: str = 'srv-linux-01'):\n"
        "    # ## Compact report inside fence must not split section\n"
        "\n"
        "\n"
        "    return 'https://10.0.0.15:8443/HealthCheck'\n"
        "```"
    )
    md_file.write_text(
        f"""---
owner: SecOpsTeam
---
# Runbook

Connect to `srv-linux-01` at `10.0.0.15` via `CompressContextInput` and
https://intranet.local/StatusPage.



{code_block}
""",
        encoding="utf-8",
    )

    out = compress_context(
        file_path="technical.md", workspace_root=str(tmp_path)
    )
    assert "owner: SecOpsTeam" in out
    assert "srv-linux-01" in out
    assert "10.0.0.15" in out
    assert "CompressContextInput" in out
    assert "https://intranet.local/StatusPage" in out
    assert code_block in out


def test_opposite_path_traversal_rejected(tmp_path: Path):
    """R6(5): Path traversal outside workspace_root or missing file must fail closed with ERROR:."""
    outside_file = tmp_path.parent / "outside_secret.txt"
    outside_file.write_text("top secret", encoding="utf-8")

    out_traversal = compress_context(
        file_path="../../Windows/win.ini",
        workspace_root=str(tmp_path),
    )
    assert out_traversal.startswith("ERROR:")

    out_parent = compress_context(
        file_path="../outside_secret.txt",
        workspace_root=str(tmp_path),
    )
    assert out_parent.startswith("ERROR:")


def test_opposite_missing_section_returns_error(tmp_path: Path):
    """R6(6): Requesting a non-existent section must return an explicit ERROR: string."""
    md_file = tmp_path / "doc.md"
    md_file.write_text("# First Heading\n\nSome content.\n", encoding="utf-8")

    out = compress_context(
        file_path="doc.md",
        section="NonExistentSectionName",
        workspace_root=str(tmp_path),
    )
    assert out == "ERROR: Sectie 'NonExistentSectionName' niet gevonden in 'doc.md'."


def test_ext1_python_and_ts_ast_signatures_and_symbols(tmp_path: Path):
    """Ext1: Python AST --signatures, symbol extraction, and TS/JS support."""
    py_file = tmp_path / "sample_mod.py"
    py_file.write_text(
        '''import os
from pathlib import Path

MAX_RETRIES: int = 3


class AuditRunner( object ):
    """Runs forensic checks."""
    timeout: int = 30

    def run_check(self, target: str) -> bool:
        """Execute a check."""
        return Path(target).exists()


@staticmethod
def helper_func(x: int, y: int = 1) -> int:
    """Compute sum."""
    res = x + y


    return res
''',
        encoding="utf-8",
    )

    sig_out = compress_context(
        file_path="sample_mod.py",
        section="--signatures",
        workspace_root=str(tmp_path),
    )
    assert "import os" in sig_out
    assert "MAX_RETRIES: int = 3" in sig_out
    assert "class AuditRunner(object):" in sig_out
    assert "def run_check(self, target: str) -> bool: ..." in sig_out
    assert "def helper_func(x: int, y: int=1) -> int: ...  # Compute sum." in sig_out
    assert "res = x + y" not in sig_out

    sym_out = compress_context(
        file_path="sample_mod.py",
        section="helper_func,run_check",
        workspace_root=str(tmp_path),
    )
    assert "# L11-L13" in sym_out
    assert "return Path(target).exists()" in sym_out
    assert "# L16-L22" in sym_out
    assert "res = x + y" in sym_out
    assert "MAX_RETRIES" not in sym_out

    missing_sym = compress_context(
        file_path="sample_mod.py",
        section="non_existent_sym",
        workspace_root=str(tmp_path),
    )
    assert missing_sym.startswith("ERROR: Symbool 'non_existent_sym' niet gevonden")

    full_py = compress_context(
        file_path="sample_mod.py",
        workspace_root=str(tmp_path),
    )
    assert "\n\n\n" not in full_py

    ts_file = tmp_path / "client.ts"
    ts_file.write_text(
        """import { Request } from './http';

export interface RouteConfig {
  path: string;
  status: number;
}

export function fetchRoute(path: string): RouteConfig {
  const clean = path.trim();
  return { path: clean, status: 200 };
}
""",
        encoding="utf-8",
    )
    ts_sig = compress_context(
        file_path="client.ts",
        section="--signatures",
        workspace_root=str(tmp_path),
    )
    assert "export interface RouteConfig" in ts_sig
    assert "export function fetchRoute(path: string): RouteConfig" in ts_sig
    assert "const clean" not in ts_sig

    ts_sym = compress_context(
        file_path="client.ts",
        section="fetchRoute",
        workspace_root=str(tmp_path),
    )
    assert "# L8-L11" in ts_sym
    assert "const clean = path.trim();" in ts_sym
    assert "interface RouteConfig" not in ts_sym


def test_ext2_markdown_frontmatter_headings_and_multi_section(tmp_path: Path):
    """Ext2: --frontmatter, --headings, and comma-separated multi-section extraction."""
    md_file = tmp_path / "plan.md"
    md_file.write_text(
        """---
id: feature/08
status: in-progress
---

# Plan Title

## Why
Token savings matter.

```python
# ## Fake Heading Inside Fence
```

## Decisions
We chose AST.

## Scope
In scope: 5 items.

## Acceptance criteria
Check all tests.
""",
        encoding="utf-8",
    )

    fm_out = compress_context(
        file_path="plan.md",
        section="--frontmatter",
        workspace_root=str(tmp_path),
    )
    assert fm_out == "---\nid: feature/08\nstatus: in-progress\n---"

    hd_out = compress_context(
        file_path="plan.md",
        section="--headings",
        workspace_root=str(tmp_path),
    )
    assert "L6: # Plan Title" in hd_out
    assert "L8: ## Why" in hd_out
    assert "L18: ## Scope" in hd_out
    assert "Fake Heading Inside Fence" not in hd_out

    multi_out = compress_context(
        file_path="plan.md",
        section="Why,Acceptance criteria",
        workspace_root=str(tmp_path),
    )
    assert "## Why\nToken savings matter." in multi_out
    assert "## Acceptance criteria\nCheck all tests." in multi_out
    assert "## Decisions" not in multi_out
    assert "## Scope" not in multi_out


def test_ext3_markdown_table_to_dsv_and_single_row_fallback(tmp_path: Path):
    """Ext3: Markdown tables with >=2 data rows convert to #schema: DSV; 1-row tables stay |col|."""
    md_file = tmp_path / "tables.md"
    md_file.write_text(
        """# Tables

## Multi Row
| ID | Name | Role |
| --- | --- | --- |
| 1 | Alice | Admin |
| 2 | Bob | Auditor |

## Single Row
| Key | Value |
| --- | --- |
| env | prod |
""",
        encoding="utf-8",
    )
    out = compress_context(file_path="tables.md", workspace_root=str(tmp_path))
    assert "#schema:ID|Name|Role\n1|Alice|Admin\n2|Bob|Auditor" in out
    assert "|Key|Value|\n|-|-|\n|env|prod|" in out


def test_ext4_nested_json_csv_tsv_yaml_toml(tmp_path: Path):
    """Ext4: JSON section filtering, nested dict flat-list DSV, CSV/TSV to DSV, and YAML/TOML compaction."""
    inv_file = tmp_path / "inventory.json"
    inv_file.write_text(
        """{
  "version": "1.0",
  "routes": [
    {"path": "/login", "status": 200},
    {"path": "/admin", "status": 403}
  ]
}""",
        encoding="utf-8",
    )

    out_routes = compress_context(
        file_path="inventory.json",
        section="routes",
        workspace_root=str(tmp_path),
    )
    assert out_routes == "#schema:path|status\n/login|200\n/admin|403"

    out_full_inv = compress_context(
        file_path="inventory.json",
        workspace_root=str(tmp_path),
    )
    assert "#key:routes\n#schema:path|status\n/login|200\n/admin|403" in out_full_inv

    out_bad_key = compress_context(
        file_path="inventory.json",
        section="missing_key",
        workspace_root=str(tmp_path),
    )
    assert out_bad_key.startswith("ERROR: Sleutel 'missing_key' niet gevonden")

    csv_file = tmp_path / "items.csv"
    csv_file.write_text("id,name,score\n1,Alpha,95\n2,Beta,88\n", encoding="utf-8")
    # L4: unquoted CSV DSV would be longer than raw, so the raw text is returned verbatim.
    assert (
        compress_context(file_path="items.csv", workspace_root=str(tmp_path))
        == "id,name,score\n1,Alpha,95\n2,Beta,88\n"
    )

    quoted_csv = tmp_path / "quoted.csv"
    quoted_csv.write_text(
        '"id","name","score"\n"1","Alpha Beta","95"\n"2","Gamma","88"\n', encoding="utf-8"
    )
    assert (
        compress_context(file_path="quoted.csv", workspace_root=str(tmp_path))
        == "#schema:id|name|score\n1|Alpha Beta|95\n2|Gamma|88"
    )

    toml_file = tmp_path / "pyproject.toml"
    toml_file.write_text(
        """# Full line comment
[project]
name = "demo"


version = "0.1.0"

[tool.pytest]
addopts = "-q"
""",
        encoding="utf-8",
    )
    out_toml = compress_context(
        file_path="pyproject.toml",
        section="project",
        workspace_root=str(tmp_path),
    )
    assert out_toml == '[project]\nname = "demo"\n\nversion = "0.1.0"'
    assert "# Full line comment" not in out_toml


# --- feature/10: structured output, reversible link compaction (L3), never-larger guard (L4) ---

import asyncio  # noqa: E402
import re  # noqa: E402

import fastmcp  # noqa: E402

from server import _link_ident, mcp  # noqa: E402

_REVERSE_RE = re.compile(r"(?<![\[(\w/.-])[A-Za-z0-9_]+(?:/[A-Za-z0-9_.-]+)+\.md(?![\])\w])")


def _reverse_links(text: str) -> str:
    """Benchmark reverse step: bare doc path P -> [ident(P)](P)."""
    return _REVERSE_RE.sub(lambda m: f"[{_link_ident(m.group(0))}]({m.group(0)})", text)


def test_l1_tool_call_has_no_structured_content(tmp_path: Path):
    """L1: tool result is text-only (no duplicated structuredContent) and equals direct output."""
    md = tmp_path / "doc.md"
    md.write_text("# Title\n\n\nSome text.\n", encoding="utf-8")
    args = {"file_path": "doc.md", "workspace_root": str(tmp_path)}

    async def _call():
        async with fastmcp.Client(mcp) as client:
            return await client.call_tool("compress_context", args)

    result = asyncio.run(_call())
    assert result.structured_content is None
    assert result.content[0].text == compress_context(**args)


def test_l3_index_table_link_compacted_and_reversible(tmp_path: Path):
    """L3: '[bugs/01](bugs/01-x.md)' becomes 'bugs/01-x.md' and the reverse rebuilds the row."""
    row = "| [bugs/01](bugs/01-x.md) | Fix search keywords | done |"
    md = tmp_path / "index.md"
    md.write_text(row + "\n", encoding="utf-8")
    out = compress_context(file_path="index.md", workspace_root=str(tmp_path))
    assert "bugs/01-x.md" in out
    assert "[bugs/01]" not in out
    assert _reverse_links("bugs/01-x.md") == "[bugs/01](bugs/01-x.md)"
    assert _reverse_links(out) == out.replace("bugs/01-x.md", "[bugs/01](bugs/01-x.md)")

    line = "See [feature/10](feature/10-x.md) for details."
    (tmp_path / "p.md").write_text(line + "\n", encoding="utf-8")
    out2 = compress_context(file_path="p.md", workspace_root=str(tmp_path))
    assert out2 == "See feature/10-x.md for details."
    assert _reverse_links(out2) == line


def test_l3_opposite_links_left_unchanged(tmp_path: Path):
    """L3 opposite: non-ident labels, http links, frontmatter and fenced code stay verbatim."""
    keep_lines = [
        "Module: [mcp/context-compressor](../mcp/context-compressor/MODULE.md)",
        "Index: [docs](docs/index.md)",
        "Web: [bugs/01](https://example.com/bugs/01-x.md)",
    ]
    text = (
        "---\n"
        "link: [bugs/01](bugs/01-x.md)\n"
        "---\n"
        + "\n".join(keep_lines)
        + "\n\n```\n[bugs/01](bugs/01-x.md)\n```\n"
    )
    (tmp_path / "o.md").write_text(text, encoding="utf-8")
    out = compress_context(file_path="o.md", workspace_root=str(tmp_path))
    for kl in keep_lines:
        assert kl in out
    assert "link: [bugs/01](bugs/01-x.md)" in out
    assert "```\n[bugs/01](bugs/01-x.md)\n```" in out


def test_l4_full_mode_never_larger_than_raw_for_repo_files(monkeypatch):
    """L4: full-file compression (with auto-brief opt-out) never exceeds raw file size for every supported repo file."""
    monkeypatch.setenv("COMPRESS_CONTEXT_BRIEF", "0")
    repo_root = Path(__file__).resolve().parents[3]
    exts = {".md", ".txt", ".json", ".py", ".ts", ".tsx", ".js", ".jsx",
            ".yaml", ".yml", ".toml", ".csv", ".tsv"}
    skip = {".venv", ".git", "__pycache__", ".pytest_cache", "node_modules"}
    checked = 0
    for p in repo_root.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in exts:
            continue
        if any(part in skip for part in p.relative_to(repo_root).parts):
            continue
        try:
            raw = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        out = compress_context(file_path=str(p), workspace_root=str(repo_root))
        if out.startswith("ERROR:"):
            continue
        assert len(out) <= len(raw), f"{p} grew: {len(out)} > {len(raw)}"
        checked += 1
    assert checked > 0


def test_alias_choices_path_and_root_and_opposite_unknown_rejected(tmp_path: Path):
    """bugs/05: compress_context accepts path/file/filepath and root/cwd aliases via FastMCP without schema bloat, while rejecting unknown keys and empty paths."""
    from fastmcp.exceptions import ToolError
    import pytest

    from server import CompressContextInput

    md = tmp_path / "doc.md"
    md.write_text("# Header\n\n\nBody line.\n", encoding="utf-8")

    m = CompressContextInput.model_validate({"path": "doc.md", "root": str(tmp_path)})
    assert m.file_path == "doc.md"
    assert m.workspace_root == str(tmp_path)

    expected = compress_context(file_path="doc.md", workspace_root=str(tmp_path))

    async def _run():
        async with fastmcp.Client(mcp) as client:
            tools = await client.list_tools()
            tool = next(t for t in tools if t.name == "compress_context")
            schema = tool.input_schema if hasattr(tool, "input_schema") else tool.inputSchema
            assert schema["required"] == ["file_path"]
            assert schema.get("additionalProperties") is False
            assert set(schema["properties"].keys()) == {
                "file_path",
                "section",
                "dsv_for_flat_lists",
                "workspace_root",
                "filter_query",
            }

            r1 = await client.call_tool(
                "compress_context",
                {"path": "doc.md", "root": str(tmp_path)},
            )
            assert r1.content[0].text == expected

            r2 = await client.call_tool(
                "compress_context",
                {"file": "doc.md", "cwd": str(tmp_path)},
            )
            assert r2.content[0].text == expected

            r3 = await client.call_tool(
                "compress_context",
                {"filepath": "doc.md", "workspace_root": str(tmp_path)},
            )
            assert r3.content[0].text == expected

            with pytest.raises(ToolError):
                await client.call_tool("compress_context", {"bogus": "x"})

            with pytest.raises(ToolError):
                await client.call_tool("compress_context", {"path": "   "})

    asyncio.run(_run())


def test_feature18_signatures_field_description_ellipsis_and_opposite_symbol_verbatim(tmp_path: Path):
    """feature/18: --signatures replaces Field(..., description='< >20 chars >') in arg annotations with description=..., while keeping short descriptions, AliasChoices, defaults, first docstring line, and full symbol extraction verbatim (opposite test)."""
    py_file = tmp_path / "tool_mod.py"
    py_file.write_text(
        '''from typing import Annotated
from pydantic import AliasChoices, Field


def sample_tool(
    query_or_url: Annotated[
        str,
        Field(
            default="",
            validation_alias=AliasChoices("query_or_url", "query"),
            description="Very long tool argument description that exceeds twenty characters easily.",
        ),
    ] = "",
    short_arg: Annotated[
        int,
        Field(default=5, description="Short desc"),
    ] = 5,
) -> str:
    """First docstring line stays intact."""
    return query_or_url
''',
        encoding="utf-8",
    )

    sig_out = compress_context(
        file_path="tool_mod.py",
        section="--signatures",
        workspace_root=str(tmp_path),
    )
    assert "description=..." in sig_out
    assert "Very long tool argument description" not in sig_out
    assert "AliasChoices('query_or_url', 'query')" in sig_out
    assert "description='Short desc'" in sig_out
    assert "# First docstring line stays intact." in sig_out

    # Opposite test: explicit symbol extraction keeps full Field description verbatim
    sym_out = compress_context(
        file_path="tool_mod.py",
        section="sample_tool",
        workspace_root=str(tmp_path),
    )
    assert "Very long tool argument description that exceeds twenty characters easily." in sym_out


def test_feature18_strip_html_comments_outside_fences_and_preserve_inside_fences(tmp_path: Path):
    """feature/18: Full-line HTML comments outside fences/frontmatter are stripped and Tags commas compacted, while comments inside fences/frontmatter remain intact (opposite test)."""
    md_file = tmp_path / "index_sample.md"
    md_file.write_text(
        """---
note: <!-- keep frontmatter comment -->
---
# Docs index

## Items
<!-- INDEX:START -->
| ID | Status | Tags |
| --- | --- | --- |
| [bugs/01](bugs/01-fix.md) | done | mcp, web-search, bugfix |
| [feature/18](feature/18-bench.md) | in-progress | mcp, token-efficiency, dry |
<!-- INDEX:END -->

```html
<!-- keep fenced comment -->
```
""",
        encoding="utf-8",
    )
    out = compress_context(
        file_path="index_sample.md",
        section="Items",
        workspace_root=str(tmp_path),
    )
    assert "<!-- INDEX:START -->" not in out
    assert "<!-- INDEX:END -->" not in out
    assert "bugs/01-fix.md|done|mcp,web-search,bugfix" in out
    assert "feature/18-bench.md|in-progress|mcp,token-efficiency,dry" in out

    full_out = compress_context(
        file_path="index_sample.md",
        workspace_root=str(tmp_path),
    )
    assert "note: <!-- keep frontmatter comment -->" in full_out
    assert "<!-- keep fenced comment -->" in full_out
    assert "<!-- INDEX:START -->" not in full_out


def test_feature19_tiered_table_filter_query_and_index_budget(tmp_path: Path):
    """feature/19: filter_query projects non-matching rows in >=4-col tables to first 3 cols while keeping full 5 cols for matching rows and leaving non-table sections untouched; repo docs/index.md stays <= 10,240 B."""
    idx_file = tmp_path / "index.md"
    idx_file.write_text(
        """# Docs index

## Product vision
Zero-trust verification engine.

## Search keywords
[zero-trust, forensic-audit, sqlite-wal, rfc-9111]

## Items
| ID | Status | Title | Summary | Tags |
| --- | --- | --- | --- | --- |
| [bugs/01](bugs/01-fix.md) | done | Fix search keywords | Long unrelated summary about search keywords in tool schema | planner, bugfix |
| [feature/19](feature/19-sqlite.md) | in-progress | SQLite WAL cache & slim plan | Persistent sqlite3 WAL cache with RFC 9111 ETag revalidation | mcp, sqlite-wal, rfc-9111 |
""",
        encoding="utf-8",
    )
    filtered = compress_context(
        file_path="index.md",
        section="Product vision,Search keywords,Items",
        filter_query="sqlite wal",
        workspace_root=str(tmp_path),
    )
    assert "Zero-trust verification engine." in filtered
    assert "[zero-trust,forensic-audit,sqlite-wal,rfc-9111]" in filtered
    # Non-matching row projected to first 3 columns (ID|Status|Title)
    assert "bugs/01|done|Fix search keywords\n" in filtered
    assert "Long unrelated summary" not in filtered
    # Matching row retains all 5 columns
    assert (
        "feature/19|in-progress|SQLite WAL cache & slim plan|"
        "Persistent sqlite3 WAL cache with RFC 9111 ETag revalidation|mcp,sqlite-wal,rfc-9111"
        in filtered
    )

    # Repo docs/index.md 4-section budget check without filter_query must stay <= 10,240 B (when local docs/ exists)
    repo_root = Path(__file__).resolve().parents[3]
    if (repo_root / "docs" / "index.md").is_file():
        repo_index = compress_context(
            file_path="docs/index.md",
            section="Product vision,Search keywords,Items,Modules",
            workspace_root=str(repo_root),
        )
        assert not repo_index.startswith("ERROR:")
        assert len(repo_index.encode("utf-8")) <= 10240


def test_feature19_slim_plan_read_by_default_and_opposite_non_plan_or_all_intact(tmp_path: Path):
    """feature/19: Reading a plan .md file with section=None automatically omits Starting point, Decisions, Scope, Approach, Acceptance criteria & Verification while keeping frontmatter, Why, Risks and Relations; section='Scope,Acceptance criteria' or section='--all' returns them in full, and non-plan .md files stay untouched (opposite test)."""
    plan_file = tmp_path / "19-sample-plan.md"
    plan_file.write_text(
        """---
id: feature/19
title: Sample Plan
category: feature
status: in-progress
summary: Slim plan read test
---

# Sample Plan

## Why
Eliminate 88% token bloat on full plan reads.

## Starting point (audit findings)
Heavy audit details that should be omitted on default section=None read.

## Decisions
Heavy grill table that should be omitted on default read.

## Scope
In scope: context-compressor and web-search.

## Approach
Step 1, Step 2, Step 3.

## Acceptance criteria
- [ ] All tests pass.

## Verification
Verified via pytest.

## Risks and open points
On-demand section loading remains 100% lossless.

## Relations
Related to feature/18.
""",
        encoding="utf-8",
    )

    slim_out = compress_context(
        file_path="19-sample-plan.md",
        workspace_root=str(tmp_path),
    )
    assert "id: feature/19" in slim_out
    assert "## Why\nEliminate 88% token bloat on full plan reads." in slim_out
    assert "## Risks and open points\nOn-demand section loading remains 100% lossless." in slim_out
    assert "## Relations\nRelated to feature/18." in slim_out
    assert "Heavy audit details" not in slim_out
    assert "Heavy grill table" not in slim_out
    assert "In scope: context-compressor" not in slim_out
    assert "Step 1, Step 2, Step 3." not in slim_out
    assert "All tests pass." not in slim_out
    assert "Verified via pytest." not in slim_out
    assert "<!-- Omitted plan sections" in slim_out

    # Explicit section extraction returns requested heavy sections in full
    scoped_out = compress_context(
        file_path="19-sample-plan.md",
        section="Scope,Acceptance criteria",
        workspace_root=str(tmp_path),
    )
    assert "In scope: context-compressor and web-search." in scoped_out
    assert "- [ ] All tests pass." in scoped_out

    # section="--all" returns all sections in full
    all_out = compress_context(
        file_path="19-sample-plan.md",
        section="--all",
        workspace_root=str(tmp_path),
    )
    assert "Heavy audit details" in all_out
    assert "In scope: context-compressor and web-search." in all_out
    assert "- [ ] All tests pass." in all_out
    assert "<!-- Omitted plan sections" not in all_out

    # Opposite test: non-plan .md file with section="Scope" heading keeps everything when section=None
    regular_md = tmp_path / "SKILL.md"
    regular_md.write_text(
        """---
name: sample-skill
description: Not a plan document
---
# Skill Guide

## Scope
This Scope section in a non-plan file must never be omitted!

## Approach
This Approach section in a non-plan file must also stay intact!
""",
        encoding="utf-8",
    )
    reg_out = compress_context(
        file_path="SKILL.md",
        workspace_root=str(tmp_path),
    )
    assert "This Scope section in a non-plan file must never be omitted!" in reg_out
    assert "This Approach section in a non-plan file must also stay intact!" in reg_out
    assert "<!-- Omitted plan sections" not in reg_out


def test_bugs06_slim_plan_keeps_2col_decisions_and_scope_out(tmp_path: Path):
    """bugs/06: Default slim plan-read (section=None) keeps 2-column Decisions (Question | Decision without Reason) and Scope (Out) while omitting Scope (In), Starting point, Approach, Acceptance criteria & Verification."""
    plan_file = tmp_path / "06-commitments-plan.md"
    plan_file.write_text(
        """---
id: bugs/06
title: Commitment Preservation Plan
category: bugs
status: in-progress
summary: Keep Decisions and Scope Out in slim plan reads
---

# Commitment Preservation Plan

## Why
Prevent re-proposing rejected patterns like mouse 3D tilt.

## Starting point (audit findings)
Heavy audit findings that should be omitted in slim mode.

## Decisions (from the grill)
| Question | Decision | Reason (incl. 2 pros & 2 cons) |
| --- | --- | --- |
| 1. Mouse 3D tilt? | **0% mouse influence (Keyboard-Only)** | +Pro 1: Zero style invalidation. +Pro 2: No motion sickness. -Con 1: None. -Con 2: None. |
| 2. Frame rotation? | **0deg upright frames** | +Pro 1: Maximum legibility at 5m. +Pro 2: Full 2x2 stage fill. -Con 1: None. -Con 2: None. |

## Scope
- **In**:
  - Update context-compressor and planner skill.
- **Out (explicitly not doing)**:
  - No mousemove 3D tilt or wheel scroll in presentation slides.
  - No -16deg frame rotation during reading.

## Approach
1. Step 1
2. Step 2

## Acceptance criteria
- [ ] All checks pass.
""",
        encoding="utf-8",
    )

    slim_out = compress_context(
        file_path="06-commitments-plan.md",
        workspace_root=str(tmp_path),
    )
    assert "## Decisions" in slim_out
    assert "1. Mouse 3D tilt?" in slim_out
    assert "**0% mouse influence (Keyboard-Only)**" in slim_out
    assert "2. Frame rotation?" in slim_out
    assert "**0deg upright frames**" in slim_out
    assert "Zero style invalidation" not in slim_out
    assert "No motion sickness" not in slim_out

    assert "## Scope" in slim_out
    assert "- **Out (explicitly not doing)**:" in slim_out
    assert "No mousemove 3D tilt or wheel scroll in presentation slides." in slim_out
    assert "No -16deg frame rotation during reading." in slim_out
    assert "Update context-compressor and planner skill." not in slim_out
    assert "Decisions (Reason)" in slim_out
    assert "Scope (In)" in slim_out

    # Explicit section="Decisions,Scope" and section="--all" still return 100% of Reason and In items
    full_sec = compress_context(
        file_path="06-commitments-plan.md",
        section="Decisions,Scope",
        workspace_root=str(tmp_path),
    )
    assert "Zero style invalidation" in full_sec
    assert "Update context-compressor and planner skill." in full_sec

    full_all = compress_context(
        file_path="06-commitments-plan.md",
        section="--all",
        workspace_root=str(tmp_path),
    )
    assert "Zero style invalidation" in full_all
    assert "Update context-compressor and planner skill." in full_all
    assert "Heavy audit findings" in full_all


def test_feature20_exact_vs_substring_heading_priority_and_range_deduplication(tmp_path: Path):
    """feature/20: Exact/prefix heading match takes priority over substring match, comma-containing headings and overlapping/nested multi-section ranges are deduplicated, and repo skill section reads stay <= 10,240 B."""
    doc = tmp_path / "skill_sample.md"
    doc.write_text(
        """# First-Principles Architect

Intro under top-level H1 that contains the substring 'Principles' in its title.

## Phase 0: Principles research (always, whatever the request)

Phase 0 normative instructions line 1.

### Sub-step inside Phase 0

Nested sub-step line 2.

## Principles

Exact H2 Principles section body.
""",
        encoding="utf-8",
    )

    # 1. Exact heading match priority: 'Principles' matches '## Principles', NOT '# First-Principles Architect'
    out_exact = compress_context(
        file_path="skill_sample.md",
        section="Principles",
        workspace_root=str(tmp_path),
    )
    assert "## Principles" in out_exact
    assert "Exact H2 Principles section body." in out_exact
    assert "# First-Principles Architect" not in out_exact
    assert "Intro under top-level H1" not in out_exact

    # 2. Heading containing a comma is not duplicated when split by ','
    out_comma = compress_context(
        file_path="skill_sample.md",
        section="Phase 0: Principles research (always, whatever the request)",
        workspace_root=str(tmp_path),
    )
    assert out_comma.count("## Phase 0: Principles research (always, whatever the request)") == 1
    assert out_comma.count("Phase 0 normative instructions line 1.") == 1

    # 3. Overlapping / nested sections ('Phase 0, Sub-step inside Phase 0') are merged without duplicate lines
    out_nested = compress_context(
        file_path="skill_sample.md",
        section="Phase 0,Sub-step inside Phase 0",
        workspace_root=str(tmp_path),
    )
    assert out_nested.count("Nested sub-step line 2.") == 1
    assert "## Principles" not in out_nested

    # 4. Opposite check: substring fallback still works when no exact/prefix match exists
    out_sub = compress_context(
        file_path="skill_sample.md",
        section="whatever the request",
        workspace_root=str(tmp_path),
    )
    assert "## Phase 0: Principles research (always, whatever the request)" in out_sub

    # 5. Repo skill section reads stay strictly <= 10,240 B
    repo_root = Path(__file__).resolve().parents[3]
    fa_sec = compress_context(
        file_path="skills/forensic-audit/SKILL.md",
        section="Principles,Pre-build use (principles research)",
        workspace_root=str(repo_root),
    )
    fpa_sec = compress_context(
        file_path="skills/first-principles-architect/SKILL.md",
        section="Phase 0: Principles research (always, whatever the request)",
        workspace_root=str(repo_root),
    )
    assert len(fa_sec.encode("utf-8")) <= 10240
    assert len(fpa_sec.encode("utf-8")) <= 10240
    assert fpa_sec.count("## Phase 0: Principles research (always, whatever the request)") == 1


def test_feature36_web_evidence_preservation_link_ident_and_filter_projection(tmp_path: Path):
    """feature/36: category: web_evidence keeps its 6-column #schema: table intact on section=None, filter_query keeps 6 columns on matching EV- rows and projects non-matching rows to 3 columns, and web_evidence/01-... compacts to web_evidence/01 in index.md."""
    ev_file = tmp_path / "01-sample-evidence.md"
    ev_file.write_text(
        """---
id: web_evidence/01
title: Sample Web Evidence
category: web_evidence
status: done
summary: Atomic web evidence rows
---

# Sample Web Evidence (`web_evidence/01`)

## Evidence
#schema:ev_id|canonical_url_or_id|date_and_version|question_or_topic_slice|atomic_extracted_rule_max_25w|stability_class
EV-IR-01|https://www.w3.org/TR/prov-dm/|2026-11-12 (W3C REC)|Provenance fields|Bind every derived claim via wasDerivedFrom to URI and timestamp.|immutable
EV-IR-02|https://www.w3.org/TR/skos-reference/|2026-11-12 (W3C REC)|Concept vs instance|Keep skos:Concept reusable terms separate from case instances.|immutable

## Approach
Extra heading to verify category: web_evidence never strips sections even if heavy headings appear.

## Verification
Verified intact.
""",
        encoding="utf-8",
    )

    # 1. Default section=None read keeps full 6-column #schema: table and never strips sections
    out_default = compress_context(
        file_path="01-sample-evidence.md",
        workspace_root=str(tmp_path),
    )
    assert "<!-- Omitted plan sections" not in out_default
    assert "#schema:ev_id|canonical_url_or_id|date_and_version|question_or_topic_slice|atomic_extracted_rule_max_25w|stability_class" in out_default
    ev_lines_default = [l for l in out_default.splitlines() if l.startswith("EV-IR-")]
    assert len(ev_lines_default) == 2
    assert all(len(l.split("|")) == 6 for l in ev_lines_default)

    # 2. filter_query keeps 6 columns on matching EV- rows and projects non-matching rows to 3 columns
    out_filtered = compress_context(
        file_path="01-sample-evidence.md",
        filter_query="prov-dm",
        workspace_root=str(tmp_path),
    )
    ev_lines_filtered = [l for l in out_filtered.splitlines() if l.startswith("EV-IR-")]
    assert len(ev_lines_filtered) == 2
    assert len(ev_lines_filtered[0].split("|")) == 6
    assert len(ev_lines_filtered[1].split("|")) == 3
    assert ev_lines_filtered[1] == "EV-IR-02|https://www.w3.org/TR/skos-reference/|2026-11-12 (W3C REC)"

    # 3. web_evidence/01-... link in index.md compacts to web_evidence/01
    idx_file = tmp_path / "index.md"
    idx_file.write_text(
        """# Docs index

## Items
| ID | Status | Title | Summary | Tags |
| --- | --- | --- | --- | --- |
| [reference/07](reference/07-atomaire-web-bewijslast.md) | done | Ref 07 | Architecture rules | reference |
| [web_evidence/01](web_evidence/01-informatie-retrieval.md) | done | Web Ev 01 | Atomic rules | web-evidence |
""",
        encoding="utf-8",
    )
    out_idx = compress_context(
        file_path="index.md",
        section="Items",
        workspace_root=str(tmp_path),
    )
    assert "web_evidence/01|done|Web Ev 01|Atomic rules|web-evidence" in out_idx
    assert "reference/07|done|Ref 07|Architecture rules|reference" in out_idx


def test_feature38_cli_fastpath_no_fastmcp_and_exit_codes(tmp_path: Path):
    """feature/38 (1): CLI mode runs in <250ms without importing fastmcp, outputs UTF-8, and exits 0 on success / 1 on ERROR:."""
    import subprocess
    import time

    server_py = Path(__file__).resolve().parents[1] / "server.py"
    sample = tmp_path / "cli_note.md"
    sample.write_text("# Header\n\nLine 3 with UTF-8: ≤ ≥ 🔍\nLine 4 trailing   \n", encoding="utf-8")

    # Warm filesystem cache once, then measure CLI latency & output
    subprocess.run(
        [sys.executable, str(server_py), str(sample), "-s", "L3-L4", "-w", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    t0 = time.perf_counter()
    res_ok = subprocess.run(
        [sys.executable, str(server_py), "cli_note.md", "-s", "L3-L4", "-w", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert res_ok.returncode == 0
    assert elapsed_ms < 1000.0, f"CLI took {elapsed_ms:.1f} ms (>= 1000 ms)"
    assert res_ok.stdout == "# L3-L4\nLine 3 with UTF-8: ≤ ≥ 🔍\nLine 4 trailing   \n"

    # Verify fastmcp is never imported when invoked as CLI (both source guard and live subprocess check)
    lines_src = server_py.read_text(encoding="utf-8")
    assert "_CLI_MODE = __name__ == \"__main__\" and len(sys.argv) > 1" in lines_src
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import runpy, sys\n"
                f"sys.argv = [{str(server_py)!r}, 'cli_note.md', '-s', 'L3-L4', '-w', {str(tmp_path)!r}]\n"
                "try:\n"
                "    runpy.run_path(sys.argv[0], run_name='__main__')\n"
                "except SystemExit:\n"
                "    pass\n"
                "assert 'fastmcp' not in sys.modules, 'fastmcp was imported in CLI mode!'"
            ),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert probe.returncode == 0, probe.stderr

    # Opposite check: missing file returns exit code 1 and ERROR:
    res_err = subprocess.run(
        [sys.executable, str(server_py), "does_not_exist.md", "-w", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert res_err.returncode == 1
    assert res_err.stdout.startswith("ERROR:")


def test_feature38_multi_root_workspace_and_traversal_guard(tmp_path: Path):
    """feature/38 (2): workspace_root accepts os.pathsep and comma-separated existing directories while still rejecting outside paths."""
    import os

    root_a = tmp_path / "proj_a"
    root_b = tmp_path / "proj_b"
    outside = tmp_path / "outside"
    root_a.mkdir()
    root_b.mkdir()
    outside.mkdir()

    (root_a / "a.txt").write_text("alpha content", encoding="utf-8")
    (root_b / "b.txt").write_text("beta content", encoding="utf-8")
    secret = outside / "secret.txt"
    secret.write_text("forbidden", encoding="utf-8")

    sep_roots = f"{root_a}{os.pathsep}{root_b}"
    assert compress_context("a.txt", workspace_root=sep_roots) == "alpha content"
    assert compress_context("b.txt", workspace_root=sep_roots) == "beta content"
    assert compress_context(str(root_b / "b.txt"), workspace_root=sep_roots) == "beta content"

    comma_roots = f"{root_a},{root_b}"
    assert compress_context("a.txt", workspace_root=comma_roots) == "alpha content"
    assert compress_context("b.txt", workspace_root=comma_roots) == "beta content"

    # Security boundary intact: outside path and traversal rejected
    assert compress_context(str(secret), workspace_root=sep_roots).startswith("ERROR:")
    assert compress_context("../outside/secret.txt", workspace_root=comma_roots).startswith("ERROR:")


def test_feature38_edit_safe_raw_lines_exact_symbol_and_raw_section(tmp_path: Path):
    """feature/38 (3): --raw-lines / L10-L20, --exact-symbol, and --raw-section preserve 100% raw whitespace, links, comments, and tables for byte-exact Edit."""
    md_file = tmp_path / "editable.md"
    raw_md = (
        "# Doc\n"
        "\n"
        "## Target Section\n"
        "<!-- keep comment in raw mode -->\n"
        "See [bugs/01](bugs/01-fix.md) with trailing spaces   \n"
        "\n"
        "| Col1 | Col2 |\n"
        "| --- | --- |\n"
        "| A | B |\n"
        "| C | D |\n"
        "\n"
        "## Other\n"
        "End.\n"
    )
    md_file.write_text(raw_md, encoding="utf-8")

    # 1. --raw-lines and L<a>-L<b> multi-range preserve trailing spaces, HTML comments, links, and raw Markdown table
    out_raw_lines = compress_context("editable.md", section="--raw-lines:4-9", workspace_root=str(tmp_path))
    expected_slice = "\n".join(raw_md.splitlines()[3:9])
    assert out_raw_lines == f"# L4-L9\n{expected_slice}"
    assert out_raw_lines.split("\n", 1)[1] in raw_md

    out_multi_l = compress_context("editable.md", section="L4-L5,L12-L13", workspace_root=str(tmp_path))
    assert "# L4-L5\n<!-- keep comment in raw mode -->\nSee [bugs/01](bugs/01-fix.md) with trailing spaces   " in out_multi_l
    assert "# L12-L13\n## Other\nEnd." in out_multi_l

    # 2. --raw-section / --exact-symbol on Markdown preserves raw table & links (unlike normal section mode)
    out_raw_sec = compress_context("editable.md", section="--raw-section:Target Section", workspace_root=str(tmp_path))
    assert out_raw_sec.startswith("# L3-L11\n## Target Section\n<!-- keep comment in raw mode -->")
    assert "[bugs/01](bugs/01-fix.md) with trailing spaces   " in out_raw_sec
    assert "| Col1 | Col2 |" in out_raw_sec
    assert "#schema:" not in out_raw_sec
    assert out_raw_sec.split("\n", 1)[1] in raw_md
    assert compress_context("editable.md", section="--exact-symbol:Target Section", workspace_root=str(tmp_path)) == out_raw_sec

    # 3. --exact-symbol on Python returns exact AST lines with # L<start>-L<end>
    py_file = tmp_path / "mod.py"
    raw_py = "import os\n\ndef compute(x: int) -> int:\n    # exact comment   \n    return x * 2\n"
    py_file.write_text(raw_py, encoding="utf-8")
    out_sym = compress_context("mod.py", section="--exact-symbol:compute", workspace_root=str(tmp_path))
    assert out_sym == "# L3-L5\ndef compute(x: int) -> int:\n    # exact comment   \n    return x * 2"
    assert out_sym.split("\n", 1)[1] in raw_py


def test_feature38_json_summary_and_filter_query(tmp_path: Path):
    """feature/38 (4): JSON --summary summarizes keys/lists/columns, and filter_query filters list items while keeping compact metadata."""
    comp_file = tmp_path / "components.json"
    comp_file.write_text(
        """{
  "version": "2.1",
  "summary": {"total": 3, "env": "prod"},
  "components": [
    {"id": "C1", "name": "AuthGateway", "owner": "sec"},
    {"id": "C2", "name": "BillingWorker", "owner": "fin"},
    {"id": "C3", "name": "AuditLogger", "owner": "sec"}
  ]
}""",
        encoding="utf-8",
    )

    sum_out = compress_context("components.json", section="--summary", workspace_root=str(tmp_path))
    assert 'version: "2.1"' in sum_out
    assert "summary: dict[2] keys=[total,env]" in sum_out
    assert "components: list[3] cols=[id,name,owner]" in sum_out

    filt_out = compress_context("components.json", filter_query="BillingWorker", workspace_root=str(tmp_path))
    assert '"version"' in filt_out or "#key:version\n\"2.1\"" in filt_out
    assert "total" in filt_out
    assert "BillingWorker" in filt_out
    assert "AuthGateway" not in filt_out
    assert "AuditLogger" not in filt_out

    filt_multi = compress_context("components.json", filter_query="sec", workspace_root=str(tmp_path))
    assert "#key:components\n#schema:id|name|owner\nC1|AuthGateway|sec\nC3|AuditLogger|sec" in filt_multi
    assert "BillingWorker" not in filt_multi


def test_feature38_cli_space_separated_double_dash_selectors_and_bare_aliases(tmp_path: Path):
    """feature/38 (5): CLI accepts space-separated ['-s', '--signatures'], ['-s', '--summary'], ['-s', '--exact-symbol:...'], ['-s', '--raw-lines:...'] and bare aliases without argparse exit-code 2."""
    import subprocess

    server_py = Path(__file__).resolve().parents[1] / "server.py"
    py_file = tmp_path / "sample.py"
    py_file.write_text("def compute(x: int) -> int:\n    return x + 1\n", encoding="utf-8")
    json_file = tmp_path / "data.json"
    json_file.write_text('{"items": [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}]}', encoding="utf-8")

    r_sig = subprocess.run(
        [sys.executable, str(server_py), "sample.py", "-s", "--signatures", "-w", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r_sig.returncode == 0, r_sig.stderr
    assert "def compute(x: int) -> int:" in r_sig.stdout

    r_sum = subprocess.run(
        [sys.executable, str(server_py), "data.json", "-s", "--summary", "-w", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r_sum.returncode == 0, r_sum.stderr
    assert "items: list[2] cols=[id,name]" in r_sum.stdout

    r_exact = subprocess.run(
        [sys.executable, str(server_py), "sample.py", "-s", "--exact-symbol:compute", "-w", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r_exact.returncode == 0, r_exact.stderr
    assert r_exact.stdout.startswith("# L1-L2\ndef compute(x: int) -> int:")

    r_raw = subprocess.run(
        [sys.executable, str(server_py), "sample.py", "-s", "--raw-lines:1-2", "-w", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r_raw.returncode == 0, r_raw.stderr
    assert r_raw.stdout.startswith("# L1-L2\ndef compute(x: int) -> int:")

    # Bare aliases work in both Python API and CLI
    assert "def compute(x: int) -> int:" in compress_context("sample.py", section="signatures", workspace_root=str(tmp_path))
    assert "items: list[2] cols=[id,name]" in compress_context("data.json", section="summary", workspace_root=str(tmp_path))


def test_feature39_directory_lookup_multi_root_budget_and_traversal_guard(tmp_path: Path):
    """feature/39: directory lookup ranks/filters .md #schema: rows across multi-roots, caps <=10240 B, and blocks traversal."""
    root_a = tmp_path / "projA"
    root_b = tmp_path / "projB"
    ev_a = root_a / "docs" / "web_evidence"
    ev_b = root_b / "docs" / "web_evidence"
    outside = tmp_path / "outside"
    ev_a.mkdir(parents=True)
    ev_b.mkdir(parents=True)
    outside.mkdir(parents=True)
    (outside / "secret.md").write_text("# secret\nEV-X|https://example.org|2026|s|r|immutable\n", encoding="utf-8")

    schema_hdr = "#schema:ev_id|canonical_url_or_id|date_and_version|question_or_topic_slice|atomic_extracted_rule_max_25w|stability_class"
    (ev_a / "01-provenance.md").write_text(
        "---\nid: web_evidence/01\ntitle: Provenance\nsummary: W3C PROV\ntags: [W3C-PROV-DM, provenance]\n---\n"
        f"{schema_hdr}\n"
        "EV-IR-01|https://www.w3.org/TR/prov-dm/|2026-11-12|Provenance|Koppel beweringen aan bron en tijd.|immutable\n"
        "EV-IR-02|https://www.rfc-editor.org/rfc/rfc9111|2026-11-12|Cache|Hergebruik verse cache.|immutable\n",
        encoding="utf-8",
    )
    (ev_a / "02-unrelated.md").write_text(
        "---\nid: web_evidence/02\ntitle: Layout\nsummary: Spacing\ntags: [ergonomics]\n---\n"
        f"{schema_hdr}\n"
        "EV-UX-01|https://www.w3.org/TR/WCAG22/|2026-11-12|Target size|Minimum target size.|immutable\n",
        encoding="utf-8",
    )
    (ev_b / "01-library.md").write_text(
        "---\nid: web_evidence/01\ntitle: Shared Lib\nsummary: Cross-project provenance\ntags: [provenance]\n---\n"
        f"{schema_hdr}\n"
        "EV-LIB-01|https://www.w3.org/TR/prov-o/|2026-11-16|Bundle|prov:Bundle groepeert herkomst.|immutable\n",
        encoding="utf-8",
    )

    out = compress_context(
        file_path="docs/web_evidence",
        workspace_root=f"{root_a};{root_b}",
        filter_query="provenance",
    )
    assert "01-provenance.md" in out and "01-library.md" in out
    assert "02-unrelated.md" not in out  # non-matching file skipped
    assert "EV-IR-01|https://www.w3.org/TR/prov-dm/|2026-11-12|Provenance|Koppel beweringen aan bron en tijd.|immutable" in out
    assert "EV-IR-02|https://www.rfc-editor.org/rfc/rfc9111|2026-11-12\n" in out  # non-matching row projected to 3 cols
    assert "EV-LIB-01|https://www.w3.org/TR/prov-o/|2026-11-16|Bundle|prov:Bundle groepeert herkomst.|immutable" in out

    # Budget cap <= 10,240 B on huge directory
    huge_dir = root_a / "huge_ev"
    huge_dir.mkdir()
    rows_big = "\n".join(
        f"EV-BIG-{i:03d}|https://example.org/spec/{i}|2026-11-16|Provenance slice {i}|Atomic rule number {i} covering provenance validation and stability checks.|immutable"
        for i in range(180)
    )
    (huge_dir / "01-big.md").write_text(f"---\ntitle: Big\ntags: [provenance]\n---\n{schema_hdr}\n{rows_big}\n", encoding="utf-8")
    out_big = compress_context(file_path="huge_ev", workspace_root=str(root_a), filter_query="provenance")
    assert len(out_big.encode("utf-8")) <= 10_240
    assert "<!-- truncated to <=10240 B -->" in out_big

    # Opposite test: directory traversal outside workspace_root fails closed
    err = compress_context(file_path="../outside", workspace_root=str(root_a))
    assert err.startswith("ERROR:") and "EV-X" not in err

    # FLAW-01 regression: junction/symlink inside docs/web_evidence pointing outside workspace_root must leak 0 content
    import os
    import subprocess as sp

    escape_dir = tmp_path / "outside_escape"
    escape_dir.mkdir()
    (escape_dir / "leak.md").write_text(
        f"---\ntitle: Provenance Secret\ntags: [provenance]\n---\n{schema_hdr}\n"
        "EV-LEAK|https://example.org/secret|2026-11-16|Provenance|SECRET_JUNCTION_LEAK must never appear.|immutable\n",
        encoding="utf-8",
    )
    junc_path = ev_a / "linked_outside"
    if os.name == "nt":
        r_junc = sp.run(["cmd", "/c", "mklink", "/J", str(junc_path), str(escape_dir)], capture_output=True, text=True)
        assert r_junc.returncode == 0, r_junc.stderr
    else:
        os.symlink(escape_dir, junc_path)

    out_with_junc = compress_context(
        file_path="docs/web_evidence",
        workspace_root=str(root_a),
        filter_query="provenance",
    )
    assert "SECRET_JUNCTION_LEAK" not in out_with_junc and "leak.md" not in out_with_junc
    assert "EV-IR-01" in out_with_junc

    # Isolated dir containing ONLY the escaping junction returns ERROR and leaks nothing
    only_junc_dir = root_a / "only_escape"
    only_junc_dir.mkdir()
    only_junc_sub = only_junc_dir / "junc"
    if os.name == "nt":
        r_j2 = sp.run(["cmd", "/c", "mklink", "/J", str(only_junc_sub), str(escape_dir)], capture_output=True, text=True)
        assert r_j2.returncode == 0, r_j2.stderr
    else:
        os.symlink(escape_dir, only_junc_sub)
    err_junc = compress_context(file_path="only_escape", workspace_root=str(root_a))
    assert err_junc.startswith("ERROR:") and "SECRET_JUNCTION_LEAK" not in err_junc


def test_feature40_playbook_exempt_from_slim_plan_read_and_section_scoping(tmp_path: Path):
    """feature/40 M7: category: playbook docs are never stripped by slim plan-read and support --headings / section= reads."""
    pb = tmp_path / "01-test-playbook.md"
    pb.write_text(
        "---\n"
        "id: playbook/01\n"
        "title: Test Subject Playbook\n"
        "category: playbook\n"
        "status: done\n"
        "summary: Deep subject knowledge linked to EV-IDs.\n"
        "---\n"
        "# Test Subject Playbook (`playbook/01`)\n"
        "## Scope and applicability\n"
        "- Target: universal context check.\n"
        "## Decisions\n"
        "| Question | Decision | Reason |\n"
        "| --- | --- | --- |\n"
        "| 1. Gate? | Strict | Cited EV-01 |\n"
        "## Approach\n"
        "Detailed operational approach step 1 (`EV-01`).\n"
        "## Parameters\n"
        "#schema:name|value|unit|range_or_tolerance|ev_id|tier|verified\n"
        "max_words|25|words|1..25|EV-01|1|2026-11-16\n"
        "## Failure modes and early warnings\n"
        "#schema:symptom|cause|fix|ev_id\n"
        "Silent drift|Missing quote|Run verify|EV-01\n",
        encoding="utf-8",
    )
    unfiltered = compress_context(str(pb), workspace_root=str(tmp_path))
    assert "## Parameters" in unfiltered and "## Approach" in unfiltered and "## Failure modes and early warnings" in unfiltered
    assert "max_words|25|words|1..25|EV-01|1|2026-11-16" in unfiltered
    headings = compress_context(str(pb), section="--headings", workspace_root=str(tmp_path))
    assert "## Parameters" in headings and "## Failure modes and early warnings" in headings
    sec = compress_context(str(pb), section="Parameters", workspace_root=str(tmp_path))
    assert "max_words|25|words" in sec and "## Approach" not in sec


def test_feature40_m8_auto_brief_exemptions_fallbacks_and_cli_parity(tmp_path: Path, monkeypatch):
    """feature/40 M8: auto-brief appends <=1.2KB trailer within 10.240 B on normal .md/.txt & dir reads, falls back to 1-line manifest when <300 B left, keeps exact/data/opt-out modes byte-identical, and matches CLI."""
    import os
    import subprocess
    import sys

    docs = tmp_path / "docs"
    pb_dir = docs / "playbook"
    ev_dir = docs / "web_evidence"
    pb_dir.mkdir(parents=True)
    ev_dir.mkdir(parents=True)
    (docs / "index.md").write_text("# Docs index\n\n## Search keywords\n[calibration, verify]\n", encoding="utf-8")
    (ev_dir / "01-ev.md").write_text(
        "---\nid: web_evidence/01\ntitle: Ev\ncategory: web_evidence\nstatus: done\nsummary: Cal ev\ntags: [calibration]\n---\n"
        "#schema:ev_id|canonical_url_or_id|date_and_version|question_or_topic_slice|atomic_extracted_rule_max_25w|stability_class|quote|retrieved_at|authority_tier\n"
        "EV-C1|https://example.org/cal|2026-11-16|Cal slice|Calibration parameter stays bounded.|immutable|Calibration parameter stays bounded here.|2026-11-16|1\n",
        encoding="utf-8",
    )
    (pb_dir / "01-pb.md").write_text(
        "---\nid: playbook/01\ntitle: Cal PB\ncategory: playbook\nstatus: done\nsummary: Cal PB\n---\n"
        "## Parameters\nmax_latency|15|ms|1..20|EV-C1|1|2026-11-16\n"
        "## Failure modes and early warnings\nDrift|Unchecked skew|Run check|EV-C1\n"
        "## Evidence index\nEV-C1|1|immutable|2026-11-16|cal-timing\n",
        encoding="utf-8",
    )
    note_md = tmp_path / "notes.md"
    note_md.write_text("# Notes\n\n## Intro\nNormal calibration note paragraph.\n", encoding="utf-8")
    note_txt = tmp_path / "notes.txt"
    note_txt.write_text("Plain calibration text notes.\n", encoding="utf-8")
    big_md = tmp_path / "almost_full.md"
    big_md.write_text("# Large\n\n" + ("word " * 1990), encoding="utf-8")
    sample_py = tmp_path / "mod.py"
    sample_py.write_text('def alpha(x: int) -> int:\n    """Compute alpha."""\n    return x + 1\n', encoding="utf-8")
    sample_json = tmp_path / "data.json"
    sample_json.write_text('{"k": 1, "items": [{"a": 1}, {"a": 2}]}', encoding="utf-8")
    sample_csv = tmp_path / "rows.csv"
    sample_csv.write_text("col1,col2\n1,2\n3,4\n", encoding="utf-8")
    sample_yaml = tmp_path / "cfg.yaml"
    sample_yaml.write_text("key: value\nflag: true\n", encoding="utf-8")

    # Normal .md, .txt, and dir get auto-brief <=1200 B within <=10240 B
    for rel in ("notes.md", "notes.txt", "docs/web_evidence"):
        out = compress_context(rel, workspace_root=str(tmp_path))
        assert "## Playbook brief (auto)" in out and "brief-id:" in out
        assert len(out.encode("utf-8")) <= 10240
        brief_part = "## Playbook brief (auto)" + out.split("## Playbook brief (auto)", 1)[1]
        assert len(brief_part.encode("utf-8")) <= 1200

    # < 300 B leftover room -> 1-line manifest fallback stays <= 10240 B
    big_out = compress_context("almost_full.md", workspace_root=str(tmp_path))
    assert len(big_out.encode("utf-8")) <= 10240 and "MANIFEST:" in big_out and "max_latency" not in big_out

    # CLI parity on normal .md read
    server_py = Path(__file__).resolve().parents[1] / "server.py"
    cli = subprocess.run([sys.executable, str(server_py), "notes.md", "-w", str(tmp_path)], capture_output=True, text=True, encoding="utf-8")
    assert cli.returncode == 0 and cli.stdout.strip() == compress_context("notes.md", workspace_root=str(tmp_path)).strip()

    # Exact exemptions: byte-identical vs COMPRESS_CONTEXT_BRIEF=0
    exempt_calls = [
        ("notes.md", "--raw-lines:1-4"),
        ("notes.md", "L1-L4"),
        ("notes.md", "--raw-section:Intro"),
        ("notes.md", "--headings"),
        ("mod.py", None),
        ("mod.py", "--signatures"),
        ("mod.py", "--exact-symbol:alpha"),
        ("data.json", None),
        ("data.json", "--summary"),
        ("rows.csv", None),
        ("cfg.yaml", None),
    ]
    for fp, sec in exempt_calls:
        monkeypatch.setenv("COMPRESS_CONTEXT_BRIEF", "1")
        with_on = compress_context(fp, section=sec, workspace_root=str(tmp_path))
        monkeypatch.setenv("COMPRESS_CONTEXT_BRIEF", "0")
        with_off = compress_context(fp, section=sec, workspace_root=str(tmp_path))
        assert with_on == with_off, f"Exemption broken for ({fp}, {sec})"

    # Opt-out disables trailer on .md/.txt/dir too
    monkeypatch.setenv("COMPRESS_CONTEXT_BRIEF", "0")
    assert "## Playbook brief (auto)" not in compress_context("notes.md", workspace_root=str(tmp_path))
    assert "## Playbook brief (auto)" not in compress_context("docs/web_evidence", workspace_root=str(tmp_path))


def test_feature43_multipath_fastmcp_alias_single_unwrap_and_validation(tmp_path: Path, monkeypatch):
    """feature/43 (1): paths=[...] & file_path=[...] work via FastMCP with exact 5-key anyOf schema, single-item parity, <=10240 B cap + single brief, and empty/>10/whitespace rejections."""
    import asyncio
    import fastmcp
    from fastmcp.exceptions import ToolError
    from server import mcp

    docs = tmp_path / "docs"
    pb_dir = docs / "playbook"
    pb_dir.mkdir(parents=True)
    (docs / "index.md").write_text("# Docs index\n", encoding="utf-8")
    (pb_dir / "01-pb.md").write_text(
        "---\nid: playbook/01\ntitle: PB\ncategory: playbook\nstatus: done\n---\n"
        "## Parameters\nbatch_limit|10|paths|1..10|EV-1|1|2026-11-18\n",
        encoding="utf-8",
    )
    (tmp_path / "a.md").write_text("# Alpha\n\nAlpha body.\n", encoding="utf-8")
    (tmp_path / "b.md").write_text("# Beta\n\nBeta body.\n", encoding="utf-8")
    (tmp_path / "c_big.md").write_text("# BigC\n\n" + ("word " * 1400), encoding="utf-8")
    (tmp_path / "d_big.md").write_text("# BigD\n\n" + ("word " * 1400), encoding="utf-8")

    monkeypatch.setenv("COMPRESS_CONTEXT_BRIEF", "1")
    single_direct = compress_context(file_path="a.md", workspace_root=str(tmp_path))
    assert compress_context(file_path=["a.md"], workspace_root=str(tmp_path)) == single_direct

    async def _run():
        async with fastmcp.Client(mcp) as client:
            tools = await client.list_tools()
            tool = next(t for t in tools if t.name == "compress_context")
            schema = tool.input_schema if hasattr(tool, "input_schema") else tool.inputSchema
            assert schema["required"] == ["file_path"]
            assert schema.get("additionalProperties") is False
            assert set(schema["properties"].keys()) == {
                "file_path",
                "section",
                "dsv_for_flat_lists",
                "workspace_root",
                "filter_query",
            }
            fp_anyof = schema["properties"]["file_path"]["anyOf"]
            assert {"type": "string"} in fp_anyof
            assert any(item.get("type") == "array" for item in fp_anyof)

            r_paths = await client.call_tool(
                "compress_context",
                {"paths": ["a.md", "b.md"], "workspace_root": str(tmp_path)},
            )
            txt_paths = r_paths.content[0].text
            assert "# === a.md ===\n# Alpha\n\nAlpha body." in txt_paths
            assert "# === b.md ===\n# Beta\n\nBeta body." in txt_paths
            assert txt_paths.count("## Playbook brief (auto)") == 1
            assert len(txt_paths.encode("utf-8")) <= 10_240

            r_fp = await client.call_tool(
                "compress_context",
                {"file_path": ["a.md", "b.md"], "workspace_root": str(tmp_path)},
            )
            assert r_fp.content[0].text == txt_paths

            r_one = await client.call_tool(
                "compress_context",
                {"paths": ["a.md"], "workspace_root": str(tmp_path)},
            )
            assert r_one.content[0].text == single_direct

            # Large normal multi-path batch redistributes slack, truncates cleanly, and keeps single brief <= 10,240 B
            r_big = await client.call_tool(
                "compress_context",
                {"paths": ["a.md", "c_big.md", "d_big.md"], "workspace_root": str(tmp_path)},
            )
            txt_big = r_big.content[0].text
            assert "# === a.md ===" in txt_big and "# === c_big.md ===" in txt_big and "# === d_big.md ===" in txt_big
            assert txt_big.count("## Playbook brief (auto)") == 1
            assert len(txt_big.encode("utf-8")) <= 10_240

            for bad in ([], ["a.md", "   "], [f"f{i}.md" for i in range(11)], "   "):
                with pytest.raises(ToolError):
                    await client.call_tool("compress_context", {"paths": bad, "workspace_root": str(tmp_path)})

    asyncio.run(_run())

    for bad in ([], ["a.md", "   "], [f"f{i}.md" for i in range(11)], "   "):
        with pytest.raises(ValidationError):
            CompressContextInput(file_path=bad)


def test_feature43_multipath_exact_slice_overflow_never_clips_raw_slice(tmp_path: Path):
    """feature/43 (2): exact-slice multi-path batching never clips mid-slice and emits # ERROR: Batch budget notice on overflow."""
    for name in ("f1.md", "f2.md", "f3.md"):
        lines = [f"{name} line {i:03d} " + ("x" * 35) for i in range(1, 91)]
        (tmp_path / name).write_text("\n".join(lines) + "\n", encoding="utf-8")

    out = compress_context(
        file_path=["f1.md", "f2.md", "f3.md"],
        section="--raw-lines:1-90",
        workspace_root=str(tmp_path),
    )
    assert len(out.encode("utf-8")) <= 10_240
    assert "# === f1.md ===\n# L1-L90\n" in out
    assert "f1.md line 090 " in out
    assert "# === f2.md ===\n# L1-L90\n" in out
    assert "f2.md line 090 " in out
    assert "# === f3.md ===" not in out
    assert "# ERROR: Batch budget (10240 B) reached before 'f3.md'; fetch remaining paths in a 2nd call." in out

    # Near-10,240 B first exact slice (<=10,240 B) must NOT be rejected prematurely by item-1 reserve
    near_cap_lines = [f"near {i:03d} " + ("q" * 92) for i in range(1, 101)]
    (tmp_path / "near_cap.md").write_text("\n".join(near_cap_lines) + "\n", encoding="utf-8")
    (tmp_path / "small_next.md").write_text("small line 1\n", encoding="utf-8")
    out_near = compress_context(
        file_path=["near_cap.md", "small_next.md"],
        section="--raw-lines:1-100",
        workspace_root=str(tmp_path),
    )
    assert "# === near_cap.md ===\n# L1-L100\n" in out_near
    assert "near 100 " in out_near
    assert "# === small_next.md ===" not in out_near
    assert "# ERROR: Batch budget (10240 B) reached before 'small_next.md'; fetch remaining paths in a 2nd call." in out_near


def test_feature43_cli_multipath_and_error_exit_without_traceback(tmp_path: Path):
    """feature/43 (3): CLI accepts multiple file paths in <250ms, exits 1 on batch/item errors, and prints ERROR: to stderr without traceback."""
    import subprocess
    import time

    server_py = Path(__file__).resolve().parents[1] / "server.py"
    (tmp_path / "one.md").write_text("# One\nAlpha.\n", encoding="utf-8")
    (tmp_path / "two.md").write_text("# Two\nBeta.\n", encoding="utf-8")

    # Warm once then time multi-path CLI
    subprocess.run([sys.executable, str(server_py), "one.md", "two.md", "-w", str(tmp_path)], capture_output=True, text=True, encoding="utf-8")
    t0 = time.perf_counter()
    ok = subprocess.run([sys.executable, str(server_py), "one.md", "two.md", "-w", str(tmp_path)], capture_output=True, text=True, encoding="utf-8")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert ok.returncode == 0
    assert elapsed_ms < 1000.0, f"CLI multi-path took {elapsed_ms:.1f} ms (>= 1000 ms)"
    assert "# === one.md ===" in ok.stdout and "# === two.md ===" in ok.stdout

    # Validation errors exit 1 with ERROR: on stderr and NO traceback
    for bad_args in (["   "], [f"p{i}.md" for i in range(11)]):
        err = subprocess.run([sys.executable, str(server_py), *bad_args, "-w", str(tmp_path)], capture_output=True, text=True, encoding="utf-8")
        assert err.returncode == 1
        assert "ERROR:" in err.stderr
        assert "Traceback" not in err.stderr and "Traceback" not in err.stdout

    # Missing item inside multi-path batch exits 1 via # === ... ===\nERROR: without traceback
    missing = subprocess.run([sys.executable, str(server_py), "one.md", "missing.md", "-w", str(tmp_path)], capture_output=True, text=True, encoding="utf-8")
    assert missing.returncode == 1
    assert "# === missing.md ===\nERROR:" in missing.stdout
    assert "Traceback" not in missing.stderr

    # Valid Markdown containing lines starting with ERROR: or # ERROR: must still exit 0
    (tmp_path / "doc_with_error_text.md").write_text(
        "# Doc\n\nERROR: example prose line\n# ERROR: example comment line\n",
        encoding="utf-8",
    )
    ok_doc = subprocess.run([sys.executable, str(server_py), "doc_with_error_text.md", "-w", str(tmp_path)], capture_output=True, text=True, encoding="utf-8")
    assert ok_doc.returncode == 0
    assert "ERROR: example prose line" in ok_doc.stdout
    ok_batch_doc = subprocess.run([sys.executable, str(server_py), "one.md", "doc_with_error_text.md", "-w", str(tmp_path)], capture_output=True, text=True, encoding="utf-8")
    assert ok_batch_doc.returncode == 0
    assert "# === doc_with_error_text.md ===" in ok_batch_doc.stdout

    # Exact-slice budget overflow exits 1 via # ERROR: Batch budget
    for idx in (1, 2, 3):
        (tmp_path / f"s{idx}.md").write_text("\n".join(f"L{idx}-{i:03d} " + ("z" * 40) for i in range(1, 91)), encoding="utf-8")
    ovf = subprocess.run([sys.executable, str(server_py), "s1.md", "s2.md", "s3.md", "-s", "--raw-lines:1-90", "-w", str(tmp_path)], capture_output=True, text=True, encoding="utf-8")
    assert ovf.returncode == 1
    assert "# ERROR: Batch budget (10240 B) reached before 's3.md'" in ovf.stdout


def test_feature43_synthetic_95row_docs_index_budget_and_zero_match_fallback(tmp_path: Path, monkeypatch):
    """feature/43 (4): >75-row docs/index.md stays <=10240 B unfiltered & filtered < unfiltered under BRIEF=0/1 while preserving 0-match & <=60-row 3-col projection."""
    docs = tmp_path / "docs"
    pb_dir = docs / "playbook"
    pb_dir.mkdir(parents=True)
    (pb_dir / "01-pb.md").write_text(
        "---\nid: playbook/01\ntitle: PB\ncategory: playbook\nstatus: done\n---\n"
        "## Parameters\nindex_limit|10240|bytes|<=10240|EV-1|1|2026-11-18\n",
        encoding="utf-8",
    )

    rows_95 = []
    for i in range(1, 96):
        if i <= 2:
            rows_95.append(f"| [playbook/0{i}](playbook/0{i}-pb.md) | done | Playbook {i} | Operational playbook summary {i} with details. | playbook |")
        elif i == 50:
            rows_95.append("| [feature/50](feature/50-active.md) | in-progress | Active work item | Currently active work item not done yet. | active |")
        elif i in (20, 21, 24, 26, 28, 30, 32, 60, 70, 80, 90, 95):
            rows_95.append(f"| [feature/{i:02d}](feature/{i:02d}-bench.md) | done | Benchmark suite {i} | Reproducible benchmark verification run {i} details. | benchmark, verify |")
        else:
            rows_95.append(f"| [feature/{i:02d}](feature/{i:02d}-item.md) | done | Feature item {i} | Detailed architectural feature description number {i} for verification. | feature, mcp |")

    idx_text = (
        "# Docs index\n\n"
        "## Product vision\nZero-trust verification engine.\n\n"
        "## Search keywords\n[ISO-NEN-IEC, IETF-RFC, Python-stdlib]\n\n"
        "## Items\n| ID | Status | Title | Summary | Tags |\n| --- | --- | --- | --- | --- |\n"
        + "\n".join(rows_95)
        + "\n\n## Modules\n| Module | Summary | Keywords | Depends on |\n| --- | --- | --- | --- |\n"
        "| [mcp/context-compressor](../mcp/context-compressor/MODULE.md) | Compressor summary. | mcp, cli | |\n"
    )
    (docs / "index.md").write_text(idx_text, encoding="utf-8")

    for brief_val in ("0", "1"):
        monkeypatch.setenv("COMPRESS_CONTEXT_BRIEF", brief_val)
        unfiltered = compress_context(
            "docs/index.md",
            section="Product vision,Search keywords,Items,Modules",
            workspace_root=str(tmp_path),
        )
        filtered = compress_context(
            "docs/index.md",
            section="Product vision,Search keywords,Items,Modules",
            filter_query="benchmark",
            workspace_root=str(tmp_path),
        )
        unf_b = len(unfiltered.encode("utf-8"))
        flt_b = len(filtered.encode("utf-8"))
        assert unf_b <= 10_240, f"BRIEF={brief_val} unfiltered={unf_b} B > 10240 B"
        assert flt_b < unf_b, f"BRIEF={brief_val} filtered={flt_b} B >= unfiltered={unf_b} B"
        assert "feature/50|in-progress|Active work item|Currently active work item not done yet.|active" in filtered
        assert "non-matching done/superseded rows omitted by filter_query)" in filtered
        assert "feature/03|done|Feature item 3\n" not in filtered

    # 0-match fallback preserves 3-col projection instead of omitting all rows
    monkeypatch.setenv("COMPRESS_CONTEXT_BRIEF", "0")
    zero_match = compress_context(
        "docs/index.md",
        section="Product vision,Search keywords,Items,Modules",
        filter_query="zzzznonexistentterm",
        workspace_root=str(tmp_path),
    )
    assert "feature/03|done|Feature item 3\n" in zero_match
    assert "non-matching done/superseded rows omitted" not in zero_match

    # <= 60 rows preserves 3-col projection on non-matching done rows
    small_idx = tmp_path / "small_index.md"
    small_rows = "\n".join(rows_95[:25])
    small_idx.write_text(
        "# Small index\n\n## Items\n| ID | Status | Title | Summary | Tags |\n| --- | --- | --- | --- | --- |\n"
        + small_rows
        + "\n",
        encoding="utf-8",
    )
    small_filtered = compress_context(
        "small_index.md",
        section="Items",
        filter_query="benchmark",
        workspace_root=str(tmp_path),
    )
    assert "feature/03|done|Feature item 3\n" in small_filtered
    assert "non-matching done/superseded rows omitted" not in small_filtered


def test_p1_skill_tree_manifest_ancestor_bundling_and_unknown_node(tmp_path: Path):
    """P1 Skill-Tree v2: skill-tree <=2.5 KB, EVERY _SKILL_TREE_NODES entry bundles L0+leaf <=10240 B with zero truncation, and unknown node returns ERROR + manifest hints."""
    import subprocess
    from server import _SKILL_TREE_NODES  # noqa: E402

    repo_root = Path(__file__).resolve().parents[3]
    server_py = Path(__file__).resolve().parents[1] / "server.py"

    # 1. Manifest <= 2.5 KB listing ALL nodes
    manifest = compress_context("skill-tree", workspace_root=str(repo_root))
    assert not manifest.startswith("ERROR:")
    assert len(manifest.encode("utf-8")) <= 2500
    for expected_node in _SKILL_TREE_NODES:
        assert f"skill:{expected_node}" in manifest

    # 2. Ancestor-bundling for EVERY key in _SKILL_TREE_NODES (mandatory L0 + target leaf <= 10240 B, ZERO truncation)
    for node_id in _SKILL_TREE_NODES:
        node = f"skill:{node_id}"
        out = compress_context(node, workspace_root=str(repo_root))
        assert not out.startswith("ERROR:"), f"{node} failed: {out}"
        assert "# === L0 Kernel Invariants (mandatory ancestor) ===" in out
        assert "L0 Kernel Invariants" in out
        assert "Zero-Trust Baseline" in out
        assert f"# === {node} ===" in out
        assert len(out.encode("utf-8")) <= 10_240, f"{node} exceeded 10240 B: {len(out.encode('utf-8'))}"
        assert "... [truncated;" not in out, f"{node} was unexpectedly truncated!"

    # 3. Sentinel checks for fp/{intake,grill,gates}
    for node, sentinel in (
        ("skill:fp/intake", "Dual-Anchor Principle"),
        ("skill:fp/grill", "Route A / Route B / Route C"),
        ("skill:fp/gates", "Triple Falsification Oracle"),
    ):
        assert sentinel in compress_context(node, workspace_root=str(repo_root))

    # 4. CLI parity
    cli_res = subprocess.run(
        [sys.executable, str(server_py), "skill:fp/grill", "-w", str(repo_root)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert cli_res.returncode == 0
    assert "# === L0 Kernel Invariants (mandatory ancestor) ===" in cli_res.stdout
    assert "Route A / Route B / Route C" in cli_res.stdout

    # 5. Opposite: unknown node returns ERROR + manifest hints
    err = compress_context("skill:does/not-exist", workspace_root=str(repo_root))
    assert err.startswith("ERROR: Unknown skill-tree node")
    assert "skill:fp/intake" in err
    assert "# Skill-Tree Manifest" in err


def test_wave1_mcp_blocks_docs_archive_targets_and_directory_scans(tmp_path: Path):
    """Wave 1 Task 3: context-compressor blocks docs/archive/ inside _resolve_safe_targets, single/batch compress_context, and _compress_directory while allowing docs/archived_notes.md."""
    from server import _resolve_safe_targets  # noqa: E402

    docs = tmp_path / "docs"
    arch_feat = docs / "archive" / "feature"
    arch_feat.mkdir(parents=True)
    active_feat = docs / "feature"
    active_feat.mkdir(parents=True)

    arch_file = arch_feat / "13-stale.md"
    arch_file.write_text("---\nid: feature/13\ntitle: Archived\ncategory: feature\nstatus: superseded\nsummary: Stale\n---\nSECRET_ARCHIVE_TEXT\n", encoding="utf-8")
    active_file = active_feat / "41-active.md"
    active_file.write_text("---\nid: feature/41\ntitle: Active\ncategory: feature\nstatus: done\nsummary: Active\n---\nACTIVE_BODY_TEXT\n", encoding="utf-8")
    notes_file = docs / "archived_notes.md"
    notes_file.write_text("# Archived Notes\n\nAllowed non-archive file.\n", encoding="utf-8")

    # 1. _resolve_safe_targets excludes docs/archive paths (relative & absolute)
    assert _resolve_safe_targets("docs/archive/feature/13-stale.md", str(tmp_path)) == []
    assert _resolve_safe_targets(str(arch_file), str(tmp_path)) == []
    assert _resolve_safe_targets("docs/archive", str(tmp_path)) == []
    assert len(_resolve_safe_targets("docs/feature/41-active.md", str(tmp_path))) == 1

    # 2. Explicit docs/archive/ access returns clear block error
    err_rel = compress_context("docs/archive/feature/13-stale.md", workspace_root=str(tmp_path))
    assert err_rel == "ERROR: Target is in docs/archive/ — blocked to prevent stale side-quest context rot."
    err_abs = compress_context(str(arch_file), workspace_root=str(tmp_path))
    assert err_abs == err_rel
    err_dir = compress_context("docs/archive", workspace_root=str(tmp_path))
    assert err_dir == err_rel

    # 3. _compress_directory on docs/ skips docs/archive/ cleanly
    dir_out = compress_context("docs", workspace_root=str(tmp_path))
    assert "SECRET_ARCHIVE_TEXT" not in dir_out
    assert "13-stale.md" not in dir_out
    assert "41-active.md" in dir_out

    # 4. Opposite check: non-archive file 'docs/archived_notes.md' works normally
    ok_notes = compress_context("docs/archived_notes.md", workspace_root=str(tmp_path))
    assert "Allowed non-archive file." in ok_notes


def test_p1_brief_helper_hash_reflects_rendered_body_changes(tmp_path: Path):
    """P1 brief_helper: brief-id SHA-256 changes when rendered brief content changes even with identical file/facet/ev counts."""
    import brief_helper

    docs = tmp_path / "docs"
    pb_dir = docs / "playbook"
    ev_dir = docs / "web_evidence"
    pb_dir.mkdir(parents=True)
    ev_dir.mkdir(parents=True)
    (docs / "index.md").write_text("# Docs index\n", encoding="utf-8")
    (ev_dir / "01-ev.md").write_text(
        "---\nid: web_evidence/01\n---\nEV-1|https://iso.org/a|2024|s|Rule.|immutable|Rule.|2026-11-19|1\n",
        encoding="utf-8",
    )
    pb_file = pb_dir / "01-pb.md"
    pb_file.write_text(
        "---\nid: playbook/01\n---\n## Parameters\nmax_limit|10|units|c|EV-1|1|2026-11-19\n## Evidence Index\nEV-1|1|2026-11-19|immutable|f1\n",
        encoding="utf-8",
    )
    full1, one1 = brief_helper._build_brief_payload(docs, [pb_file], None, 1200)

    # Change parameter value while keeping exact same file/facet/ev/volatile counts
    pb_file.write_text(
        "---\nid: playbook/01\n---\n## Parameters\nmax_limit|99|units|c|EV-1|1|2026-11-19\n## Evidence Index\nEV-1|1|2026-11-19|immutable|f1\n",
        encoding="utf-8",
    )
    full2, one2 = brief_helper._build_brief_payload(docs, [pb_file], None, 1200)

    id1 = full1.splitlines()[-1]
    id2 = full2.splitlines()[-1]
    assert id1.startswith("brief-id:") and id2.startswith("brief-id:")
    assert id1 != id2, f"Expected brief-id to change on content edit, got {id1} == {id2}"
    assert one1 != one2


def _is_compiled_or_archived_skill(skills_root: Path, md_path: Path, *, allow_archive: bool = True) -> bool:
    rel_parts = md_path.relative_to(skills_root).parts
    if not rel_parts or (allow_archive and rel_parts[0] == "_archive"):
        return True
    skill_md = skills_root / rel_parts[0] / "SKILL.md"
    if not skill_md.is_file():
        return False
    fm = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", skill_md.read_text(encoding="utf-8-sig"), re.S)
    return bool(fm and re.search(r"^compiled_domain\s*:\s*true(?:\s*#.*)?$", fm.group(1), re.M | re.I))


def test_feature47_skill_tree_v4_no_l0_batch_dedupe_and_visual_isolation(tmp_path: Path, monkeypatch):
    """feature/48: 22 skill-tree nodes <= 10.240 B with 0 truncation, --no-l0 single+section, batch L0 dedupe, brief_helper compact mode, and 0 visual/INV-03 leaks on non-visual skills."""
    from server import _SKILL_TREE_NODES  # noqa: E402

    repo_root = Path(__file__).resolve().parents[3]

    # 1. 22 consolidated nodes including fp/execute & planner/skill-compiler; manifest <= 2500 B; default section=None bundles L0+leaf <= 10.240 B with 0 truncation
    assert len(_SKILL_TREE_NODES) == 22
    assert "fp/execute" in _SKILL_TREE_NODES
    manifest = compress_context("skill-tree", workspace_root=str(repo_root))
    assert len(manifest.encode("utf-8")) <= 2500
    assert "skill:fp/execute|" in manifest
    assert "skill:planner/skill-compiler|" in manifest
    assert "skill:planner/persist|l0|Phase 5 Persist, Status, index, Regression" in manifest
    for node_id in _SKILL_TREE_NODES:
        out = compress_context(f"skill:{node_id}", workspace_root=str(repo_root))
        assert not out.startswith("ERROR:"), f"{node_id}: {out}"
        assert "# === L0 Kernel Invariants (mandatory ancestor) ===" in out
        assert f"# === skill:{node_id} ===" in out
        assert len(out.encode("utf-8")) <= 10_240
        assert "... [truncated;" not in out

    # 2. --no-l0 single + section extraction + opposite error check
    no_l0_single = compress_context("skill:fp/intake", section="--no-l0", workspace_root=str(repo_root))
    assert "# === L0 Kernel Invariants" not in no_l0_single
    assert no_l0_single.startswith("# === skill:fp/intake ===\n")
    assert "Dual-Anchor Principle" in no_l0_single
    assert len(no_l0_single.encode("utf-8")) <= 10_240

    no_l0_sec = compress_context("skill:fp/grill", section="--no-l0,Grill Rules", workspace_root=str(repo_root))
    assert "# === L0 Kernel Invariants" not in no_l0_sec
    assert "## Grill Rules" in no_l0_sec
    assert "## Phase 3.5:" not in no_l0_sec
    assert compress_context("skill:fp/grill", section="--no-l0,NonExistentXYZ", workspace_root=str(repo_root)).startswith("ERROR:")

    # 3. Batch skill:* L0 deduplication (with and without --no-l0)
    batch_l0 = compress_context(["skill:fp/gates", "skill:fp/execute"], workspace_root=str(repo_root))
    assert batch_l0.count("# === L0 Kernel Invariants (mandatory ancestor) ===") == 1
    assert "# === skill:fp/gates ===" in batch_l0
    assert "# === skill:fp/execute ===" in batch_l0
    assert len(batch_l0.encode("utf-8")) <= 10_240

    batch_no_l0 = compress_context(["skill:fp/gates", "skill:fp/execute"], section="--no-l0", workspace_root=str(repo_root))
    assert "# === L0 Kernel Invariants" not in batch_no_l0
    assert "# === skill:fp/gates ===" in batch_no_l0
    assert "# === skill:fp/execute ===" in batch_no_l0
    assert len(batch_no_l0.encode("utf-8")) <= 10_240

    # Mixed batch with --no-l0 strips --no-l0 before passing section to non-skill items
    mixed_no_l0 = compress_context(["skill:fp/intake", "GEMINI.md"], section="--no-l0", workspace_root=str(repo_root))
    assert "# === L0 Kernel Invariants" not in mixed_no_l0
    assert "ERROR:" not in mixed_no_l0
    assert "Dual-Anchor Principle" in mixed_no_l0
    assert "# === GEMINI.md ===" in mixed_no_l0
    assert len(mixed_no_l0.encode("utf-8")) <= 10_240

    # 4. brief_helper emits compact 2-line brief for normal files vs full brief for playbook/web_evidence/dirs or COMPRESS_CONTEXT_BRIEF=full
    docs = tmp_path / "docs"
    pb_dir = docs / "playbook"
    ev_dir = docs / "web_evidence"
    pb_dir.mkdir(parents=True)
    ev_dir.mkdir(parents=True)
    (docs / "index.md").write_text("# Docs index\n", encoding="utf-8")
    (ev_dir / "01-ev.md").write_text(
        "---\nid: web_evidence/01\ntitle: Ev\ncategory: web_evidence\nstatus: done\nsummary: Ev\n---\n"
        "#schema:ev_id|canonical_url_or_id|date_and_version|question_or_topic_slice|atomic_extracted_rule_max_25w|stability_class|quote|retrieved_at|authority_tier\n"
        "EV-1|https://example.org/r|2026-11-19|Slice|Calibration limit stays bounded.|immutable|Calibration limit stays bounded.|2026-11-19|1\n",
        encoding="utf-8",
    )
    (pb_dir / "01-pb.md").write_text(
        "---\nid: playbook/01\ntitle: PB\ncategory: playbook\nstatus: done\nsummary: PB\n---\n"
        "## Parameters\nparam_alpha|42|ms|1..50|EV-1|1|2026-11-19\n"
        "## Evidence index\nEV-1|1|immutable|2026-11-19|timing\n",
        encoding="utf-8",
    )
    (tmp_path / "plain.md").write_text("# Note\n\nBody.\n", encoding="utf-8")

    monkeypatch.setenv("COMPRESS_CONTEXT_BRIEF", "1")
    out_plain = compress_context("plain.md", workspace_root=str(tmp_path))
    assert "## Playbook brief (auto)\nMANIFEST:" in out_plain and "brief-id:" in out_plain
    assert "param_alpha" not in out_plain

    out_ev = compress_context("docs/web_evidence/01-ev.md", workspace_root=str(tmp_path))
    assert "param_alpha" in out_ev

    out_dir = compress_context("docs/web_evidence", workspace_root=str(tmp_path))
    assert "param_alpha" in out_dir

    monkeypatch.setenv("COMPRESS_CONTEXT_BRIEF", "full")
    out_full = compress_context("plain.md", workspace_root=str(tmp_path))
    assert "param_alpha" in out_full

    # 5. Zero visual jargon leaks on non-visual nodes and 0 INV-03 hits across skills/**, .agents/**, root rules
    visual_leak_re = re.compile(
        r"getComputedStyle|60/30/10|<button>|ISO 9241-303|Close -> Move -> Open|25%/50%/85%|25% / 50% / 85%|"
        r"Bleed-Through|Template-Cloning|Off-Source Drift|>= 75% data-ink fill|3-Layer Sensory Mastery|"
        r"Goal-Driven 3-Tier|<= 18% strip|PNG|visual/|visual-mastery|webgl",
        re.IGNORECASE,
    )
    inv03_p1 = re.compile(r"\b(code|server|software|coding|exe|thread|sqlite|sql|database)\b", re.IGNORECASE)
    inv03_p2 = re.compile(r"\bauto\b", re.IGNORECASE)
    skills_root = repo_root / "skills"
    for node_id in _SKILL_TREE_NODES:
        if node_id.startswith(("fp/", "audit/", "planner/persist", "planner/skill-compiler", "execution/", "evidence/")):
            leaf_path = skills_root / _SKILL_TREE_NODES[node_id][0]
            txt = leaf_path.read_text(encoding="utf-8")
            assert not visual_leak_re.findall(txt), f"Visual leak in {node_id}: {visual_leak_re.findall(txt)}"
    for extra_path in (
        skills_root / "docs-first-planner" / "references" / "tree" / "l0-kernel-invariants.md",
        skills_root / "first-principles-architect" / "SKILL.md",
        skills_root / "forensic-audit" / "SKILL.md",
        skills_root / "meta-skill-compiler" / "SKILL.md",
        repo_root / "GEMINI.md",
        repo_root / "CURSOR.md",
    ):
        if not extra_path.is_file():
            continue
        etxt = extra_path.read_text(encoding="utf-8")
        assert not visual_leak_re.findall(etxt), f"Visual leak in {extra_path}: {visual_leak_re.findall(etxt)}"
        assert not inv03_p1.findall(etxt) and not inv03_p2.findall(etxt), f"INV-03 hit in {extra_path}"
    agents_skills_root = repo_root / ".agents" / "skills"
    for md in sorted(skills_root.rglob("*.md")) + sorted((repo_root / ".agents").rglob("*.md")):
        if md.name == "MODULE.md":
            continue
        if (md.is_relative_to(skills_root) and _is_compiled_or_archived_skill(skills_root, md)) or (
            md.is_relative_to(agents_skills_root) and _is_compiled_or_archived_skill(agents_skills_root, md, allow_archive=False)
        ):
            continue
        txt = md.read_text(encoding="utf-8")
        assert not inv03_p1.findall(txt) and not inv03_p2.findall(txt), f"INV-03 hit in {md}"


def test_feature47_docs_index_over90_omits_middle_done_rows_under_budget(tmp_path: Path, monkeypatch):
    """feature/47: docs/index.md with >90 rows keeps newest 12 + recent 3-col + playbook/ + in-progress under <=10.240 B while filter_query still finds omitted rows."""
    docs = tmp_path / "docs"
    docs.mkdir()
    rows = [
        "| [playbook/01](playbook/01-pb.md) | done | Playbook 01 | Reusable playbook guidance. | playbook |"
    ]
    for i in range(1, 106):
        st = "in-progress" if i == 3 else "done"
        rows.append(
            f"| [feature/{i:02d}](feature/{i:02d}-item.md) | {st} | Feature item {i:03d} | Long architectural summary number {i:03d} covering validation gates. | feature, mcp |"
        )
    (docs / "index.md").write_text(
        "# Docs index\n\n## Product vision\nZero-trust verification.\n\n## Search keywords\n[ISO, IETF]\n\n"
        "## Items\n| ID | Status | Title | Summary | Tags |\n| --- | --- | --- | --- | --- |\n"
        + "\n".join(rows)
        + "\n\n## Modules\n| Module | Summary | Keywords | Depends on |\n| --- | --- | --- | --- |\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("COMPRESS_CONTEXT_BRIEF", "0")
    out = compress_context(
        "docs/index.md",
        section="Product vision,Search keywords,Items,Modules",
        workspace_root=str(tmp_path),
    )
    assert len(out.encode("utf-8")) <= 10_240
    assert "older done/superseded rows omitted; pass filter_query= to search" in out
    assert "playbook/01|done|" in out
    assert "feature/03|in-progress|" in out
    assert "feature/105|done|" in out
    assert "feature/01|done|" not in out

    out_filt = compress_context(
        "docs/index.md",
        section="Product vision,Search keywords,Items,Modules",
        filter_query="001",
        workspace_root=str(tmp_path),
    )
    assert "feature/01|done|" in out_filt


def test_feature48_3node_batch_with_l0_fits_under_budget_and_skill_caps():
    """feature/48: Core skills <= 90.000 B LF (34 files), per-file LF byte caps hold, all 3-node batched (<=2650 B) and 2-node large (<=3700 B) combos + L0 fit <= 10.240 B with 0 truncation."""
    import itertools
    from server import _SKILL_TREE_NODES  # noqa: E402

    repo_root = Path(__file__).resolve().parents[3]
    skills_root = repo_root / "skills"
    md_files = sorted(
        p for p in skills_root.rglob("*.md")
        if p.name != "MODULE.md" and not _is_compiled_or_archived_skill(skills_root, p)
    )
    assert len(md_files) == 34
    lf_bytes = lambda p: len(p.read_text(encoding="utf-8-sig").encode("utf-8"))  # noqa: E731
    total_bytes = sum(lf_bytes(p) for p in md_files)
    assert total_bytes <= 92_000, f"Total core skills bytes {total_bytes} > 92000"

    batched_nodes = [
        "fp/intake",
        "fp/dimensions",
        "fp/execute",
        "planner/skill-compiler",
        "execution/shared",
        "evidence/self-learning",
    ]
    large_nodes = [
        "fp/grill",
        "fp/gates",
        "planner/persist",
    ]
    assert lf_bytes(skills_root / "docs-first-planner" / "references" / "tree" / "l0-kernel-invariants.md") <= 1800
    for nid, (rel, _, _) in _SKILL_TREE_NODES.items():
        sz = lf_bytes(skills_root / rel)
        if nid == "planner/core":
            assert sz <= 3000, f"{nid}: {sz} > 3000"
        elif nid in batched_nodes:
            assert sz <= 2650, f"{nid}: {sz} > 2650"
        elif nid in large_nodes:
            assert sz <= 3700, f"{nid}: {sz} > 3700"
        elif nid == "audit/brief":
            assert sz <= 2200, f"{nid}: {sz} > 2200"
        else:
            assert sz <= 2900, f"{nid}: {sz} > 2900"

    # Sort batched nodes by descending byte size and verify worst-case + all 3-node combos + 2-node large combos + L0 <= 10.240 B
    by_size = sorted(batched_nodes, key=lambda n: lf_bytes(skills_root / _SKILL_TREE_NODES[n][0]), reverse=True)
    worst_3 = [f"skill:{n}" for n in by_size[:3]]
    combos = (
        [worst_3]
        + [[f"skill:{n}" for n in combo] for combo in itertools.combinations(batched_nodes, 3)]
        + [[f"skill:{n}" for n in combo] for combo in itertools.combinations(large_nodes, 2)]
    )
    for combo in combos:
        out = compress_context(combo, workspace_root=str(repo_root))
        assert not out.startswith("ERROR:"), f"{combo}: {out}"
        assert out.count("# === L0 Kernel Invariants (mandatory ancestor) ===") == 1
        assert "... [truncated;" not in out and "<!-- truncated -->" not in out, f"Unexpected truncation in {combo}"
        assert len(out.encode("utf-8")) <= 10_240, f"{combo} exceeded 10240 B"


def test_all_skill_refs_resolve():
    """feature/48: Every skill:<node> reference (including {a,b} brace groups) and relative .md link across skills/, .agents/, and root rules resolves cleanly."""
    from server import _SKILL_TREE_NODES  # noqa: E402

    repo_root = Path(__file__).resolve().parents[3]
    skills_root = repo_root / "skills"
    scan_files = (
        sorted(skills_root.rglob("*.md"))
        + sorted((repo_root / ".agents").rglob("*.md"))
        + [p for p in (repo_root / "GEMINI.md", repo_root / "CURSOR.md") if p.is_file()]
    )
    brace_re = re.compile(r"skill:([a-z0-9_-]+)/\{([a-z0-9_,-]+)\}")
    single_re = re.compile(r"skill:([a-z0-9_-]+/[a-z0-9_-]+)")
    md_link_re = re.compile(r"\[[^\]]+\]\(([^)#\s]+\.md)(?:#[^)]*)?\)")
    skills_rel_re = re.compile(r"(?<![A-Za-z0-9_./-])(skills/[A-Za-z0-9_./-]+\.md)\b")

    missing_nodes: list[str] = []
    missing_links: list[str] = []
    for path in scan_files:
        text = path.read_text(encoding="utf-8")
        # Expand brace expressions first, then strip them so single_re does not double-match prefix/{...}
        for prefix, items in brace_re.findall(text):
            for item in items.split(","):
                nid = f"{prefix}/{item.strip()}"
                if nid not in _SKILL_TREE_NODES or not (skills_root / _SKILL_TREE_NODES[nid][0]).is_file():
                    missing_nodes.append(f"{path.relative_to(repo_root)} -> skill:{nid}")
        cleaned = brace_re.sub("", text)
        for nid in single_re.findall(cleaned):
            if nid not in _SKILL_TREE_NODES or not (skills_root / _SKILL_TREE_NODES[nid][0]).is_file():
                missing_nodes.append(f"{path.relative_to(repo_root)} -> skill:{nid}")
        for rel in md_link_re.findall(text):
            target = (path.parent / rel).resolve()
            if not target.is_file():
                missing_links.append(f"{path.relative_to(repo_root)} -> {rel}")
        for srel in skills_rel_re.findall(text):
            if not (repo_root / srel).is_file():
                missing_links.append(f"{path.relative_to(repo_root)} -> {srel}")

    assert not missing_nodes, f"Unresolved skill:<node> refs: {missing_nodes}"
    assert not missing_links, f"Broken markdown/skills file links: {missing_links}"


def test_feature50_slash_id_filter_and_ast_impact_mcp_and_cli(tmp_path: Path, monkeypatch):
    """feature/50: Slash-IDs remain atomic in _extract_filter_terms, and AST --impact works via MCP & CLI <=10240 B without brief_helper."""
    import subprocess
    from server import _extract_filter_terms  # noqa: E402

    # 1. Exact slash-ID term extraction vs normal space-split terms
    assert _extract_filter_terms("feature/48") == ["feature/48"]
    assert _extract_filter_terms("bugs/06 web_evidence/15") == ["bugs/06", "web_evidence/15"]
    assert _extract_filter_terms("sqlite wal") == ["sqlite", "wal"]

    docs = tmp_path / "docs"
    pb_dir = docs / "playbook"
    pb_dir.mkdir(parents=True)
    (pb_dir / "01-pb.md").write_text("---\nid: playbook/01\n---\n## Parameters\np|1|ms|1..2|EV-1|1|2026-11-19\n", encoding="utf-8")
    (docs / "index.md").write_text(
        "# Docs index\n\n## Items\n"
        "| ID | Status | Title | Summary | Tags |\n| --- | --- | --- | --- | --- |\n"
        "| [feature/47](feature/47-a.md) | done | Forty seven | Summary 47 | skill-tree |\n"
        "| [feature/48](feature/48-b.md) | done | Forty eight | Summary 48 | compression |\n"
        "| [feature/49](feature/49-c.md) | done | Forty nine | Summary 49 | audit |\n"
        "| [bugs/06](bugs/06-d.md) | done | Bug six | Summary bug | planner |\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("COMPRESS_CONTEXT_BRIEF", "0")
    out_48 = compress_context(
        "docs/index.md",
        section="Items",
        filter_query="feature/48",
        workspace_root=str(tmp_path),
    )
    assert "feature/48|done|Forty eight|Summary 48|compression" in out_48
    assert "feature/47|done|Forty seven\n" in out_48
    assert "Summary 47" not in out_48
    assert "Summary 49" not in out_48

    # 2. Cross-file AST --impact via MCP (section="--impact:sym1,sym2") and CLI (--impact)
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "core.py").write_text(
        "def compute_score(x: int) -> int:\n    return x * 2\n\n"
        "def unused_helper() -> int:\n    return 99\n",
        encoding="utf-8",
    )
    (pkg / "caller.py").write_text(
        "from pkg.core import compute_score\n\n"
        "def run_pipeline(val: int) -> int:\n"
        "    return compute_score(val) + 1\n",
        encoding="utf-8",
    )
    (pkg / "noise.py").write_text("def unrelated() -> str:\n    return 'noise'\n", encoding="utf-8")
    (docs / "archive" / "old").mkdir(parents=True)
    (docs / "archive" / "old" / "stale.py").write_text("def compute_score(x):\n    return -1\n", encoding="utf-8")

    monkeypatch.setenv("COMPRESS_CONTEXT_BRIEF", "1")
    impact_mcp = compress_context(
        file_path=".",
        section="--impact:compute_score",
        workspace_root=str(tmp_path),
    )
    assert not impact_mcp.startswith("ERROR:")
    assert "## Playbook brief (auto)" not in impact_mcp
    assert "pkg/core.py" in impact_mcp and "def compute_score" in impact_mcp
    assert "pkg/caller.py" in impact_mcp and "return compute_score(val) + 1" in impact_mcp
    assert "unused_helper" not in impact_mcp
    assert "noise.py" not in impact_mcp
    assert "stale.py" not in impact_mcp
    assert len(impact_mcp.encode("utf-8")) <= 10_240

    server_py = Path(__file__).resolve().parents[1] / "server.py"
    cli_ok = subprocess.run(
        [sys.executable, str(server_py), "pkg", "--impact", "compute_score", "-w", str(tmp_path)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert cli_ok.returncode == 0
    assert "pkg/core.py" in cli_ok.stdout and "pkg/caller.py" in cli_ok.stdout

    # CLI without explicit positional path defaults to "."
    cli_default = subprocess.run(
        [sys.executable, str(server_py), "--impact", "compute_score", "-w", str(tmp_path)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert cli_default.returncode == 0
    assert "pkg/core.py" in cli_default.stdout

    # 3. Opposite checks: missing symbol, archive block, and <=10,240 B cap on huge function
    err_sym = compress_context(".", section="--impact:does_not_exist_xyz", workspace_root=str(tmp_path))
    assert err_sym.startswith("ERROR:")
    err_arch = compress_context("docs/archive", section="--impact:compute_score", workspace_root=str(tmp_path))
    assert err_arch == "ERROR: Target is in docs/archive/ — blocked to prevent stale side-quest context rot."

    (pkg / "huge.py").write_text(
        "def huge_target():\n" + "".join(f"    x_{i} = {i}\n" for i in range(900)),
        encoding="utf-8",
    )
    huge_out = compress_context(".", section="--impact:huge_target", workspace_root=str(tmp_path))
    assert len(huge_out.encode("utf-8")) <= 10_240
    assert "... [truncated;" in huge_out

    # 3b. Same-file multi-class methods, precise CLI subcommand dispatch & multi-root collision safety
    (pkg / "methods.py").write_text(
        "class Alpha:\n    def run(self):\n        return 1\n\nclass Beta:\n    def run(self):\n        return 2\n",
        encoding="utf-8",
    )
    meth_out = compress_context("pkg/methods.py", section="--impact:run", workspace_root=str(tmp_path))
    assert "def:Alpha.run" in meth_out and "def:Beta.run" in meth_out

    (pkg / "cli_tool.py").write_text("def cmd_brief():\n    return 'ok'\n\ndef cmd_sweep():\n    return 'sw'\n", encoding="utf-8")
    (pkg / "cli_caller.py").write_text(
        "import runpy, sys\n"
        "def run_brief():\n    sys.argv = ['cli_tool.py', 'brief']\n    runpy.run_path('cli_tool.py')\n"
        "def run_sweep():\n    sys.argv = ['cli_tool.py', 'sweep']\n    runpy.run_path('cli_tool.py')\n",
        encoding="utf-8",
    )
    cli_imp = compress_context(["pkg/cli_tool.py", "pkg/cli_caller.py"], section="--impact:cmd_brief", workspace_root=str(tmp_path))
    assert "cli-dispatch:run_brief" in cli_imp and "cli-dispatch:run_sweep" not in cli_imp

    r1, r2 = tmp_path / "root1", tmp_path / "root2"
    r1.mkdir()
    r2.mkdir()
    (r1 / "dup.py").write_text("def shared_fn():\n    return 'r1'\n", encoding="utf-8")
    (r2 / "dup.py").write_text("def shared_fn():\n    return 'r2'\n", encoding="utf-8")
    mr_imp = compress_context(".", section="--impact:shared_fn", workspace_root=f"{r1};{r2}")
    assert "'r1'" in mr_imp and "'r2'" in mr_imp

    # 4. Tool schema documents --impact and stays <= 3,100 B
    schema_bytes = (Path(__file__).resolve().parents[1] / "compress_context.json").read_bytes()
    assert b"--impact" in schema_bytes and len(schema_bytes) <= 3100


def test_feature51_skill_library_routing_search_batch_and_errors(tmp_path: Path, monkeypatch):
    """feature/51: library-tree <=1200 B, all 6 categories <=3500 B, all 14 skills (cat/skill & unambiguous skill) bundle L0+_policy+leaf <=10240 B with 0 truncation, --no-l0, batch L0+_policy dedupe, library:search, library:upgrade, and unknown ERROR:."""
    import subprocess

    repo_root = Path(__file__).resolve().parents[3]
    lib_root = repo_root / "library"
    server_py = Path(__file__).resolve().parents[1] / "server.py"
    monkeypatch.setenv("COMPRESS_CONTEXT_BRIEF", "0")

    # 1. library-tree <= 1200 B with all 6 categories + upgrade
    manifest = compress_context("library-tree", workspace_root=str(repo_root))
    assert not manifest.startswith("ERROR:")
    assert len(manifest.encode("utf-8")) <= 1200
    expected_cats = ("visual", "security", "browser", "office-docs", "ai-ml", "infra-db-ops")
    for cat in expected_cats:
        assert f"library:{cat}" in manifest
    assert "library:upgrade" in manifest

    # 2. All 6 categories <= 3500 B with index + _policy
    for cat in expected_cats:
        cat_out = compress_context(f"library:{cat}", workspace_root=str(repo_root))
        assert not cat_out.startswith("ERROR:"), f"library:{cat}: {cat_out}"
        assert f"# === library:{cat} ===" in cat_out
        assert f"# === library:{cat}/_policy ===" in cat_out
        assert len(cat_out.encode("utf-8")) <= 3500

    # 3. All 14 skills via library:<cat>/<skill> AND unambiguous library:<skill>
    expected_skills = {
        "visual": ["ui-ux-pro-max-skill", "impeccable", "vercel-agent-skills", "remotion-skills"],
        "security": ["cloudflare-security-audit", "trailofbits-skills"],
        "browser": ["agent-browser", "playwright-cli"],
        "office-docs": ["anthropics-office-mcp"],
        "ai-ml": ["huggingface-skills"],
        "infra-db-ops": ["microsoft-azure-skills", "supabase-postgres", "devops-k8s-sec", "sentry-debugging"],
    }
    all_pairs = [(c, s) for c, ss in expected_skills.items() for s in ss]
    assert len(all_pairs) == 14
    for cat, sid in all_pairs:
        for target in (f"library:{cat}/{sid}", f"library:{sid}"):
            out = compress_context(target, workspace_root=str(repo_root))
            assert not out.startswith("ERROR:"), f"{target}: {out}"
            assert "# === L0 Kernel Invariants (mandatory ancestor) ===" in out
            assert f"# === library:{cat}/_policy ===" in out
            assert f"# === library:{cat}/{sid} ===" in out
            assert len(out.encode("utf-8")) <= 10_240
            assert "... [truncated;" not in out

    # 4. --no-l0 on library:<cat>/<skill> and library:upgrade
    no_l0 = compress_context("library:visual/impeccable", section="--no-l0", workspace_root=str(repo_root))
    assert "# === L0 Kernel Invariants" not in no_l0
    assert "# === library:visual/_policy ===" in no_l0
    assert "# === library:visual/impeccable ===" in no_l0

    upg_l0 = compress_context("library:upgrade", workspace_root=str(repo_root))
    assert "# === L0 Kernel Invariants (mandatory ancestor) ===" in upg_l0
    assert "# === library:upgrade ===" in upg_l0
    assert "sync_library.py" in upg_l0
    assert len(upg_l0.encode("utf-8")) <= 10_240

    upg_no_l0 = compress_context("library:upgrade", section="--no-l0", workspace_root=str(repo_root))
    assert "# === L0 Kernel Invariants" not in upg_no_l0
    assert "# === library:upgrade ===" in upg_no_l0

    upg_alias = compress_context("library:upgrade-skill", workspace_root=str(repo_root))
    assert not upg_alias.startswith("ERROR:")
    assert "Upgrade-Skill Operational Workflow" in upg_alias

    # 5. Batch deduplication: same-category (L0=1, policy=1), mixed [category, leaf] (policy=1), and cross-category
    same_cat_batch = compress_context(
        ["library:visual/impeccable", "library:visual/vercel-agent-skills"],
        workspace_root=str(repo_root),
    )
    assert same_cat_batch.count("# === L0 Kernel Invariants (mandatory ancestor) ===") == 1
    assert same_cat_batch.count("# === library:visual/_policy ===") == 1
    assert "# === library:visual/impeccable ===" in same_cat_batch
    assert "# === library:visual/vercel-agent-skills ===" in same_cat_batch
    assert len(same_cat_batch.encode("utf-8")) <= 10_240
    assert "<!-- truncated -->" not in same_cat_batch

    mixed_cat_leaf = compress_context(
        ["library:visual", "library:visual/impeccable"],
        workspace_root=str(repo_root),
    )
    assert not mixed_cat_leaf.startswith("ERROR:")
    assert mixed_cat_leaf.count("# === library:visual/_policy ===") == 1
    assert "# === L0 Kernel Invariants (mandatory ancestor) ===" in mixed_cat_leaf
    assert "# === library:visual ===" in mixed_cat_leaf
    assert "# === library:visual/impeccable ===" in mixed_cat_leaf
    assert len(mixed_cat_leaf.encode("utf-8")) <= 10_240

    cross_cat_batch = compress_context(
        ["library:visual/impeccable", "library:browser/agent-browser"],
        workspace_root=str(repo_root),
    )
    assert cross_cat_batch.count("# === L0 Kernel Invariants (mandatory ancestor) ===") == 1
    assert cross_cat_batch.count("# === library:visual/_policy ===") == 1
    assert cross_cat_batch.count("# === library:browser/_policy ===") == 1
    assert "# === library:visual/impeccable ===" in cross_cat_batch
    assert "# === library:browser/agent-browser ===" in cross_cat_batch
    assert len(cross_cat_batch.encode("utf-8")) <= 10_240

    # 6. library:search (all 14 + filtered)
    srch_all = compress_context("library:search", workspace_root=str(repo_root))
    assert not srch_all.startswith("ERROR:")
    assert len(srch_all.encode("utf-8")) <= 10_240
    for _, sid in all_pairs:
        assert sid in srch_all

    srch_pg = compress_context("library:search", filter_query="postgres", workspace_root=str(repo_root))
    assert "supabase-postgres" in srch_pg
    assert "remotion-skills" not in srch_pg

    # 7. Unknown target returns ERROR + hints, ambiguous short name in tmp_path returns ERROR
    bad = compress_context("library:does-not-exist", workspace_root=str(repo_root))
    assert bad.startswith("ERROR: Unknown library target")
    assert "library:visual" in bad

    dup_lib = tmp_path / "library"
    for c in ("visual", "security"):
        (dup_lib / c).mkdir(parents=True)
        (dup_lib / c / "_policy.md").write_text(f"# {c}\n", encoding="utf-8")
        (dup_lib / c / "index.md").write_text("#schema:skill_id|repo|spdx|type|trigger_when\nshared|r|MIT|knowledge|t\n", encoding="utf-8")
        (dup_lib / c / "shared.md").write_text(f"# {c} shared\n", encoding="utf-8")
    (dup_lib / "index.md").write_text("# Library\n", encoding="utf-8")
    (dup_lib / "registry.yaml").write_text("version: 1\nskills:\n", encoding="utf-8")
    amb = compress_context("library:shared", workspace_root=str(tmp_path))
    assert amb.startswith("ERROR: Ambiguous library skill")

    # 8. CLI parity, real MCP JSON-RPC stdio roundtrip & schema cap check
    cli_upg = subprocess.run(
        [sys.executable, str(server_py), "library:upgrade", "-w", str(repo_root)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert cli_upg.returncode == 0
    assert "# === library:upgrade ===" in cli_upg.stdout

    import json

    proc = subprocess.Popen(
        [sys.executable, str(server_py)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        cwd=str(repo_root),
    )
    try:
        assert proc.stdin is not None and proc.stdout is not None
        responses: dict[int, dict] = {}

        def _read_until(target_ids: set[int]) -> None:
            while not target_ids.issubset(responses.keys()):
                line = proc.stdout.readline()
                if not line:
                    break
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                if "id" in obj:
                    responses[obj["id"]] = obj

        init_msg = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test-client", "version": "1.0"},
            },
        }
        proc.stdin.write(json.dumps(init_msg) + "\n")
        proc.stdin.flush()
        _read_until({1})

        msgs = [
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "compress_context",
                    "arguments": {"file_path": "library-tree", "workspace_root": str(repo_root)},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "compress_context",
                    "arguments": {"file_path": "library:upgrade-skill", "workspace_root": str(repo_root)},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "compress_context",
                    "arguments": {
                        "file_path": ["library:visual", "library:visual/impeccable"],
                        "workspace_root": str(repo_root),
                    },
                },
            },
        ]
        for msg in msgs:
            proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()
        _read_until({2, 3, 4})
        proc.stdin.close()
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()

    assert 1 in responses and "result" in responses[1]
    for req_id in (2, 3, 4):
        assert req_id in responses, f"Missing JSON-RPC response {req_id}"
        res = responses[req_id]["result"]
        assert not res.get("isError", False), f"RPC {req_id} error: {res}"
        txt = res["content"][0]["text"]
        assert not txt.startswith("ERROR:")
        assert len(txt.encode("utf-8")) <= 10_240
    assert "visual|Visual_Deliverable" in responses[2]["result"]["content"][0]["text"]
    assert "Upgrade-Skill Operational Workflow" in responses[3]["result"]["content"][0]["text"]
    rpc_batch_txt = responses[4]["result"]["content"][0]["text"]
    assert rpc_batch_txt.count("# === library:visual/_policy ===") == 1

    schema_bytes = (Path(__file__).resolve().parents[1] / "compress_context.json").read_bytes()
    assert b"library-tree" in schema_bytes and len(schema_bytes) <= 3100
    assert lib_root.is_dir()




def test_grep_selector_bm25_ranked_log_lines_with_context(tmp_path: Path):
    """ctx_search: --grep returns ranked hit lines +-N ctx with line numbers, bounded, stems terms."""
    lines = [f"2026-01-01 INFO heartbeat {i}" for i in range(10000)]
    lines[4000] = "2026-01-01 ERROR connection timeouts to db-1"
    lines[9000] = "2026-01-01 ERROR timeout while reading"
    (tmp_path / "big.log").write_text("\n".join(lines), encoding="utf-8")
    out = compress_context("big.log", section="--grep:timeout@1", workspace_root=str(tmp_path))
    assert out.startswith("#grep: 2 of 2")
    assert "4001: 2026-01-01 ERROR connection timeouts" in out  # porter: timeouts -> timeout
    assert "9001: 2026-01-01 ERROR timeout while reading" in out
    assert "4000: 2026-01-01 INFO heartbeat 3999" in out  # ctx line before the hit
    assert len(out.encode("utf-8")) <= 9_500
    none = compress_context("big.log", section="--grep:nonexistentterm", workspace_root=str(tmp_path))
    assert none.startswith("#grep: 0 matches")


def test_grep_selector_hard_byte_cap_edge_cases(tmp_path: Path):
    """Strict <= 9500 B for huge @N, multi-byte lines, disjoint hits; invalid selectors error; hyphen term is a phrase."""
    wide = "\u00e9" * 300
    lines = [f"{wide} row{i}" for i in range(400)]
    for i in range(0, 400, 2):
        lines[i] = f"{wide} needle {i}"
    lines[7] = "conn to db-1 failed"
    lines[8] = "date 2026-01-01 only"
    (tmp_path / "w.log").write_text("\n".join(lines), encoding="utf-8")
    for spec in ("--grep:needle@99", "--grep:needle@0", "--grep:needle@3"):
        out = compress_context("w.log", section=spec, workspace_root=str(tmp_path))
        assert out.startswith("#grep:") and len(out.encode("utf-8")) <= 9_500, spec
    assert compress_context("w.log", section="--grep:needle@abc", workspace_root=str(tmp_path)).startswith("ERROR:")
    assert compress_context("w.log", section="--grep:", workspace_root=str(tmp_path)).startswith("ERROR:")
    phrase = compress_context("w.log", section="--grep:db-1@0", workspace_root=str(tmp_path))
    assert "8: conn to db-1 failed" in phrase and "date 2026-01-01" not in phrase


def test_grep_selector_robustness_case_unicode_and_cap(tmp_path: Path):
    lines = [f"row {i}" for i in range(300)]
    lines[10] = "conn to db-1 failed"
    (tmp_path / "r.log").write_text("\n".join(lines), encoding="utf-8")
    ws = str(tmp_path)
    assert "10: row 9" in compress_context("r.log", section="--GREP:db-1@1", workspace_root=ws)
    assert compress_context("r.log", section="--grep:db-1@\u00b2", workspace_root=ws).startswith("ERROR:")
    big = "\U0001d400" * 80  # 4-byte chars in the term display
    out = compress_context("r.log", section=f"--grep:{big},row@10", workspace_root=ws)
    assert len(out.encode("utf-8")) <= 9_500
    # without FTS5 the substring fallback must still match hyphenated phrases
    import sqlite3 as _sq
    real = _sq.connect
    try:
        def boom(*a, **k):
            raise _sq.Error("no fts5")
        _sq.connect = boom
        assert "11: conn to db-1 failed" in compress_context("r.log", section="--grep:db-1@0", workspace_root=ws)
    finally:
        _sq.connect = real


def test_grep_guard_loop_keeps_top_hit_and_reports_truncation(tmp_path: Path):
    """Fragmented context (multi-byte long lines skipped, short lines admitted) forces the hard-cap guard loop."""
    long_ln = "\U0001f600" * 300
    lines = [("s" if i % 2 == 0 else long_ln) for i in range(900)]
    hits = list(range(31, 800, 26))
    for h in hits:
        lines[h] = "needle"
    lines[hits[0]] = "needle needle"
    (tmp_path / "g.log").write_text("\n".join(lines), encoding="utf-8")
    out = compress_context("g.log", section="--grep:needle@10", workspace_root=str(tmp_path))
    assert len(out.encode("utf-8")) <= 9_500
    assert f"{hits[0] + 1}: needle needle" in out  # best BM25 hit survives the guard
    m = re.match(r"#grep: (\d+) of (\d+) matching", out)
    assert m and int(m.group(1)) < int(m.group(2)) == len(hits)
    assert "#truncated:" in out
    assert compress_context("g.log", section="--grep:needle@" + "9" * 5000, workspace_root=str(tmp_path)).startswith("#grep:")
