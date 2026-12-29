# Boundaries: see MODULE.md
import ast
import contextlib
import copy
import csv
import io
import json
import os
import re
import sqlite3
import stat
import sys
from pathlib import Path
from typing import Annotated, Any

_CLI_MODE = __name__ == "__main__" and len(sys.argv) > 1

with contextlib.redirect_stdout(sys.stderr):
    class FastMCP:
        def __init__(self, name: str) -> None:
            self.name = name

        def tool(self, **kwargs: Any):  # type: ignore[no-untyped-def]
            return lambda fn: fn

        def run(self) -> None:
            pass

    _HAS_PYDANTIC = False
    if not _CLI_MODE:
        with contextlib.suppress(ImportError):
            from fastmcp import FastMCP  # type: ignore[no-redef]
        try:
            from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator
            _HAS_PYDANTIC = True
        except ImportError:
            pass
    if not _HAS_PYDANTIC:
        BaseModel = object  # type: ignore[assignment,misc]
        AliasChoices = ConfigDict = Field = lambda *a, **kw: None  # type: ignore[assignment]
        field_validator = lambda *a, **kw: (lambda fn: fn)  # type: ignore[assignment]

mcp = FastMCP("context-compressor")

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def _fence_open(ln: str) -> tuple[str, int] | None:
    """Return (fence_char, fence_len) for a valid CommonMark §4.5 opening fence line."""
    m = _FENCE_RE.match(ln)
    if not m:
        return None
    tok = m.group(1)
    if tok[0] == "`" and "`" in ln[m.end():]:
        return None
    return tok[0], len(tok)


def _fence_close(ln: str, fchar: str, flen: int) -> bool:
    """Return True iff ln closes an active CommonMark §4.5 code fence."""
    m = _FENCE_RE.match(ln)
    if not m:
        return False
    tok = m.group(1)
    return tok[0] == fchar and len(tok) >= flen and not ln[m.end():].strip(" \t")
_UNESCAPED_PIPE_RE = re.compile(r"(?<!\\)\|")
_TABLE_SEP_CELL_RE = re.compile(r"^(:?)-{2,}(:?)$")
_SCALAR_TYPES = (str, int, float, bool)
_CODE_EXTENSIONS = {".py", ".ts", ".tsx", ".js", ".jsx"}
_JS_TS_SIG_RE = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?(?:import\s+|interface\s+\w+|type\s+\w+|(?:abstract\s+)?class\s+\w+|(?:async\s+)?function\s+\w+|(?:const|let|var)\s+\w+\s*(?::[^=]+)?=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>)"
)
_JS_TS_METHOD_RE = re.compile(
    r"^\s{2,4}(?:(?:public|private|protected|static|readonly|async|override)\s+)*(?:get\s+|set\s+)?([A-Za-z_$][\w$]*)\s*(?:<[^>]*>)?\s*\([^;]*\)\s*(?::\s*[^{;]+)?\s*\{"
)
_HEAVY_PLAN_SECTION_PREFIXES: tuple[tuple[str, str], ...] = (
    ("starting point", "Starting point"),
    ("decisions", "Decisions"),
    ("scope", "Scope"),
    ("approach", "Approach"),
    ("acceptance criteria", "Acceptance criteria"),
    ("verification", "Verification"),
)


def _validate_file_path_value(value: str | list[str]) -> str | list[str]:
    if isinstance(value, str):
        if not value.strip():
            raise ValueError("file_path must not be empty")
        return value
    if isinstance(value, list):
        if not (1 <= len(value) <= 10):
            raise ValueError("file_path list must contain 1 to 10 paths")
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("file_path list items must be non-empty strings")
        return value
    raise ValueError("file_path must be a non-empty string or list of 1..10 non-empty strings")


class CompressContextInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_path: str | list[str] = Field(
        validation_alias=AliasChoices("file_path", "paths", "files", "path", "file", "filepath"),
        description=(
            "Relative/absolute path, list of 1..10 paths (file_path=[...]), 'skill-tree'/'library-tree'/'domain-tree', or 'skill:<node>'/'library:<target>'/'domain:<name>' (L0+leaf) "
            "for workspace .md/.txt/.json/.py/.ts/.js/.yaml/.toml/.csv files or directories."
        ),
    )
    section: str | None = Field(
        default=None,
        description=(
            "Optional selector: '--raw-lines:A-B' / 'LA-LB' (exact lines for Edit); '--grep:term1,term2@N' (BM25 ranked hit lines +-N ctx, <=9.5 KB, for logs/big files); "
            "for .md/.txt '--frontmatter', '--headings', '--all', 'Why,Scope', or '--raw-section:H'; "
            "for .py '--impact:fn1,fn2'; for .py/.ts/.js '--signatures' or '--exact-symbol:fn' / 'fn,Cls'; "
            "for .json/.yaml/.toml '--summary' or 'k1,k2'."
        ),
    )
    dsv_for_flat_lists: bool = Field(
        default=True,
        description=(
            "When True (default), converts flat, dense JSON lists (top-level or nested under dict keys), "
            "Markdown tables (>= 2 data rows), and .csv/.tsv files into Positional Pipe-DSV (#schema:col1|col2...)."
        ),
    )
    workspace_root: str | None = Field(
        default=None,
        validation_alias=AliasChoices("workspace_root", "root", "cwd"),
        description=(
            "Optional workspace root directory (or ';' / ','-separated multi-roots). Defaults to cwd; "
            "paths outside workspace_root are rejected."
        ),
    )
    filter_query: str | None = Field(
        default=None,
        validation_alias=AliasChoices("filter_query", "filter", "query", "keywords"),
        description=(
            "Optional keyword filter for Markdown/#schema: tables, directories (>= 4 cols: matching rows keep all cols, "
            "others project to first 3) and .json lists/dicts."
        ),
    )

    @field_validator("file_path")
    @classmethod
    def _validate_file_path(cls, value: str | list[str]) -> str | list[str]:
        return _validate_file_path_value(value)


_RAW_RANGE_TOKEN_RE = re.compile(r"^L?(\d+)(?:\s*-\s*L?(\d+))?$", re.IGNORECASE)
_DIR_MAX_BYTES = 10_240


def _part_has_real_prefix(p: Path) -> bool:
    """Return True if p exists/is reparse or has an explicit existing/reparse ancestor prefix."""
    if p.is_dir() or _is_reparse_or_symlink(p):
        return True
    if p.is_absolute():
        cur = p.parent
        while cur != cur.parent:
            if _is_reparse_or_symlink(cur) or cur.is_dir():
                return True
            cur = cur.parent
        return False
    if len(p.parts) < 2:
        return False
    acc = Path(p.parts[0])
    if _is_reparse_or_symlink(acc) or acc.is_dir():
        return True
    for part in p.parts[1:-1]:
        acc = acc / part
        if _is_reparse_or_symlink(acc) or acc.is_dir():
            return True
    return False


def _parse_roots_raw(workspace_root: str | None) -> list[Path]:
    roots: list[Path] = []
    if workspace_root and workspace_root.strip():
        for chunk in workspace_root.split(os.pathsep):
            chunk = chunk.strip()
            if not chunk:
                continue
            chunk_p = Path(chunk)
            is_chunk_link = chunk_p.is_symlink() or (
                callable(getattr(chunk_p, "is_junction", None)) and chunk_p.is_junction()
            )
            if "," in chunk and not chunk_p.exists() and not is_chunk_link:
                parts = [p.strip() for p in chunk.split(",") if p.strip()]
                if len(parts) >= 2 and all(_part_has_real_prefix(Path(p)) for p in parts):
                    roots.extend(Path(p) for p in parts)
                    continue
            roots.append(Path(chunk))
    if not roots:
        roots = [Path.cwd()]
    return roots


def _parse_roots(workspace_root: str | None) -> list[Path]:
    return [p.resolve() for p in _parse_roots_raw(workspace_root)]


def _is_docs_archive_path(target: Path, root: Path | None = None) -> bool:
    parts = [p.lower() for p in target.parts]
    for idx in range(len(parts) - 1):
        if parts[idx] == "docs" and parts[idx + 1] == "archive":
            return True
    if root is not None:
        try:
            rel_parts = [p.lower() for p in target.relative_to(root).parts]
            if root.name.lower() == "docs" and rel_parts and rel_parts[0] == "archive":
                return True
        except ValueError:
            pass
    return False


def _targets_docs_archive(file_path: str, workspace_root: str | None) -> bool:
    try:
        roots = _parse_roots(workspace_root)
        p = Path(file_path)
        if p.is_absolute():
            resolved = p.resolve()
            return any(resolved.is_relative_to(r) and _is_docs_archive_path(resolved, r) for r in roots)
        for r in roots:
            resolved = (r / p).resolve()
            if any(resolved.is_relative_to(root) for root in roots) and _is_docs_archive_path(resolved, r):
                return True
    except (OSError, RuntimeError, ValueError):
        pass
    return False


def _resolve_safe_targets(file_path: str, workspace_root: str | None) -> list[tuple[Path, Path]]:
    try:
        roots = _parse_roots(workspace_root)
        p = Path(file_path)
        if p.is_absolute():
            resolved = p.resolve()
            for r in roots:
                if (
                    resolved.is_relative_to(r)
                    and not _is_docs_archive_path(resolved, r)
                    and (resolved.is_file() or resolved.is_dir())
                ):
                    return [(r, resolved)]
            return []
        matches: list[tuple[Path, Path]] = []
        seen: set[Path] = set()
        for r in roots:
            target = (r / p).resolve()
            if (
                target not in seen
                and any(target.is_relative_to(root) for root in roots)
                and not _is_docs_archive_path(target, r)
                and (target.is_file() or target.is_dir())
            ):
                seen.add(target)
                matches.append((r, target))
        return matches
    except (OSError, RuntimeError, ValueError):
        return []


def _resolve_safe_path(file_path: str, workspace_root: str | None) -> Path | None:
    """Resolve target path strictly within workspace_root roots."""
    targets = _resolve_safe_targets(file_path, workspace_root)
    return targets[0][1] if targets else None


def _compress_directory(
    dir_targets: list[tuple[Path, Path]],
    file_path: str,
    filter_query: str | None,
    include_brief: bool = True,
    workspace_root: str | None = None,
) -> str:
    md_items: list[tuple[str, Path, Path]] = []
    seen_files: set[Path] = set()
    multi_root = len({r for r, _ in dir_targets}) > 1
    root_names = [r.name for r, _ in dir_targets]
    dup_names = len(root_names) != len(set(root_names))
    fp_path = Path(file_path)
    for idx_root, (root, folder) in enumerate(dir_targets):
        res_root = root.resolve()
        orig_folder = fp_path if fp_path.is_absolute() else (root / fp_path)
        is_dom_dir = _is_domain_or_l0_path(orig_folder) or _is_domain_or_l0_path(folder)
        if is_dom_dir and not _path_chain_safe(orig_folder):
            return f"ERROR: Kan map '{file_path}' niet lezen: unsafe symlink or reparse point in path"
        scan_folder = orig_folder if is_dom_dir else folder
        for md in sorted(p for p in scan_folder.rglob("*.md") if p.is_file()):
            res_md = md.resolve()
            if not res_md.is_relative_to(res_root):
                continue
            if _is_docs_archive_path(res_md, res_root) or _is_docs_archive_path(res_md, folder):
                continue
            if res_md in seen_files:
                continue
            seen_files.add(res_md)
            rel = res_md.relative_to(res_root).as_posix()
            if multi_root:
                tag = f"root{idx_root + 1}_{root.name}" if dup_names else root.name
                rel = f"{tag}/{rel}"
            md_items.append((rel, md, res_md))

    if not md_items:
        return f"ERROR: Geen .md-bestanden gevonden in map '{file_path}'."

    terms = _extract_filter_terms(filter_query)
    entries: list[tuple[tuple[int, int, str], list[str]]] = []
    for rel, md, res_md in md_items:
        if _is_virtual_or_protected_tree(md) or _is_virtual_or_protected_tree(res_md):
            raw_err = _check_raw_roots_safe(workspace_root, rel)
            if raw_err:
                return raw_err
        text, read_err = _read_if_protected(md, rel, res_path=res_md)
        if text is None:
            if _is_domain_or_l0_path(md) or _is_domain_or_l0_path(res_md):
                return read_err or f"ERROR: Kan bestand '{rel}' niet lezen."
            continue
        fm_raw = _extract_frontmatter(text) or ""
        fm_title, fm_summary, fm_tags = "", "", ""
        for fl in fm_raw.splitlines():
            if ":" in fl:
                k, _, v = fl.partition(":")
                kl = k.strip().lower()
                if kl == "title":
                    fm_title = v.strip()
                elif kl == "summary":
                    fm_summary = v.strip()
                elif kl == "tags":
                    fm_tags = v.strip().strip("[]").replace(", ", ",")
        fm_hay = f"{fm_title} {fm_summary} {fm_tags}".lower()
        fm_hits = sum(t in fm_hay for t in terms) if terms else 0

        body = text.split("---", 2)[2] if fm_raw and text.lstrip().startswith("---") else text
        blocks: list[tuple[str, list[str]]] = []
        cur_header, cur_rows, md_buf, in_fence, fence_char, fence_len = "", [], [], False, "", 0
        for ln in body.splitlines():
            if not in_fence:
                fo = _fence_open(ln)
                if fo is not None:
                    in_fence, fence_char, fence_len = True, fo[0], fo[1]
                    continue
            else:
                if _fence_close(ln, fence_char, fence_len):
                    in_fence = False
                continue
            st = ln.strip()
            if _is_md_table_line(st):
                md_buf.append(st)
                continue
            if md_buf:
                dsv_lines = _format_table_block(md_buf, convert_to_dsv=True, compact_tags=True)
                if dsv_lines and dsv_lines[0].startswith("#schema:"):
                    blocks.append((dsv_lines[0], dsv_lines[1:]))
                md_buf = []
            if st.startswith("#schema:"):
                if cur_header and cur_rows:
                    blocks.append((cur_header, cur_rows))
                cur_header, cur_rows = st, []
            elif cur_header and "|" in st and not st.startswith("#"):
                cur_rows.append(st)
            elif not st or st.startswith("#"):
                if cur_header and cur_rows:
                    blocks.append((cur_header, cur_rows))
                cur_header, cur_rows = "", []
        if md_buf:
            dsv_lines = _format_table_block(md_buf, convert_to_dsv=True, compact_tags=True)
            if dsv_lines and dsv_lines[0].startswith("#schema:"):
                blocks.append((dsv_lines[0], dsv_lines[1:]))
        if cur_header and cur_rows:
            blocks.append((cur_header, cur_rows))

        row_hit_counts = [sum(t in r.lower() for t in terms) for _, rows in blocks for r in rows]
        max_rh = max(row_hit_counts, default=0)
        total_rh = sum(row_hit_counts)
        if terms and fm_hits == 0 and max_rh == 0:
            continue

        file_lines = [f"## {rel}" + (f" [tags:{fm_tags}]" if fm_tags else "")]
        if not terms and fm_summary:
            file_lines.append(fm_summary)
        for hdr, rows in blocks:
            col_cnt = len(_UNESCAPED_PIPE_RE.split(hdr[8:]))
            file_lines.append(hdr)
            matched_rows: list[str] = []
            other_rows: list[str] = []
            for r in rows:
                rh = sum(t in r.lower() for t in terms) if terms else 1
                if rh > 0 or (terms and max_rh == 0 and fm_hits > 0):
                    matched_rows.append(r)
                else:
                    parts = _UNESCAPED_PIPE_RE.split(r)
                    other_rows.append("|".join(parts[:3]) if col_cnt >= 4 and len(parts) >= 4 else r)
            file_lines.extend(matched_rows)
            file_lines.extend(other_rows)
        entries.append(((-max_rh, -(total_rh + fm_hits), rel), file_lines))

    if not entries:
        return f"Geen overeenkomsten voor '{filter_query}' in '{file_path}' ({len(md_items)} bestanden doorzocht)."
    if terms:
        entries.sort(key=lambda item: item[0])

    cap_notice = "\n<!-- truncated to <=10240 B -->"
    pb_reserve = 0
    if include_brief and dir_targets and os.environ.get("COMPRESS_CONTEXT_BRIEF", "1").strip() != "0":
        import sys as _sys
        _d = str(Path(__file__).resolve().parent)
        if _d not in _sys.path:
            _sys.path.insert(0, _d)
        import brief_helper
        if brief_helper.discover_playbook_docs(dir_targets[0][1], str(dir_targets[0][0])):
            pb_reserve = 160
    hard_cap = _DIR_MAX_BYTES - len(cap_notice.encode("utf-8")) - pb_reserve
    out_lines: list[str] = []
    cur_bytes = 0
    truncated = False
    for _, lines_blk in entries:
        for ln in lines_blk:
            ln_b = len(ln.encode("utf-8")) + (1 if out_lines else 0)
            if cur_bytes + ln_b > hard_cap:
                truncated = True
                break
            out_lines.append(ln)
            cur_bytes += ln_b
        if truncated:
            break
    res = "\n".join(out_lines)
    if truncated:
        res = f"{res}{cap_notice}" if res else cap_notice.lstrip()
    if include_brief and dir_targets and os.environ.get("COMPRESS_CONTEXT_BRIEF", "1").strip() != "0":
        _d = str(Path(__file__).resolve().parent)
        if _d not in sys.path:
            sys.path.insert(0, _d)
        import brief_helper
        res = brief_helper.append_auto_playbook_brief(
            res,
            path_hint=dir_targets[0][1],
            workspace_root=str(dir_targets[0][0]),
            query=filter_query,
            budget_cap=_DIR_MAX_BYTES,
        )
    return res


def _extract_raw_line_ranges(raw_text: str, raw_sec: str, file_path: str) -> str | None:
    """Fast-path O(N) exact raw line slicer when raw_sec is '--raw-lines[: ]A-B' or 'LA-LB[,LC-LD]'."""
    s = raw_sec.strip()
    low = s.lower()
    if low.startswith(("--raw-lines", "raw-lines:", "raw-lines ")):
        spec = s.split("raw-lines", 1)[1].lstrip(": ").strip()
        if not spec:
            return f"ERROR: Ongeldige regel-selector '{raw_sec}' voor '{file_path}'."
    elif re.match(r"^L\d+(?:\s*-\s*L?\d+)?(?:\s*,\s*L?\d+(?:\s*-\s*L?\d+)?)*$", s, re.IGNORECASE):
        spec = s
    else:
        return None
    tokens = [t.strip() for t in spec.split(",") if t.strip()]
    if not tokens:
        return f"ERROR: Ongeldige regel-selector '{raw_sec}' voor '{file_path}'."
    lines = raw_text.splitlines()
    n = len(lines)
    blocks: list[str] = []
    for tok in tokens:
        m = _RAW_RANGE_TOKEN_RE.match(tok)
        if not m:
            return f"ERROR: Ongeldige regel-selector '{raw_sec}' voor '{file_path}'."
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        if a < 1 or b < a or (n == 0) or a > n:
            return f"ERROR: Regelbereik '{tok}' buiten bestand (1..{n}) in '{file_path}'."
        b_clamped = min(b, n)
        blocks.append(f"# L{a}-L{b_clamped}\n" + "\n".join(lines[a - 1 : b_clamped]))
    return "\n\n".join(blocks)


_GREP_MAX_BYTES = 9_500
_GREP_MAX_LINE = 300


def _extract_grep_lines(raw_text: str, raw_sec: str, file_path: str) -> str | None:
    """ctx_search for big files/logs: '--grep:term1,term2[@N]' -> BM25-ranked hit lines +-N context (default 2).

    Uses an in-memory SQLite FTS5 index (porter); falls back to substring match. Output <= _GREP_MAX_BYTES.
    """
    s = raw_sec.strip()
    low = s.lower()
    if not (low == "--grep" or low.startswith(("--grep:", "--grep ", "grep:"))):
        return None
    spec = s[low.find("grep") + 4 :].lstrip(": ").strip()
    ctx = 2
    m_ctx = re.search(r"@(\S*)\s*$", spec)
    if m_ctx:
        if not (m_ctx.group(1).isascii() and m_ctx.group(1).isdigit()):
            return f"ERROR: Ongeldige @N in grep-selector '{raw_sec}' voor '{file_path}'."
        _dg = m_ctx.group(1).lstrip("0") or "0"
        ctx = 10 if len(_dg) > 2 else min(int(_dg), 10)
        spec = spec[: m_ctx.start()]
    # each comma/whitespace-separated term becomes one FTS5 phrase (so 'db-1' stays 'db 1', not OR)
    phrases = []
    for raw_t in re.split(r"[,\s]+", spec):
        toks = re.findall(r"[^\W_]+", raw_t)
        if toks:
            phrases.append(toks)
    if not phrases:
        return f"ERROR: Lege grep-selector '{raw_sec}' voor '{file_path}'."
    shown_terms = ",".join("-".join(p) for p in phrases).encode("utf-8")[:80].decode("utf-8", "ignore")
    lines = raw_text.splitlines()
    n = len(lines)
    ranked: list[int] = []
    try:
        con = sqlite3.connect(":memory:")
        try:
            con.execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize='porter')")
            con.executemany("INSERT INTO t(rowid, x) VALUES (?, ?)", enumerate(lines, 1))
            q = " OR ".join('"' + " ".join(p) + '"' for p in phrases)
            ranked = [r for (r,) in con.execute("SELECT rowid FROM t WHERE t MATCH ? ORDER BY bm25(t), rowid", (q,))]
        finally:
            con.close()
    except sqlite3.Error:
        pats = [re.compile(r"[\W_]+".join(map(re.escape, p)), re.IGNORECASE) for p in phrases]
        ranked = [i for i, ln in enumerate(lines, 1) if any(pt.search(ln) for pt in pats)]
    if not ranked:
        return f"#grep: 0 matches for {shown_terms} in '{file_path}' ({n} lines)"

    def _cost(i: int) -> int:
        return len(f"{i}: {lines[i - 1][:_GREP_MAX_LINE]}".encode("utf-8")) + 1

    budget = _GREP_MAX_BYTES - 400  # reserve header + footer
    covered: set[int] = set()
    used = 0
    shown_hits = 0
    for hit in ranked:
        if hit in covered:
            shown_hits += 1
            continue
        if used + 24 + _cost(hit) > budget:
            break
        used += 24 + _cost(hit)  # 24 B conservative run-header allowance
        covered.add(hit)
        shown_hits += 1
        for d in range(1, ctx + 1):
            for i in (hit - d, hit + d):
                if 1 <= i <= n and i not in covered and used + _cost(i) <= budget:
                    covered.add(i)
                    used += _cost(i)
    def _render() -> str:
        out = [f"#grep: {shown_hits} of {len(ranked)} matching lines shown for {shown_terms} ({n} lines; ranked BM25, ctx +-{ctx})"]
        run: list[int] = []
        for i in sorted(covered) + [None]:  # type: ignore[list-item]
            if run and (i is None or i != run[-1] + 1):
                out.append(f"# L{run[0]}-L{run[-1]}")
                out.extend(f"{j}: {lines[j - 1][:_GREP_MAX_LINE]}" for j in run)
                run = []
            if i is not None:
                run.append(i)
        if shown_hits < len(ranked):
            out.append(f"#truncated: showed {shown_hits} of {len(ranked)} matches (narrow terms or lower @N)")
        return "\n".join(out)

    ranked_set = set(ranked)
    rank_pos = {h: idx for idx, h in enumerate(ranked)}
    result = _render()
    while len(result.encode("utf-8")) > _GREP_MAX_BYTES and len(covered) > 1:  # hard guarantee
        ctx_only = covered - ranked_set
        covered.discard(max(ctx_only) if ctx_only else max(covered, key=rank_pos.__getitem__))
        shown_hits = sum(1 for h in ranked if h in covered)
        result = _render()
    return result


def _is_scalar(value: Any) -> bool:
    return value is None or isinstance(value, _SCALAR_TYPES)


def _format_dsv_scalar(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value)
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    return text.replace("|", r"\|")


def _can_convert_to_pipe_dsv(data: Any) -> tuple[bool, list[str]]:
    """Check if JSON data is a flat, dense list of >= 2 non-empty scalar dicts."""
    if not isinstance(data, list) or len(data) < 2:
        return False, []

    all_keys: list[str] = []
    seen_keys: set[str] = set()

    for row in data:
        if not isinstance(row, dict) or not row:
            return False, []
        for k, v in row.items():
            if not isinstance(k, str) or not _is_scalar(v):
                return False, []
            if k not in seen_keys:
                seen_keys.add(k)
                all_keys.append(k)

    if not all_keys:
        return False, []

    total_keys = len(all_keys)
    for row in data:
        present_count = sum(
            1 for k in all_keys if k in row and row[k] is not None
        )
        if present_count / total_keys < 0.8:
            return False, []

    return True, all_keys


def _list_to_pipe_dsv(data: list[dict[str, Any]], all_keys: list[str]) -> str:
    header = "#schema:" + "|".join(_format_dsv_scalar(k) for k in all_keys)
    lines = [header]
    for row in data:
        lines.append(
            "|".join(_format_dsv_scalar(row.get(k)) for k in all_keys)
        )
    return "\n".join(lines)


def _summarize_json_value(v: Any) -> str:
    if isinstance(v, list):
        cols = list(v[0].keys())[:10] if v and isinstance(v[0], dict) else []
        return f"list[{len(v)}]" + (f" cols=[{','.join(str(c) for c in cols)}]" if cols else "")
    if isinstance(v, dict):
        ks = list(v.keys())[:10]
        return f"dict[{len(v)}] keys=[{','.join(str(k) for k in ks)}]"
    return json.dumps(v, ensure_ascii=False)


def _compress_json_content(
    raw_text: str,
    dsv_for_flat_lists: bool,
    file_path: str,
    section: str | None = None,
    filter_query: str | None = None,
) -> str:
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        return f"ERROR: Ongeldige JSON in '{file_path}': {exc}"

    sec_clean = section.strip() if section else ""
    sec_low = sec_clean.lower()
    if sec_low in ("--summary", "--outline", "--signatures") or (
        sec_low in ("summary", "outline", "signatures")
        and not (isinstance(data, dict) and sec_clean.casefold() in {k.casefold() for k in data.keys() if isinstance(k, str)})
    ):
        if isinstance(data, dict):
            return "\n".join(f"{k}: {_summarize_json_value(v)}" for k, v in data.items())
        return _summarize_json_value(data)

    if sec_clean:
        if not isinstance(data, dict):
            return f"ERROR: Sectie-extractie op JSON vereist een JSON-object in '{file_path}'."
        req_keys = [k.strip() for k in sec_clean.split(",") if k.strip()]
        resolved_keys: list[str] = []
        lower_map = {k.casefold(): k for k in data.keys() if isinstance(k, str)}
        for rk in req_keys:
            if rk in data:
                resolved_keys.append(rk)
            elif rk.casefold() in lower_map:
                resolved_keys.append(lower_map[rk.casefold()])
            else:
                return f"ERROR: Sleutel '{rk}' niet gevonden in '{file_path}'."

        if len(resolved_keys) == 1:
            single_val = data[resolved_keys[0]]
            if isinstance(single_val, (list, dict)):
                data = single_val
            else:
                data = {resolved_keys[0]: single_val}
        else:
            data = {k: data[k] for k in resolved_keys}

    terms = _extract_filter_terms(filter_query)
    if terms:
        def _matches_item(item: Any) -> bool:
            hay = json.dumps(item, ensure_ascii=False).lower()
            return any(t in hay for t in terms)

        if isinstance(data, list):
            data = [it for it in data if _matches_item(it)]
        elif isinstance(data, dict):
            has_list = any(isinstance(v, list) for v in data.values())
            if has_list:
                filtered_dict: dict[str, Any] = {}
                for k, v in data.items():
                    if isinstance(v, list):
                        filtered_dict[k] = [it for it in v if _matches_item(it)]
                    elif _is_scalar(v) or (isinstance(v, dict) and len(v) <= 8):
                        filtered_dict[k] = v
                    elif _matches_item({k: v}):
                        filtered_dict[k] = v
                data = filtered_dict
            else:
                data = {k: v for k, v in data.items() if _matches_item({k: v})}

    if dsv_for_flat_lists:
        eligible, all_keys = _can_convert_to_pipe_dsv(data)
        if eligible:
            return _list_to_pipe_dsv(data, all_keys)

        if isinstance(data, dict) and data:
            nested_dsv: dict[str, tuple[bool, list[str]]] = {}
            any_nested_eligible = False
            for k, v in data.items():
                ok, keys = _can_convert_to_pipe_dsv(v)
                nested_dsv[k] = (ok, keys)
                if ok:
                    any_nested_eligible = True

            if any_nested_eligible:
                if len(data) == 1:
                    only_key = next(iter(data.keys()))
                    _, keys = nested_dsv[only_key]
                    return f"#key:{only_key}\n{_list_to_pipe_dsv(data[only_key], keys)}"
                blocks: list[str] = []
                for k, v in data.items():
                    ok, keys = nested_dsv[k]
                    if ok:
                        blocks.append(f"#key:{k}\n{_list_to_pipe_dsv(v, keys)}")
                    else:
                        blocks.append(
                            f"#key:{k}\n{json.dumps(v, separators=(',', ':'), ensure_ascii=False)}"
                        )
                return "\n".join(blocks)

    return json.dumps(data, separators=(",", ":"), ensure_ascii=False)


def _compress_csv_or_tsv(raw_text: str, delimiter: str, dsv_for_flat_lists: bool) -> str:
    reader = csv.reader(io.StringIO(raw_text), delimiter=delimiter)
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not rows:
        return ""
    if dsv_for_flat_lists and len(rows) >= 2:
        header = "#schema:" + "|".join(_format_dsv_scalar(c.strip()) for c in rows[0])
        out_lines = [header]
        for row in rows[1:]:
            out_lines.append("|".join(_format_dsv_scalar(c.strip()) for c in row))
        return "\n".join(out_lines)
    return "\n".join("|".join(_format_dsv_scalar(c.strip()) for c in row) for row in rows)


def _compress_yaml_or_toml(raw_text: str, section: str | None, file_path: str) -> str:
    lines = raw_text.splitlines()
    if section is not None and section.strip():
        req_sections = [s.strip() for s in section.split(",") if s.strip()]
        extracted_blocks: list[str] = []
        for req in req_sections:
            needle = req.casefold()
            block_lines: list[str] = []
            capturing = False
            mode = ""
            for line in lines:
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    if capturing:
                        block_lines.append(line.rstrip())
                    continue
                # TOML [section] or [[section]]
                if stripped.startswith("[") and stripped.endswith("]"):
                    hdr = stripped.strip("[]").strip().casefold()
                    if hdr == needle or hdr.startswith(needle + "."):
                        capturing = True
                        mode = "toml"
                        block_lines.append(line.rstrip())
                        continue
                    elif capturing and mode == "toml":
                        break
                # Top-level YAML/TOML key
                if not line[0].isspace() and ":" in line:
                    key_name = line.split(":", 1)[0].strip().casefold()
                    if key_name == needle:
                        capturing = True
                        mode = "yaml"
                        block_lines.append(line.rstrip())
                        continue
                    elif capturing and mode == "yaml":
                        break
                elif not line[0].isspace() and "=" in line and not stripped.startswith("["):
                    key_name = line.split("=", 1)[0].strip().casefold()
                    if key_name == needle and not capturing:
                        block_lines.append(line.rstrip())
                        break
                if capturing:
                    block_lines.append(line.rstrip())
            if block_lines:
                extracted_blocks.append("\n".join(block_lines).strip())
        if not extracted_blocks:
            return f"ERROR: Sectie '{section}' niet gevonden in '{file_path}'."
        lines = "\n\n".join(extracted_blocks).splitlines()

    out: list[str] = []
    blank_streak = 0
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if not stripped:
            blank_streak += 1
            if blank_streak == 1:
                out.append("")
            continue
        blank_streak = 0
        out.append(line.rstrip())

    while out and out[0] == "":
        out.pop(0)
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


def _compact_sig_args(args: ast.arguments) -> str:
    copied = copy.deepcopy(args)
    for node in ast.walk(copied):
        if isinstance(node, ast.Call):
            func_name = ""
            if isinstance(node.func, ast.Name):
                func_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                func_name = node.func.attr
            if func_name == "Field":
                for kw in node.keywords:
                    if (
                        kw.arg == "description"
                        and isinstance(kw.value, ast.Constant)
                        and isinstance(kw.value.value, str)
                        and len(kw.value.value) > 20
                    ):
                        kw.value = ast.Constant(value=Ellipsis)
    return ast.unparse(copied)


def _format_py_func_sig(node: ast.FunctionDef | ast.AsyncFunctionDef, indent: str = "", include_line_range: bool = True) -> list[str]:
    res: list[str] = []
    start_line = min([node.lineno] + [d.lineno for d in node.decorator_list])
    end_line = node.end_lineno or node.lineno
    for d in node.decorator_list:
        res.append(f"{indent}@{ast.unparse(d)}")
    if include_line_range:
        res.append(f"{indent}# L{start_line}-L{end_line}")
    prefix = "async def " if isinstance(node, ast.AsyncFunctionDef) else "def "
    args_str = _compact_sig_args(node.args)
    ret_str = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    doc = ast.get_docstring(node)
    first_doc = doc.splitlines()[0].strip() if doc and doc.splitlines() else ""
    if include_line_range:
        comment = f"  # {first_doc}" if first_doc else ""
    else:
        comment = f"  # L{start_line}-L{end_line}" + (f": {first_doc}" if first_doc else "")
    res.append(f"{indent}{prefix}{node.name}({args_str}){ret_str}: ...{comment}")
    return res


def _extract_python_code(raw_text: str, section: str | None, file_path: str) -> str:
    lines = raw_text.splitlines()
    try:
        tree = ast.parse(raw_text)
    except SyntaxError:
        return _extract_js_ts_code(raw_text, section, file_path)

    if section is None or not section.strip():
        multiline_str_lines: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                start = getattr(node, "lineno", None)
                end = getattr(node, "end_lineno", None)
                if start and end and end > start:
                    multiline_str_lines.update(range(start + 1, end + 1))

        out: list[str] = []
        blank_streak = 0
        for idx, line in enumerate(lines, start=1):
            if idx in multiline_str_lines:
                blank_streak = 0
                out.append(line)
                continue
            if not line.strip():
                blank_streak += 1
                if blank_streak == 1:
                    out.append("")
                continue
            blank_streak = 0
            out.append(line.rstrip())
        while out and out[0] == "":
            out.pop(0)
        while out and out[-1] == "":
            out.pop()
        return "\n".join(out)

    sec_clean = section.strip()
    if sec_clean.lower() in ("--signatures", "--outline", "signatures", "outline"):
        out_sig: list[str] = []
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                seg = "\n".join(lines[node.lineno - 1 : (node.end_lineno or node.lineno)]).strip()
                out_sig.append(seg)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                seg = "\n".join(lines[node.lineno - 1 : (node.end_lineno or node.lineno)]).strip()
                if "\n" not in seg and len(seg) <= 100:
                    out_sig.append(seg)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out_sig.extend(_format_py_func_sig(node, indent="", include_line_range=True))
            elif isinstance(node, ast.ClassDef):
                start_line = min([node.lineno] + [d.lineno for d in node.decorator_list])
                end_line = node.end_lineno or node.lineno
                for d in node.decorator_list:
                    out_sig.append(f"@{ast.unparse(d)}")
                out_sig.append(f"# L{start_line}-L{end_line}")
                bases_list = [ast.unparse(b) for b in node.bases] + [
                    f"{kw.arg}={ast.unparse(kw.value)}" if kw.arg else f"**{ast.unparse(kw.value)}"
                    for kw in node.keywords
                ]
                bases_str = f"({', '.join(bases_list)})" if bases_list else ""
                out_sig.append(f"class {node.name}{bases_str}:")
                has_items = False
                doc = ast.get_docstring(node)
                if doc and doc.splitlines():
                    out_sig.append(f'    """{doc.splitlines()[0].strip()}"""')
                    has_items = True
                for item in node.body:
                    if isinstance(item, (ast.AnnAssign, ast.Assign)):
                        seg = "\n".join(lines[item.lineno - 1 : (item.end_lineno or item.lineno)]).strip()
                        if "\n" not in seg and len(seg) <= 100:
                            out_sig.append(f"    {seg}")
                            has_items = True
                    elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        out_sig.extend(_format_py_func_sig(item, indent="    ", include_line_range=False))
                        has_items = True
                if not has_items:
                    out_sig.append("    ...")
        return "\n".join(out_sig)

    # Symbol extraction: comma-separated symbol names
    targets = {s.strip() for s in sec_clean.split(",") if s.strip()}
    matched_ranges: list[tuple[int, int]] = []

    def _visit_nodes(nodes: list[ast.stmt], parent_class: str | None = None) -> None:
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                qual_name = f"{parent_class}.{node.name}" if parent_class else node.name
                if node.name in targets or qual_name in targets:
                    start_line = min([node.lineno] + [d.lineno for d in node.decorator_list])
                    end_line = node.end_lineno or node.lineno
                    matched_ranges.append((start_line, end_line))
                    continue
                if isinstance(node, ast.ClassDef):
                    _visit_nodes(node.body, parent_class=node.name)

    _visit_nodes(tree.body)
    if not matched_ranges:
        return f"ERROR: Symbool '{section}' niet gevonden in '{file_path}'."

    blocks = [
        f"# L{start}-L{end}\n" + "\n".join(lines[start - 1 : end])
        for start, end in matched_ranges
    ]
    return "\n\n".join(blocks)


def _extract_js_ts_code(raw_text: str, section: str | None, file_path: str) -> str:
    lines = raw_text.splitlines()
    if section is None or not section.strip():
        out: list[str] = []
        blank_streak = 0
        for line in lines:
            if not line.strip():
                blank_streak += 1
                if blank_streak == 1:
                    out.append("")
                continue
            blank_streak = 0
            out.append(line.rstrip())
        while out and out[0] == "":
            out.pop(0)
        while out and out[-1] == "":
            out.pop()
        return "\n".join(out)

    sec_clean = section.strip()
    if sec_clean.lower() in ("--signatures", "--outline", "signatures", "outline"):
        sig_lines: list[str] = []
        for idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("//") or stripped.startswith("/*") or stripped.startswith("*"):
                continue
            if _JS_TS_SIG_RE.match(line) or _JS_TS_METHOD_RE.match(line):
                clean_sig = line.rstrip()
                if clean_sig.endswith("{"):
                    clean_sig = clean_sig[:-1].rstrip() + " { ... }"
                sig_lines.append(f"{clean_sig}  # L{idx}")
        return "\n".join(sig_lines)

    targets = [s.strip() for s in sec_clean.split(",") if s.strip()]
    blocks: list[str] = []
    for sym in targets:
        esc = re.escape(sym)
        decl_re = re.compile(
            rf"^\s*(?:export\s+(?:default\s+)?)?(?:(?:public|private|protected|static|readonly|async|abstract)\s+)*(?:function\s+{esc}|class\s+{esc}|interface\s+{esc}|type\s+{esc}|enum\s+{esc}|(?:const|let|var)\s+{esc}|{esc}\s*(?:<[^>]*>)?\s*\()\b"
        )
        idx = 0
        while idx < len(lines):
            if decl_re.search(lines[idx]):
                start_idx = idx
                while start_idx > 0 and lines[start_idx - 1].strip().startswith("@"):
                    start_idx -= 1
                brace_depth = 0
                seen_open_brace = False
                end_idx = idx
                for scan_idx in range(idx, len(lines)):
                    scan_line = lines[scan_idx]
                    for ch in scan_line:
                        if ch == "{":
                            brace_depth += 1
                            seen_open_brace = True
                        elif ch == "}":
                            brace_depth -= 1
                    end_idx = scan_idx
                    if seen_open_brace and brace_depth <= 0:
                        break
                    if not seen_open_brace and scan_line.rstrip().endswith(";"):
                        break
                blocks.append(
                    f"# L{start_idx + 1}-L{end_idx + 1}\n"
                    + "\n".join(lines[start_idx : end_idx + 1])
                )
                idx = end_idx + 1
            else:
                idx += 1

    if not blocks:
        return f"ERROR: Symbool '{section}' niet gevonden in '{file_path}'."
    return "\n\n".join(blocks)


def _extract_frontmatter(text: str) -> str | None:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for scan_idx in range(1, len(lines)):
        if lines[scan_idx].strip() in ("---", "..."):
            return "\n".join(lines[: scan_idx + 1])
    return None


def _strip_heavy_plan_sections(text: str) -> tuple[str, str | None]:
    """Automatically omit heavy execution/audit sections from a plan document in default full-file mode (section=None) while keeping compact 2-column Decisions and Scope (Out)."""
    fm = _extract_frontmatter(text)
    if fm is None:
        return text, None
    if not all(
        re.search(rf"^{key}\s*:", fm, re.IGNORECASE | re.MULTILINE)
        for key in ("id", "category", "status")
    ):
        return text, None
    if re.search(r"^category\s*:\s*(?:web_evidence|playbook)\s*$", fm, re.IGNORECASE | re.MULTILINE):
        return text, None

    lines = text.splitlines()
    in_fence = False
    fence_char = ""
    fence_len = 0
    found_plan_headings = 0
    for line in lines:
        if not in_fence:
            fo = _fence_open(line)
            if fo is not None:
                in_fence, fence_char, fence_len = True, fo[0], fo[1]
                continue
        else:
            if _fence_close(line, fence_char, fence_len):
                in_fence, fence_char, fence_len = False, "", 0
            continue
        hm = _HEADING_RE.match(line)
        if hm and len(hm.group(1)) == 2:
            ht = hm.group(2).strip().casefold()
            if any(ht.startswith(pfx) for pfx, _ in _HEAVY_PLAN_SECTION_PREFIXES):
                found_plan_headings += 1

    if found_plan_headings < 2:
        return text, None

    m_title = re.search(r"^title\s*:\s*(.+)$", fm, re.IGNORECASE | re.MULTILINE)
    fm_title = m_title.group(1).strip().casefold() if m_title else ""

    kept_lines: list[str] = []
    omitted_labels: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    active_section: str | None = None
    decisions_buf: list[str] = []
    scope_out_buf: list[str] = []
    in_scope_out = False
    scope_had_in = False

    def _flush_active_section() -> None:
        nonlocal active_section, decisions_buf, scope_out_buf, in_scope_out, scope_had_in
        if active_section == "Decisions":
            if decisions_buf:
                kept_lines.append("## Decisions")
                kept_lines.extend(decisions_buf)
                if "Decisions (Reason)" not in omitted_labels:
                    omitted_labels.append("Decisions (Reason)")
            elif "Decisions" not in omitted_labels:
                omitted_labels.append("Decisions")
            decisions_buf = []
        elif active_section == "Scope":
            while scope_out_buf and not scope_out_buf[-1].strip():
                scope_out_buf.pop()
            if scope_out_buf:
                kept_lines.append("## Scope")
                kept_lines.extend(scope_out_buf)
                if scope_had_in and "Scope (In)" not in omitted_labels:
                    omitted_labels.append("Scope (In)")
            elif "Scope" not in omitted_labels:
                omitted_labels.append("Scope")
            scope_out_buf = []
            in_scope_out = False
            scope_had_in = False
        active_section = None

    for line in lines:
        if not in_fence:
            fo = _fence_open(line)
            if fo is not None:
                in_fence, fence_char, fence_len = True, fo[0], fo[1]
                if active_section is None:
                    kept_lines.append(line)
                continue
        else:
            if _fence_close(line, fence_char, fence_len):
                in_fence, fence_char, fence_len = False, "", 0
                if active_section is None:
                    kept_lines.append(line)
                continue
            if active_section is None:
                kept_lines.append(line)
            continue

        if not in_fence:
            hm = _HEADING_RE.match(line)
            if hm:
                level = len(hm.group(1))
                ht_raw = hm.group(2).strip()
                ht = ht_raw.casefold()
                if level == 1 and fm_title and ht == fm_title:
                    continue
                if level <= 2:
                    _flush_active_section()
                    matched_label = next(
                        (label for pfx, label in _HEAVY_PLAN_SECTION_PREFIXES if level == 2 and ht.startswith(pfx)),
                        None,
                    )
                    if matched_label is not None:
                        active_section = matched_label
                        if matched_label not in ("Decisions", "Scope") and matched_label not in omitted_labels:
                            omitted_labels.append(matched_label)
                        continue

        if active_section is None:
            if not in_fence and line.lstrip().startswith("Visie uit `docs/index.md`:"):
                continue
            kept_lines.append(line)
        elif active_section == "Decisions" and not in_fence:
            if _is_md_table_line(line):
                cells = _split_md_table_cells(line)
                if len(cells) >= 3:
                    if _is_md_table_sep_row(cells):
                        decisions_buf.append("| --- | --- |")
                    else:
                        c0, c1 = cells[0], cells[1]
                        m_bold = re.match(r"^(\*\*[^*]+\*\*)", c1)
                        if m_bold and len(c1) > 85:
                            c1 = m_bold.group(1)
                        if len(c1) > 65:
                            c1 = re.sub(r"\s*\([^)]+\)", "", c1)
                        if len(c0) > 65:
                            c0 = re.sub(r"\s*\([^)]+\)", "", c0)
                            if len(c0) > 65 and ":" in c0:
                                c0 = c0.split(":", 1)[0]
                        decisions_buf.append(f"| {c0} | {c1} |")
                else:
                    decisions_buf.append(line)
            else:
                s = line.strip()
                if s.startswith(("- ", "* ")) or re.match(r"^\d+\.\s", s):
                    decisions_buf.append(line.rstrip())
        elif active_section == "Scope" and not in_fence:
            if re.match(r"^\s{0,1}[-*]\s+", line):
                if re.match(r"^\s{0,1}[-*]\s+(?:\*\*Out\b|Out\b)", line, re.IGNORECASE):
                    in_scope_out = True
                    scope_out_buf.append(line.rstrip())
                else:
                    in_scope_out = False
                    scope_had_in = True
            elif in_scope_out:
                if not line.strip() or line.startswith(("  ", "\t")):
                    scope_out_buf.append(line.rstrip())
                else:
                    in_scope_out = False
                    scope_had_in = True
            elif line.strip():
                scope_had_in = True

    _flush_active_section()

    if not omitted_labels:
        return text, None

    notice = (
        '<!-- Omitted plan sections (use section="Scope,Approach,Acceptance criteria" '
        f'or section="--all" to load): {", ".join(omitted_labels)} -->'
    )
    return "\n".join(kept_lines), notice


def _extract_markdown_headings(text: str) -> str | None:
    lines = text.splitlines()
    in_fence = False
    fence_char = ""
    fence_len = 0
    headings: list[str] = []
    for idx, line in enumerate(lines, start=1):
        if not in_fence:
            fo = _fence_open(line)
            if fo is not None:
                in_fence, fence_char, fence_len = True, fo[0], fo[1]
                continue
        else:
            if _fence_close(line, fence_char, fence_len):
                in_fence, fence_char, fence_len = False, "", 0
            continue
        if _HEADING_RE.match(line):
            headings.append(f"L{idx}: {line.strip()}")
    return "\n".join(headings) if headings else None


def _extract_markdown_section_range(
    lines: list[str], section_query: str
) -> tuple[int, int] | None:
    """Find (start_line_idx, end_line_idx) of a Markdown heading block outside code fences.

    Prioritizes an exact case-insensitive heading match or prefix match before ':'/'('
    over a generic substring match.
    """
    needle = section_query.strip().casefold()
    if not needle:
        return None

    in_fence = False
    fence_char = ""
    fence_len = 0
    headings: list[tuple[int, int, str]] = []

    for idx, line in enumerate(lines):
        if not in_fence:
            fo = _fence_open(line)
            if fo is not None:
                in_fence, fence_char, fence_len = True, fo[0], fo[1]
                continue
        else:
            if _fence_close(line, fence_char, fence_len):
                in_fence, fence_char, fence_len = False, "", 0
            continue

        heading_match = _HEADING_RE.match(line)
        if not heading_match:
            continue

        level = len(heading_match.group(1))
        heading_text = heading_match.group(2).strip()
        headings.append((idx, level, heading_text))

    if not headings:
        return None

    # Prefer section headings (H2..H6) over the top-level document title (H1) within each match tier
    ordered_positions = [
        i for i, (_, lvl, _) in enumerate(headings) if lvl >= 2
    ] + [i for i, (_, lvl, _) in enumerate(headings) if lvl == 1]

    match_pos: int | None = None
    # Pass 1: exact case-insensitive match
    for pos in ordered_positions:
        _, _, h_text = headings[pos]
        if h_text.casefold() == needle:
            match_pos = pos
            break

    # Pass 2: prefix match before ':' or '('
    if match_pos is None:
        for pos in ordered_positions:
            _, _, h_text = headings[pos]
            prefix = re.split(r"\s*[:(]", h_text.casefold(), maxsplit=1)[0].strip()
            if prefix and prefix == needle:
                match_pos = pos
                break

    # Pass 3: substring fallback
    if match_pos is None:
        for pos in ordered_positions:
            _, _, h_text = headings[pos]
            if needle in h_text.casefold():
                match_pos = pos
                break

    if match_pos is None:
        return None

    start_idx, target_level, _ = headings[match_pos]
    for next_idx, next_level, _ in headings[match_pos + 1 :]:
        if next_level <= target_level:
            return (start_idx, next_idx)
    return (start_idx, len(lines))


def _merge_section_ranges(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Deduplicate and merge overlapping or contained (start_idx, end_idx) ranges in order of first appearance."""
    merged: list[tuple[int, int]] = []
    for s, e in ranges:
        overlap_idx: int | None = None
        for idx, (es, ee) in enumerate(merged):
            if s < ee and e > es:
                overlap_idx = idx
                break
        if overlap_idx is None:
            merged.append((s, e))
        else:
            es, ee = merged[overlap_idx]
            ns, ne = min(es, s), max(ee, e)
            merged[overlap_idx] = (ns, ne)
            # Collapse any subsequent ranges that now overlap with merged[overlap_idx]
            k = overlap_idx + 1
            while k < len(merged):
                ks, ke = merged[k]
                if ns < ke and ne > ks:
                    ns, ne = min(ns, ks), max(ne, ke)
                    merged[overlap_idx] = (ns, ne)
                    merged.pop(k)
                else:
                    k += 1
    return merged


def _extract_markdown_section(text: str, section_query: str) -> str | None:
    """Extract a Markdown heading block by exact/prefix priority or case-insensitive substring match outside code fences."""
    lines = text.splitlines()
    rng = _extract_markdown_section_range(lines, section_query)
    if rng is None:
        return None
    return "\n".join(lines[rng[0] : rng[1]])


def _split_md_table_cells(line: str) -> list[str]:
    stripped = line.strip()
    inner = stripped[1:-1]
    return [c.strip() for c in _UNESCAPED_PIPE_RE.split(inner)]


def _is_md_table_line(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("|") and stripped.endswith("|") and len(stripped) >= 2


def _is_md_table_sep_row(cells: list[str]) -> bool:
    return bool(cells) and all(bool(_TABLE_SEP_CELL_RE.match(c)) for c in cells)


def _compact_table_line(line: str) -> str:
    if not _is_md_table_line(line):
        return line.rstrip()

    raw_cells = _split_md_table_cells(line)
    compacted_cells: list[str] = []
    for c in raw_cells:
        sep_match = _TABLE_SEP_CELL_RE.match(c)
        if sep_match:
            c = f"{sep_match.group(1)}-{sep_match.group(2)}"
        compacted_cells.append(c)
    return "|" + "|".join(compacted_cells) + "|"


_SLASH_ID_TERM_RE = re.compile(r"[A-Za-z0-9_]+/\d{2,}")


def _extract_filter_terms(filter_query: str | None) -> list[str]:
    if not filter_query or not filter_query.strip():
        return []
    terms: list[str] = []
    seen: set[str] = set()

    def _add(tok: str) -> None:
        low = tok.lower()
        if low and low not in seen:
            seen.add(low)
            terms.append(low)

    pos = 0
    for m in _SLASH_ID_TERM_RE.finditer(filter_query):
        for t in re.split(r"\W+", filter_query[pos : m.start()]):
            if len(t) >= 2:
                _add(t)
        _add(m.group(0))
        pos = m.end()
    for t in re.split(r"\W+", filter_query[pos:]):
        if len(t) >= 2:
            _add(t)
    if not terms:
        terms = [filter_query.strip().lower()]
    return terms


def _format_table_block(
    table_lines: list[str],
    convert_to_dsv: bool,
    compact_tags: bool | str = False,
    filter_query: str | None = None,
) -> list[str]:
    if convert_to_dsv and len(table_lines) >= 3:
        header_cells = _split_md_table_cells(table_lines[0])
        sep_cells = _split_md_table_cells(table_lines[1])
        if _is_md_table_sep_row(sep_cells) and (len(table_lines) >= 4 or (compact_tags and len(header_cells) >= 4)):
            dsv_lines = ["#schema:" + "|".join(header_cells)]
            tag_cols = {
                i
                for i, h in enumerate(header_cells)
                if h.strip().lower() in ("tags", "keywords")
            }
            is_doc_index = [h.strip().lower() for h in header_cells[:3]] == ["id", "status", "title"]
            filter_terms = _extract_filter_terms(filter_query)
            data_rows = table_lines[2:]
            total_rows = len(data_rows)
            parsed_rows: list[tuple[list[str], bool]] = []
            for row_line in data_rows:
                cells = _split_md_table_cells(row_line)
                raw_row_lower = row_line.lower()
                if compact_tags:
                    if compact_tags == "section" and is_doc_index and cells and re.match(r"^[a-z_]+/\d+-", cells[0]):
                        cells[0] = _link_ident(cells[0])
                    if tag_cols:
                        for col_idx in tag_cols:
                            if col_idx < len(cells):
                                cells[col_idx] = cells[col_idx].replace(", ", ",")
                is_match = False
                if filter_terms and len(header_cells) >= 4:
                    haystack = raw_row_lower + " " + " ".join(cells).lower()
                    is_match = any(term in haystack for term in filter_terms)
                parsed_rows.append((cells, is_match))

            if filter_terms and len(header_cells) >= 4:
                matched_count = sum(1 for _, m in parsed_rows if m)
                omit_non_matching_done = (
                    is_doc_index and compact_tags == "section" and total_rows > 60 and matched_count > 0
                )
                omitted = 0
                for cells, is_match in parsed_rows:
                    if omit_non_matching_done and not is_match:
                        status = cells[1].strip().lower() if len(cells) > 1 else ""
                        if status in ("done", "superseded"):
                            omitted += 1
                            continue
                    elif not is_match:
                        cells = cells[:3]
                    dsv_lines.append("|".join(cells))
                if omitted:
                    dsv_lines.append(
                        f"# ... ({omitted} non-matching done/superseded rows omitted by filter_query)"
                    )
                return dsv_lines

            out_rows: list[tuple[list[str], bool]] = []
            omitted_old = 0
            for row_idx, (cells, _) in enumerate(parsed_rows):
                stripped_tags = False
                if (
                    not filter_terms
                    and is_doc_index
                    and compact_tags == "section"
                    and total_rows > 18
                    and len(cells) > 1
                    and cells[1].strip().lower() in ("done", "superseded")
                ):
                    if total_rows > 90:
                        if not cells[0].startswith("playbook/"):
                            if row_idx < total_rows - 47:
                                omitted_old += 1
                                continue
                            if row_idx < total_rows - 12:
                                cells = cells[:3]
                            elif tag_cols:
                                cells = [c for idx_c, c in enumerate(cells) if idx_c not in tag_cols]
                                stripped_tags = True
                        elif tag_cols:
                            cells = [c for idx_c, c in enumerate(cells) if idx_c not in tag_cols]
                            stripped_tags = True
                    elif total_rows > 75:
                        if row_idx < total_rows - 6 and not cells[0].startswith("playbook/"):
                            cells = cells[:3]
                        elif tag_cols:
                            cells = [c for idx_c, c in enumerate(cells) if idx_c not in tag_cols]
                            stripped_tags = True
                    elif (
                        total_rows > 45
                        and row_idx < total_rows - 16
                        and not cells[0].startswith(("web_evidence/", "playbook/"))
                    ):
                        cells = cells[:3]
                    elif tag_cols:
                        cells = [c for idx_c, c in enumerate(cells) if idx_c not in tag_cols]
                        stripped_tags = True
                out_rows.append((cells, stripped_tags))
            gt3_rows = [(c, st) for c, st in out_rows if len(c) > 3]
            if (
                not filter_terms
                and is_doc_index
                and compact_tags == "section"
                and total_rows > 18
                and tag_cols
                and gt3_rows
                and all(st for _, st in gt3_rows)
            ):
                dsv_lines[0] = "#schema:" + "|".join(
                    h for idx_h, h in enumerate(header_cells) if idx_h not in tag_cols
                )
            dsv_lines.extend("|".join(c) for c, _ in out_rows)
            if omitted_old:
                dsv_lines.append(
                    f"# ... ({omitted_old} older done/superseded rows omitted; pass filter_query= to search)"
                )
            return dsv_lines
    return [_compact_table_line(tl) for tl in table_lines]


def _compact_markdown_or_text(
    text: str,
    compact_tables: bool = True,
    strip_html_comments: bool = True,
    section_mode: bool = False,
    filter_query: str | None = None,
) -> str:
    """Compact blank lines and Markdown tables while preserving frontmatter and code fences verbatim."""
    lines = text.splitlines()
    if not lines:
        return ""

    out: list[str] = []
    idx = 0

    # Preserve YAML frontmatter at top of file verbatim
    if lines[0].strip() == "---":
        end_fm: int | None = None
        for scan_idx in range(1, len(lines)):
            if lines[scan_idx].strip() in ("---", "..."):
                end_fm = scan_idx
                break
        if end_fm is not None:
            out.extend(lines[: end_fm + 1])
            idx = end_fm + 1

    in_fence = False
    fence_char = ""
    fence_len = 0
    blank_streak = 0
    table_buffer: list[str] = []
    filter_terms = _extract_filter_terms(filter_query)
    active_dsv_cols = 0

    def _flush_table_buffer() -> None:
        nonlocal table_buffer
        if table_buffer:
            out.extend(
                _format_table_block(
                    table_buffer,
                    convert_to_dsv=compact_tables,
                    compact_tags="section" if section_mode else strip_html_comments,
                    filter_query=filter_query,
                )
            )
            table_buffer = []

    for line in lines[idx:]:
        if not in_fence:
            fo = _fence_open(line)
            if fo is not None:
                _flush_table_buffer()
                active_dsv_cols = 0
                in_fence, fence_char, fence_len = True, fo[0], fo[1]
                blank_streak = 0
                out.append(line)
                continue
        else:
            if _fence_close(line, fence_char, fence_len):
                in_fence, fence_char, fence_len = False, "", 0
            blank_streak = 0
            out.append(line)
            continue

        stripped_line = line.strip()
        if (
            strip_html_comments
            and stripped_line.startswith("<!--")
            and stripped_line.endswith("-->")
            and "-->" not in stripped_line[4:-3]
        ):
            continue

        if section_mode and stripped_line == "---":
            continue

        if not stripped_line:
            _flush_table_buffer()
            active_dsv_cols = 0
            if section_mode:
                continue
            blank_streak += 1
            if blank_streak == 1:
                out.append("")
            continue

        blank_streak = 0
        line = _compact_md_links(line)
        if strip_html_comments and stripped_line.startswith("[") and stripped_line.endswith("]") and ", " in line:
            line = line.replace(", ", ",")
        if _is_md_table_line(line):
            active_dsv_cols = 0
            table_buffer.append(line)
        else:
            _flush_table_buffer()
            if stripped_line.startswith("#schema:"):
                active_dsv_cols = len(_UNESCAPED_PIPE_RE.split(stripped_line[8:]))
            elif stripped_line.startswith("#"):
                active_dsv_cols = 0
            elif active_dsv_cols >= 4 and filter_terms and "|" in line:
                parts = _UNESCAPED_PIPE_RE.split(line.rstrip())
                if len(parts) >= 4 and not any(t in line.lower() for t in filter_terms):
                    line = "|".join(parts[:3])
            if (
                strip_html_comments
                and out
                and out[-1] == ""
                and (
                    _HEADING_RE.match(line)
                    or (
                        section_mode
                        and stripped_line.startswith(("**", "- ", "1. ", "#schema:"))
                    )
                )
            ):
                out.pop()
            out.append(line.rstrip())

    _flush_table_buffer()

    while out and out[0] == "":
        out.pop(0)
    while out and out[-1] == "":
        out.pop()

    return "\n".join(out)


_MD_LINK_RE = re.compile(r"\[([^\[\]]+)\]\(([^()\s]+)\)")
_MD_BARE_PATH_RE = re.compile(r"[A-Za-z0-9_]+(?:/[A-Za-z0-9_.-]+)+\.md")
_MD_BARE_PATH_REVERSE_RE = re.compile(
    r"(?<![\[(\w/.-])[A-Za-z0-9_]+(?:/[A-Za-z0-9_.-]+)+\.md(?![\])\w])"
)


def _link_ident(path: str) -> str:
    """Return the short identifier of a doc path: 'bugs/01-x.md' -> 'bugs/01'."""
    head, _, tail = path.rpartition("/")
    cut = len(tail)
    for ch in "-.":
        pos = tail.find(ch)
        if pos != -1 and pos < cut:
            cut = pos
    return head + "/" + tail[:cut]


def _compact_md_links(line: str) -> str:
    """Replace '[ident(Y)](Y)' by 'Y' for relative .md paths only (exactly reversible)."""
    if "](" not in line or _MD_BARE_PATH_REVERSE_RE.search(line):
        # A bare path already present would be re-linked by the reverse step: skip the line.
        return line

    out: list[str] = []
    pos = 0
    for m in _MD_LINK_RE.finditer(line):
        label, target = m.group(1), m.group(2)
        out.append(line[pos : m.start()])
        before = "".join(out)[-1:]
        after = line[m.end() : m.end() + 1]
        if (
            "/" in target
            and target.endswith(".md")
            and not target.lower().startswith(("http://", "https://"))
            and label == _link_ident(target)
            # Reversibility guards: the bare path must be re-detectable by the reverse regex.
            and _MD_BARE_PATH_RE.fullmatch(target)
            and not (before and re.match(r"[\[(\w/.-]", before))
            and not (after and re.match(r"[\])\w]", after))
        ):
            out.append(target)
        else:
            out.append(m.group(0))
        pos = m.end()
    out.append(line[pos:])
    return "".join(out)



_SKILL_TREE_L0_REL = Path("docs-first-planner/references/tree/l0-kernel-invariants.md")
_SKILL_TREE_NODES: dict[str, tuple[str, str, str]] = {
    "fp/intake": (
        "docs-first-planner/references/tree/l1-intake-and-tree.md",
        "l0",
        "Phases 0-1.5 Intent, Dual-Anchor, L0..L6",
    ),
    "fp/dimensions": (
        "docs-first-planner/references/tree/l1-architect-dimensions.md",
        "l0",
        "Step 0D, D1-D7, 8-part analysis, Gate A/B",
    ),
    "fp/grill": (
        "docs-first-planner/references/tree/l1-grill-and-verification.md",
        "l0",
        "Phases 2.5-3.5 Route A/B/C, Grill, Verify",
    ),
    "fp/gates": (
        "docs-first-planner/references/tree/l1-plan-and-gates.md",
        "l0",
        "Phase 4 Plan check, Gates 8-10, Triple Oracle",
    ),
    "fp/execute": (
        "docs-first-planner/references/tree/l1-execution-handoff.md",
        "l0",
        "Phases 8-11 Model Tiering, Waves, Blind Judge",
    ),
    "planner/core": (
        "docs-first-planner/SKILL.md",
        "l0",
        "Docs-first-planner router Phases 0-5",
    ),
    "planner/skill-compiler": (
        "docs-first-planner/references/tree/l1-skill-compiler.md",
        "l0",
        "Phase 0.5/1 Rule-of-3 skill compiler, security_gate, audit-skills",
    ),
    "planner/persist": (
        "docs-first-planner/references/tree/persist-phase5.md",
        "l0",
        "Phase 5 Persist, Status, index, Regression",
    ),
    "visual/tree": (
        "docs-first-planner/references/tree/visual-tree.md",
        "l0",
        "Visual_Deliverable hub, L0..L6 & Reference reuse",
    ),
    "visual/gate": (
        "docs-first-planner/references/tree/visual-vision-gate.md",
        "l0",
        "Blueprint, 3-Pass Assembly, PNG Gate, V1..V4",
    ),
    "evidence/self-learning": (
        "docs-first-planner/references/self-learning-evidence.md",
        "l0",
        "Path C v2, Playbooks, Claim-Support Judge",
    ),
    "execution/shared": (
        "docs-first-planner/references/shared-execution-rules.md",
        "l0",
        "Shared search, delegation, batching, safety",
    ),
    "audit/brief": (
        "docs-first-planner/references/audit-brief.md",
        "l0",
        "Phase 2 P1-P10 forensic audit brief",
    ),
    "audit/principles": (
        "forensic-audit/references/tree/l1-audit-principles.md",
        "l0",
        "Principles 1-7, ASR, P1-P10 selection, 7-step fix",
    ),
    "audit/loop": (
        "forensic-audit/references/tree/l1-audit-loop.md",
        "l0",
        "Phase 2 Steps 1-5, Step 2B, Statuses",
    ),
    "audit/report": (
        "forensic-audit/references/tree/l1-audit-reporting.md",
        "l0",
        "Verdict rules, Compact & Full audit reports",
    ),
    "sec/scope": (
        "forensic-security-audit/references/tree/l1-sec-scope.md",
        "l0",
        "Security P1-8, Phase 0-1, 15 Categories, T1..T10",
    ),
    "sec/loop": (
        "forensic-security-audit/references/tree/l1-sec-loop.md",
        "l0",
        "Phase 3 loop, Phase 4 fixes, 2-Wave, Planner mode",
    ),
    "sec/report": (
        "forensic-security-audit/references/tree/l1-sec-reporting.md",
        "l0",
        "Phase 5 Attribution, Verdict, Compact/Full",
    ),
    "site/crawl": (
        "forensic-site-audit/references/tree/l1-site-crawl.md",
        "l0",
        "Constraints 1-8, Phase 0 Crawl, P1-P10, Steps 1-2",
    ),
    "site/loop": (
        "forensic-site-audit/references/tree/l1-site-loop.md",
        "l0",
        "Phase 2 Steps 3-5, Visual Oracle, 7-step fix",
    ),
    "site/handover": (
        "forensic-site-audit/references/tree/l1-site-handover.md",
        "l0",
        "Phase 3 RED-GREEN, Phase 4 Handover, Context",
    ),
}


def _safe_resolve_dir(cand: Path) -> Path | None:
    """Resolve directory only if both candidate and resolved path chains contain no symlinks/junctions."""
    if not _path_chain_safe(cand):
        return None
    try:
        res = cand.resolve()
    except OSError:
        return None
    return res if _path_chain_safe(res) else None


def _check_raw_roots_safe(v_root: str | None, label: str) -> str | None:
    """Fail closed if any unresolved workspace root contains a symlink or NTFS junction."""
    if not (v_root and v_root.strip()):
        return None
    for raw_root in _parse_roots_raw(v_root):
        if not _path_chain_safe(raw_root):
            return f"ERROR: Kan '{label}' niet lezen: unsafe symlink or reparse point in path"
    return None


def _is_virtual_or_protected_tree(path: Path) -> bool:
    """Return True when path targets domain-skills/, l0-kernel-invariants.md, library/, or skills/."""
    return _is_domain_or_l0_path(path) or any(p.lower() in ("library", "skills") for p in path.parts)


def _touches_protected_target(
    v_file_path: str,
    v_root: str | None,
    targets: list[tuple[Path, Path]],
) -> bool:
    return (
        _is_virtual_or_protected_tree(Path(v_file_path))
        or any(_is_virtual_or_protected_tree(r) or _is_virtual_or_protected_tree(t) for r, t in targets)
        or any(_is_virtual_or_protected_tree(rr) for rr in _parse_roots_raw(v_root))
    )


def _assert_no_root_junctions(
    v_root: str | None,
    subdir: str,
    rel_checks: tuple[Path | str, ...] = (),
) -> str | None:
    """Fail closed if an explicit workspace_root contains a junction/symlink at root, subdir, or any checked prefix."""
    if not (v_root and v_root.strip()):
        return None
    for raw_root in _parse_roots_raw(v_root):
        if not _path_chain_safe(raw_root):
            return f"ERROR: Kan map '{subdir}' niet lezen: unsafe symlink or reparse point in path"
        cand_dirs = [raw_root / subdir]
        if raw_root.name.lower() == subdir.lower():
            cand_dirs.append(raw_root)
        for d in cand_dirs:
            if d.exists() or _is_reparse_or_symlink(d):
                if not _path_chain_safe(d):
                    return f"ERROR: Kan map '{subdir}' niet lezen: unsafe symlink or reparse point in path"
                for rel in rel_checks:
                    cur = d
                    for part in Path(rel).parts:
                        cur = cur / part
                        if (cur.exists() or _is_reparse_or_symlink(cur)) and not _path_chain_safe(cur):
                            return f"ERROR: Kan bestand '{Path(rel).name}' niet lezen: unsafe symlink or reparse point in path"
    return None


def _find_skills_root(workspace_root: str | None) -> Path | None:
    """Locate skills/ root containing docs-first-planner/references/tree/."""
    candidates: list[Path] = []
    for root in _parse_roots(workspace_root):
        candidates.append(root / "skills")
        if root.name.lower() == "skills":
            candidates.append(root)
    if not (workspace_root and workspace_root.strip()):
        cur = Path.cwd().resolve()
        for _ in range(6):
            candidates.append(cur / "skills")
            if cur.parent == cur:
                break
            cur = cur.parent
    repo_guess = Path(__file__).resolve().parents[2] / "skills"
    candidates.append(repo_guess)
    candidates.append(Path.home() / ".gemini" / "config" / "skills")

    seen: set[Path] = set()
    for cand in candidates:
        res = _safe_resolve_dir(cand)
        if res is None or res in seen:
            continue
        seen.add(res)
        l0 = res / _SKILL_TREE_L0_REL
        if l0.is_file() and _path_chain_safe(l0):
            return res
    return None


def _render_skill_tree_manifest() -> str:
    lines = [
        "# Skill-Tree Manifest (L0 -> L1/L2)",
        'Use compress_context(file_path="skill:<node>") to load L0 kernel + target leaf (<=10 KB).',
        "#schema:node|parent|trigger",
    ]
    for node_id, (_, parent, trigger) in _SKILL_TREE_NODES.items():
        lines.append(f"skill:{node_id}|{parent}|{trigger}")
    return "\n".join(lines)


def _trim_utf8_lines(text: str, cap: int, marker: str = "\n... [truncated; pass section= or filter_query=]") -> str:
    if len(text.encode("utf-8")) <= cap:
        return text
    avail = max(80, cap - len(marker.encode("utf-8")))
    kept: list[str] = []
    used = 0
    for ln in text.splitlines():
        b = len(ln.encode("utf-8")) + (1 if kept else 0)
        if used + b > avail:
            break
        kept.append(ln)
        used += b
    body = "\n".join(kept) if kept else text.encode("utf-8")[:avail].decode("utf-8", errors="ignore")
    return body + marker


def _parse_no_l0_section(v_section: str | None) -> tuple[bool, str]:
    raw_sec = (v_section or "").strip()
    if not raw_sec:
        return False, ""
    parts = [p.strip() for p in raw_sec.split(",") if p.strip()]
    kept = [p for p in parts if p.lower() != "--no-l0"]
    return len(kept) != len(parts), ",".join(kept)


def _extract_md_leaf(
    leaf_raw: str, v_section: str | None, label: str, v_dsv: bool, v_filter: str | None,
) -> tuple[bool, str | None, str]:
    """Shared Markdown leaf extractor for skill: and library: nodes."""
    no_l0, raw_sec = _parse_no_l0_section(v_section)
    if raw_sec and raw_sec.lower() not in ("--all", "all"):
        if raw_sec.lower() in ("--headings", "headings"):
            return no_l0, None, _extract_markdown_headings(leaf_raw) or ""
        if raw_sec.lower() in ("--frontmatter", "frontmatter"):
            fm = _extract_frontmatter(leaf_raw)
            return (no_l0, f"ERROR: Geen frontmatter gevonden in '{label}'.", "") if fm is None else (no_l0, None, fm)
        lines = leaf_raw.splitlines()
        queries = [q.strip() for q in raw_sec.split(",") if q.strip()]
        raw_ranges: list[tuple[int, int]] = []
        full_rng = _extract_markdown_section_range(lines, raw_sec) if len(queries) > 1 else None
        if full_rng is not None and all((_extract_markdown_section_range(lines, q) in (None, full_rng)) for q in queries):
            raw_ranges.append(full_rng)
        else:
            for q in queries:
                rng = _extract_markdown_section_range(lines, q)
                if rng is not None:
                    raw_ranges.append(rng)
            if not raw_ranges and full_rng is not None:
                raw_ranges.append(full_rng)
        merged = _merge_section_ranges(raw_ranges)
        if not merged:
            return no_l0, f"ERROR: Sectie '{v_section}' niet gevonden in '{label}'.", ""
        extracted = "\n".join("\n".join(lines[s:e]) for s, e in merged)
        return no_l0, None, _compact_markdown_or_text(
            extracted, compact_tables=v_dsv, strip_html_comments=True, section_mode=True, filter_query=v_filter,
        )
    return no_l0, None, _compact_markdown_or_text(
        leaf_raw, compact_tables=v_dsv, strip_html_comments=True, section_mode=False, filter_query=v_filter,
    )


def _resolve_skill_tree_target(
    v_file_path: str,
    v_section: str | None,
    v_dsv: bool,
    v_root: str | None,
    v_filter: str | None,
) -> tuple[str, bool, Path | None] | None:
    """Resolve virtual skill-tree / skill:<node> paths with mandatory L0 ancestor bundling."""
    cleaned = v_file_path.strip()
    low = cleaned.lower()
    if low == "skill-tree":
        return _render_skill_tree_manifest(), False, None
    if not low.startswith("skill:"):
        return None
    node_id = low[6:].strip()
    if node_id not in _SKILL_TREE_NODES:
        hint_ids = ", ".join(f"skill:{k}" for k in _SKILL_TREE_NODES)
        return (
            f"ERROR: Unknown skill-tree node '{cleaned}'. Available nodes: {hint_ids}\n\n"
            + _render_skill_tree_manifest(),
            False,
            None,
        )
    rel_leaf, _, _ = _SKILL_TREE_NODES[node_id]
    j_err = _assert_no_root_junctions(v_root, "skills", (rel_leaf, _SKILL_TREE_L0_REL))
    if j_err:
        return j_err, False, None
    skills_root = _find_skills_root(v_root)
    if skills_root is None:
        return (
            f"ERROR: Skill-tree root not found for '{cleaned}' "
            "(expected skills/docs-first-planner/references/tree/l0-kernel-invariants.md).",
            False,
            None,
        )
    leaf_file = skills_root / rel_leaf
    if _is_reparse_or_symlink(leaf_file):
        return f"ERROR: Kan bestand '{rel_leaf}' niet lezen: unsafe symlink or reparse point in path", False, None
    if not leaf_file.is_file():
        return f"ERROR: Skill-tree leaf file missing for '{cleaned}': '{rel_leaf}'.", False, None

    leaf_raw, leaf_err = _read_confined_file(leaf_file, skills_root, rel_leaf)
    if leaf_raw is None:
        return leaf_err or f"ERROR: Cannot read skill leaf '{rel_leaf}'.", False, None
    no_l0, err, leaf_comp = _extract_md_leaf(leaf_raw, v_section, cleaned, v_dsv, v_filter)
    if err is not None:
        return err, False, None

    if no_l0:
        leaf_hdr = f"# === skill:{node_id} ===\n"
        return f"{leaf_hdr}{_trim_utf8_lines(leaf_comp, max(256, _DIR_MAX_BYTES - len(leaf_hdr.encode('utf-8'))))}", False, None

    l0_raw, l0_err = _read_screened_l0(skills_root)
    if l0_raw is None:
        return l0_err or "ERROR: Cannot read L0 invariants.", False, None
    l0_comp = _compact_markdown_or_text(
        l0_raw,
        compact_tables=v_dsv, strip_html_comments=True, section_mode=False, filter_query=None,
    )
    l0_hdr = f"# === L0 Kernel Invariants (mandatory ancestor) ===\n{l0_comp}\n\n# === skill:{node_id} ===\n"
    return f"{l0_hdr}{_trim_utf8_lines(leaf_comp, max(256, _DIR_MAX_BYTES - len(l0_hdr.encode('utf-8'))))}", False, None


_LIBRARY_CATEGORY_ORDER = ("visual", "security", "browser", "office-docs", "ai-ml", "infra-db-ops")
_LIBRARY_CAT_MAX_BYTES = 3500
_LIBRARY_INDEX_MAX_BYTES = 1200


def _resolve_library_target(
    v_file_path: str, v_section: str | None, v_dsv: bool, v_root: str | None, v_filter: str | None,
) -> tuple[str, bool, Path | None] | None:
    """Resolve library-tree and library:<cat|cat/skill|skill|search|upgrade> targets."""
    cleaned = v_file_path.strip()
    low = cleaned.lower()
    if low != "library-tree" and not low.startswith("library:"):
        return None

    def _find_lib_root() -> Path | None:
        cands: list[Path] = []
        for root in _parse_roots(v_root):
            cands.append(root / "library")
            if root.name.lower() == "library":
                cands.append(root)
        if not (v_root and v_root.strip()):
            cur = Path.cwd().resolve()
            for _ in range(6):
                cands.append(cur / "library")
                if cur.parent == cur:
                    break
                cur = cur.parent
        cands.extend([Path(__file__).resolve().parents[2] / "library", Path.home() / ".gemini" / "config" / "library"])
        seen: set[Path] = set()
        for c in cands:
            res = _safe_resolve_dir(c)
            if res is None or res in seen:
                continue
            seen.add(res)
            idx_f, reg_f = res / "index.md", res / "registry.yaml"
            if idx_f.is_file() and reg_f.is_file() and _path_chain_safe(idx_f) and _path_chain_safe(reg_f):
                return res
        return None

    def _bundle_l0(body_text: str, no_l0: bool) -> str:
        if not no_l0:
            l0_j = _assert_no_root_junctions(v_root, "skills", (_SKILL_TREE_L0_REL,))
            if l0_j:
                return l0_j
            sroot = _find_skills_root(v_root)
            if sroot is not None and (sroot / _SKILL_TREE_L0_REL).is_file():
                l0_raw, l0_err = _read_screened_l0(sroot)
                if l0_raw is None:
                    return l0_err or "ERROR: Cannot read L0 invariants."
                l0_comp = _compact_markdown_or_text(
                    l0_raw,
                    compact_tables=v_dsv, strip_html_comments=True, section_mode=False, filter_query=None,
                )
                l0_hdr = f"# === L0 Kernel Invariants (mandatory ancestor) ===\n{l0_comp}\n\n"
                return l0_hdr + _trim_utf8_lines(body_text, max(256, _DIR_MAX_BYTES - len(l0_hdr.encode("utf-8"))))
        return _trim_utf8_lines(body_text, _DIR_MAX_BYTES)

    class _LibReadErr(RuntimeError):
        pass

    def _lib_read(path: Path) -> str:
        txt, err = _read_confined_file(path, lib_root, path.name)
        if txt is None:
            raise _LibReadErr(err or f"ERROR: Kan bestand '{path.name}' niet lezen.")
        return txt

    def _load_catalog(lib_root: Path) -> tuple[list[str], dict[str, list[str]], dict[str, dict[str, str]]]:
        dir_cats: list[str] = []
        for d in sorted(lib_root.iterdir()):
            if d.name.startswith("."):
                continue
            if _is_reparse_or_symlink(d):
                raise _LibReadErr(f"ERROR: Kan map '{d.name}' niet lezen: unsafe symlink or reparse point in path")
            if not d.is_dir():
                continue
            if _is_reparse_or_symlink(d / "index.md"):
                raise _LibReadErr("ERROR: Kan bestand 'index.md' niet lezen: unsafe symlink or reparse point in path")
            if (d / "index.md").is_file():
                dir_cats.append(d.name)
        order_idx = {c: i for i, c in enumerate(_LIBRARY_CATEGORY_ORDER)}
        categories = sorted(dir_cats, key=lambda c: (order_idx.get(c, 999), c))
        reg_meta: dict[str, dict[str, str]] = {}
        in_skills, cur_row = False, None
        for raw in _lib_read(lib_root / "registry.yaml").splitlines():
            st = raw.strip()
            if not st or st.startswith("#"):
                continue
            ind = len(raw) - len(raw.lstrip(" "))
            if ind == 0:
                in_skills, cur_row = st.startswith("skills:"), None
            elif in_skills and ind == 2 and st.startswith("- "):
                cur_row = {}
                if ":" in st[2:]:
                    k, _, v = st[2:].strip().partition(":")
                    cur_row[k.strip()] = v.strip().strip("'\"")
                    if k.strip() == "id":
                        reg_meta[cur_row["id"].lower()] = cur_row
            elif in_skills and cur_row is not None and ind == 4 and ":" in st and not st.startswith("-"):
                k, _, v = st.partition(":")
                cur_row[k.strip()] = v.strip().strip("'\"")
                if k.strip() == "id":
                    reg_meta[cur_row["id"].lower()] = cur_row

        cat_skills: dict[str, list[str]] = {}
        skill_meta: dict[str, dict[str, str]] = {}
        for cat in categories:
            cat_dir = lib_root / cat
            triggers: dict[str, str] = {}
            for ln in _lib_read(cat_dir / "index.md").splitlines():
                st = ln.strip()
                if st and not st.startswith("#") and "|" in st:
                    parts = _UNESCAPED_PIPE_RE.split(st)
                    if len(parts) >= 5:
                        triggers[parts[0].strip().lower()] = parts[4].strip()
            leaves: list[str] = []
            leaf_names: dict[str, str] = {}
            for p in sorted(cat_dir.glob("*.md")):
                if _is_reparse_or_symlink(p):
                    raise _LibReadErr(f"ERROR: Kan bestand '{p.name}' niet lezen: unsafe symlink or reparse point in path")
                if p.stem.lower() not in ("index", "_policy"):
                    sid_low = p.stem.lower()
                    if sid_low in leaf_names:
                        raise _LibReadErr(f"ERROR: Duplicate case-folded library leaf '{p.name}' in '{cat}'.")
                    leaves.append(sid_low)
                    leaf_names[sid_low] = p.name
            cat_skills[cat] = leaves
            for sid in leaves:
                rm = reg_meta.get(sid, {})
                actual_name = leaf_names[sid]
                skill_meta[f"{cat}/{sid}"] = {
                    "id": sid, "category": cat, "gate": rm.get("gate", ""), "spdx": rm.get("spdx", ""),
                    "type": rm.get("type", ""), "repo": rm.get("repo", ""), "trigger_when": triggers.get(sid, ""),
                    "leaf_file": actual_name,
                    "leaf_hay": _lib_read(cat_dir / actual_name).lower(),
                }
        return categories, cat_skills, skill_meta

    j_err = _assert_no_root_junctions(v_root, "library", ("index.md", "registry.yaml", "upgrade-skill.md"))
    if j_err:
        return j_err, False, None
    lib_root = _find_lib_root()
    if lib_root is None:
        return f"ERROR: Library root not found for '{cleaned}' (expected library/index.md and library/registry.yaml).", False, None

    try:
        if low == "library-tree":
            comp = _compact_markdown_or_text(
                _lib_read(lib_root / "index.md"),
                compact_tables=v_dsv, strip_html_comments=True, section_mode=False, filter_query=v_filter,
            )
            return _trim_utf8_lines(comp, _LIBRARY_INDEX_MAX_BYTES), False, None

        spec = low[8:].strip()
        if spec in ("upgrade", "upgrade-skill"):
            upg_file = lib_root / "upgrade-skill.md"
            if _is_reparse_or_symlink(upg_file):
                return "ERROR: Kan bestand 'upgrade-skill.md' niet lezen: unsafe symlink or reparse point in path", False, None
            if not upg_file.is_file():
                return "ERROR: Missing library/upgrade-skill.md.", False, None
            no_l0, err, leaf_comp = _extract_md_leaf(_lib_read(upg_file), v_section, cleaned, v_dsv, v_filter)
            if err is not None:
                return err, False, None
            return _bundle_l0(f"# === library:upgrade ===\n{leaf_comp}", no_l0), False, None

        categories, cat_skills, skill_meta = _load_catalog(lib_root)

        if spec == "search":
            terms = _extract_filter_terms(v_filter)
            matched_rows: list[tuple[int, str]] = []
            for key, meta in skill_meta.items():
                hay = " ".join([key, meta["id"], meta["category"], meta["gate"], meta["spdx"], meta["type"], meta["trigger_when"], meta["leaf_hay"]]).lower()
                if not terms or any(t in hay for t in terms):
                    score = sum(1 for t in terms if t in hay) if terms else 1
                    matched_rows.append((-score, f"library:{key}|{meta['category']}|{meta['gate']}|{meta['spdx']}|{meta['type']}|{meta['trigger_when']}"))
            if not matched_rows:
                return f"Geen library-skills gevonden voor '{v_filter}'. Beschikbare categorieen: {', '.join(categories)} (gebruik library-tree of library:search).", False, None
            if terms:
                matched_rows.sort(key=lambda it: it[0])
            lines = ["# Skill-Library Search" + (f" (query: {v_filter})" if v_filter else " (all 14 skills)"), "#schema:target|category|gate|spdx|type|trigger_when", *(r for _, r in matched_rows)]
            return _trim_utf8_lines("\n".join(lines), _DIR_MAX_BYTES), False, None

        if spec in categories:
            cat_dir = lib_root / spec
            idx_comp = _compact_markdown_or_text(_lib_read(cat_dir / "index.md"), compact_tables=v_dsv, strip_html_comments=True, section_mode=False, filter_query=v_filter)
            pol_file = cat_dir / "_policy.md"
            combined = f"# === library:{spec} ===\n{idx_comp}"
            if _is_reparse_or_symlink(pol_file):
                raise _LibReadErr(f"ERROR: Kan bestand '{pol_file.name}' niet lezen: unsafe symlink or reparse point in path")
            if pol_file.is_file():
                pol_comp = _compact_markdown_or_text(_lib_read(pol_file), compact_tables=v_dsv, strip_html_comments=True, section_mode=False, filter_query=None)
                combined += f"\n\n# === library:{spec}/_policy ===\n{pol_comp}"
            return _trim_utf8_lines(combined, _LIBRARY_CAT_MAX_BYTES), False, None

        resolved_cat, resolved_skill = "", ""
        if "/" in spec:
            parts = spec.split("/")
            if len(parts) == 2 and parts[0] in categories and parts[1] in cat_skills.get(parts[0], []):
                resolved_cat, resolved_skill = parts[0], parts[1]
        elif spec and spec not in ("index", "_policy"):
            hits = [c for c in categories if spec in cat_skills.get(c, [])]
            if len(hits) == 1:
                resolved_cat, resolved_skill = hits[0], spec
            elif len(hits) > 1:
                return f"ERROR: Ambiguous library skill '{cleaned}'. Specify one of: {', '.join(f'library:{c}/{spec}' for c in hits)}", False, None

        if not resolved_cat or not resolved_skill:
            manifest = _compact_markdown_or_text(_lib_read(lib_root / "index.md"), compact_tables=v_dsv, strip_html_comments=True, section_mode=False, filter_query=None)
            return (
                f"ERROR: Unknown library target '{cleaned}'. Categories: {', '.join(f'library:{c}' for c in categories)}. "
                f"Skills: {', '.join(f'library:{k}' for k in skill_meta)}\n\n{manifest}",
                False, None,
            )

        cat_dir = lib_root / resolved_cat
        actual_leaf = skill_meta[f"{resolved_cat}/{resolved_skill}"]["leaf_file"]
        no_l0, err, leaf_comp = _extract_md_leaf(_lib_read(cat_dir / actual_leaf), v_section, cleaned, v_dsv, v_filter)
        if err is not None:
            return err, False, None
        pol_file = cat_dir / "_policy.md"
        pol_block = ""
        if _is_reparse_or_symlink(pol_file):
            raise _LibReadErr(f"ERROR: Kan bestand '{pol_file.name}' niet lezen: unsafe symlink or reparse point in path")
        if pol_file.is_file():
            pol_comp = _compact_markdown_or_text(_lib_read(pol_file), compact_tables=v_dsv, strip_html_comments=True, section_mode=False, filter_query=None)
            pol_block = f"# === library:{resolved_cat}/_policy ===\n{pol_comp}\n\n"
        return _bundle_l0(f"{pol_block}# === library:{resolved_cat}/{resolved_skill} ===\n{leaf_comp}", no_l0), False, None
    except _LibReadErr as exc:
        return str(exc), False, None


_DOMAIN_KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_DOMAIN_SUBFILE_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_DOMAIN_INDEX_MAX_BYTES = 1200
_DOMAIN_MAX_READ_BYTES = 256 * 1024
_FILE_ATTR_REPARSE_POINT = 0x0400
_WIN_RESERVED = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})


def _is_reparse_or_symlink(path: Path) -> bool:
    """Return True if path is a POSIX symlink or Windows NTFS junction/reparse point."""
    try:
        if path.is_symlink():
            return True
        is_junc = getattr(path, "is_junction", None)
        if callable(is_junc) and is_junc():
            return True
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            return True
        if getattr(st, "st_file_attributes", 0) & _FILE_ATTR_REPARSE_POINT:
            return True
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    return False


def _path_chain_safe(path: Path) -> bool:
    """Return True iff every uncollapsed prefix from root to path contains no symlink/NTFS junction."""
    if _SAFE_SANITIZE_MOD is not None and callable(getattr(_SAFE_SANITIZE_MOD, "path_chain_safe", None)):
        return bool(_SAFE_SANITIZE_MOD.path_chain_safe(path))
    try:
        full = path if path.is_absolute() else (Path.cwd() / path)
    except OSError:
        return False
    parts = full.parts
    if not parts:
        return False
    acc = Path(parts[0])
    if _is_reparse_or_symlink(acc):
        return False
    for part in parts[1:]:
        acc = acc / part
        if part not in (".", "..") and _is_reparse_or_symlink(acc):
            return False
    return True


_SAFE_SANITIZE_MOD: Any | None = None


def _load_safe_sanitize_mod() -> Any | None:
    """Load canonical safe_sanitize.py from repo when present and chain-safe."""
    try:
        ss_path = Path(__file__).resolve().parents[2] / "skills" / "docs-first-planner" / "scripts" / "safe_sanitize.py"
        if not ss_path.is_file():
            print(f"[WARN] safe_sanitize unavailable (fail-closed): missing {ss_path}", file=sys.stderr)
            return None
        if not _path_chain_safe(ss_path):
            print(f"[WARN] safe_sanitize unavailable (fail-closed): unsafe path chain for {ss_path}", file=sys.stderr)
            return None
        if ss_path.resolve().parent != ss_path.parent.resolve():
            print(f"[WARN] safe_sanitize unavailable (fail-closed): resolved parent mismatch for {ss_path}", file=sys.stderr)
            return None
        import importlib.util
        spec = importlib.util.spec_from_file_location("fas_safe_sanitize_cc", ss_path)
        if spec is None or spec.loader is None:
            print(f"[WARN] safe_sanitize unavailable (fail-closed): missing spec/loader for {ss_path}", file=sys.stderr)
            return None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod
    except Exception as exc:
        sys.modules.pop("fas_safe_sanitize_cc", None)
        print(f"[WARN] safe_sanitize unavailable (fail-closed): {exc}", file=sys.stderr)
        return None


_SAFE_SANITIZE_MOD = _load_safe_sanitize_mod()


def _is_domain_or_l0_path(path: Path) -> bool:
    """Return True when path targets domain-skills/** or l0-kernel-invariants.md."""
    return any(p.lower() == "domain-skills" for p in path.parts) or path.name.lower() == "l0-kernel-invariants.md"


def _domain_poison_match(text: str) -> bool:
    """Screen domain skill text for prompt-injection payloads using canonical safe_sanitize (fail-closed)."""
    if _SAFE_SANITIZE_MOD is not None and callable(getattr(_SAFE_SANITIZE_MOD, "poison_match", None)):
        try:
            return _SAFE_SANITIZE_MOD.poison_match(text) is not None
        except Exception as exc:
            print(f"[WARN] _domain_poison_match exception (fail-closed): {exc}", file=sys.stderr)
            return True
    return True


def _read_screened_l0(sroot: Path) -> tuple[str | None, str | None]:
    """Read and poison-screen l0-kernel-invariants.md via bounded nofollow read confined to sroot."""
    l0_path = sroot / _SKILL_TREE_L0_REL
    if not _path_chain_safe(l0_path):
        return None, "ERROR: Cannot read L0 invariants (unsafe symlink or reparse point in path)."
    try:
        if not l0_path.resolve().is_relative_to(sroot.resolve()):
            return None, "ERROR: Cannot read L0 invariants (outside skills root)."
    except OSError as exc:
        return None, f"ERROR: Cannot read L0 invariants ({exc})."
    l0_raw, l0_err = _read_text_bounded_nofollow(l0_path)
    if l0_err is not None or l0_raw is None:
        return None, f"ERROR: Cannot read L0 invariants ({l0_err})."
    if _domain_poison_match(l0_raw):
        return None, "ERROR: Blocked unsafe prompt-injection pattern in L0 invariants."
    return l0_raw, None


def _read_confined_file(
    path: Path,
    root: Path,
    label: str,
    *,
    screen_poison: bool = True,
) -> tuple[str | None, str | None]:
    """Read path strictly confined inside root via bounded nofollow read (zero symlinks/junctions/escapes)."""
    if not _path_chain_safe(path):
        return None, f"ERROR: Kan bestand '{label}' niet lezen: unsafe symlink or reparse point in path"
    try:
        res_file = path.resolve()
        res_root = root.resolve()
    except OSError as exc:
        return None, f"ERROR: Kan bestand '{label}' niet lezen: {exc}"
    if not res_file.is_relative_to(res_root):
        return None, f"ERROR: Kan bestand '{label}' niet lezen: unsafe symlink or reparse point outside root"
    raw_text, read_err = _read_text_bounded_nofollow(path)
    if raw_text is None:
        return None, f"ERROR: Kan bestand '{label}' niet lezen: {read_err}"
    if (screen_poison or _is_domain_or_l0_path(path) or _is_domain_or_l0_path(res_file)) and _domain_poison_match(raw_text):
        return None, f"ERROR: Blocked unsafe prompt-injection pattern in '{label}'."
    return raw_text, None


def _read_if_protected(
    orig_path: Path,
    label: str,
    *,
    encoding: str = "utf-8-sig",
    res_path: Path | None = None,
) -> tuple[str | None, str | None]:
    """Read file with bounded nofollow + poison screening whenever orig_path or its resolved target is protected."""
    try:
        resolved = res_path if res_path is not None else orig_path.resolve()
    except OSError as exc:
        return None, f"ERROR: Kan bestand '{label}' niet lezen: {exc}"
    if _is_domain_or_l0_path(orig_path) or _is_domain_or_l0_path(resolved):
        raw_text, read_err = _read_text_bounded_nofollow(orig_path, encoding=encoding)
        if raw_text is None:
            return None, f"ERROR: Kan bestand '{label}' niet lezen: {read_err}"
        if _domain_poison_match(raw_text):
            return None, f"ERROR: Blocked unsafe prompt-injection pattern in '{label}'."
        return raw_text, None
    try:
        return orig_path.read_text(encoding=encoding), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"ERROR: Kan bestand '{label}' niet lezen: {exc}"


def _read_text_bounded_nofollow(
    path: Path,
    max_bytes: int = _DOMAIN_MAX_READ_BYTES,
    encoding: str = "utf-8-sig",
) -> tuple[str | None, str | None]:
    """Open regular non-symlink file with O_NOFOLLOW, verify via fstat, and read <= max_bytes."""
    if not _path_chain_safe(path):
        return None, "unsafe symlink or reparse point in path"
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(str(path), flags)
    except OSError as exc:
        return None, f"cannot open file ({exc})"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None, "not a regular file"
        if st.st_size > max_bytes:
            return None, f"file exceeds {max_bytes} B limit ({st.st_size} B)"
        chunks: list[bytes] = []
        total = 0
        while total <= max_bytes:
            chunk = os.read(fd, min(65536, max_bytes + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        data = b"".join(chunks)
        if len(data) > max_bytes:
            return None, f"file exceeds {max_bytes} B limit"
        return data.decode(encoding), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"read/decode error ({exc})"
    finally:
        os.close(fd)


def _resolve_domain_skill_target(
    v_file_path: str, v_section: str | None, v_dsv: bool, v_root: str | None, v_filter: str | None,
) -> tuple[str, bool, Path | None] | None:
    """Resolve domain-tree, domain:<name>, and domain:<name>/<subfile> targets."""
    cleaned = v_file_path.strip()
    low = cleaned.lower()
    if low != "domain-tree" and not low.startswith("domain:"):
        return None

    if v_file_path != cleaned:
        return f"ERROR: Invalid domain target '{v_file_path}'.", False, None

    j_dom_err = _assert_no_root_junctions(v_root, "domain-skills", ("index.md",))
    if j_dom_err:
        return j_dom_err, False, None

    def _find_domain_root() -> Path | None:
        cands: list[Path] = []
        if v_root and v_root.strip():
            for root in _parse_roots(v_root):
                cands.append(root / "domain-skills")
                if root.name.lower() == "domain-skills":
                    cands.append(root)
        else:
            cur = Path.cwd().resolve()
            for _ in range(6):
                cands.append(cur / "domain-skills")
                if cur.parent == cur:
                    break
                cur = cur.parent
        cands.extend([
            Path(__file__).resolve().parents[2] / "domain-skills",
            Path.home() / ".gemini" / "config" / "plugins" / "forensic-audit-skills" / "domain-skills",
        ])
        seen: set[Path] = set()
        for cand in cands:
            res = _safe_resolve_dir(cand)
            if res is None or res in seen:
                continue
            seen.add(res)
            idx_file = res / "index.md"
            if idx_file.is_file() and _path_chain_safe(idx_file):
                try:
                    if idx_file.resolve().is_relative_to(res):
                        return res
                except Exception:
                    continue
        return None

    def _bundle_l0_domain(header: str, body: str, no_l0: bool, footer: str = "") -> str:
        footer_blk = f"\n\n{footer}" if footer else ""
        footer_b = len(footer_blk.encode("utf-8"))
        if not no_l0:
            l0_j = _assert_no_root_junctions(v_root, "skills", (_SKILL_TREE_L0_REL,))
            if l0_j:
                return l0_j
            sroot = _find_skills_root(v_root)
            if sroot is not None and (sroot / _SKILL_TREE_L0_REL).is_file():
                l0_raw, l0_err = _read_screened_l0(sroot)
                if l0_raw is None:
                    return l0_err or "ERROR: Cannot read L0 invariants."
                l0_comp = _compact_markdown_or_text(
                    l0_raw, compact_tables=v_dsv, strip_html_comments=True, section_mode=False, filter_query=None,
                )
                prefix = f"# === L0 Kernel Invariants (mandatory ancestor) ===\n{l0_comp}\n\n{header}\n"
            else:
                prefix = f"{header}\n"
        else:
            prefix = f"{header}\n"
        prefix_b = len(prefix.encode("utf-8"))
        if prefix_b + footer_b >= _DIR_MAX_BYTES:
            return f"ERROR: Domain skill header/footer exceeds {_DIR_MAX_BYTES} B budget."
        avail = _DIR_MAX_BYTES - prefix_b - footer_b
        if len(body.encode("utf-8")) <= avail:
            return f"{prefix}{body}{footer_blk}"
        marker = "\n... [truncated; pass section= or filter_query=]"
        marker_b = len(marker.encode("utf-8"))
        if avail <= marker_b:
            body_fit = body.encode("utf-8")[:avail].decode("utf-8", errors="ignore")
        else:
            line_cap = avail - marker_b
            kept: list[str] = []
            used = 0
            for ln in body.splitlines():
                b = len(ln.encode("utf-8")) + (1 if kept else 0)
                if used + b > line_cap:
                    break
                kept.append(ln)
                used += b
            body_fit = ("\n".join(kept) if kept else body.encode("utf-8")[:line_cap].decode("utf-8", errors="ignore")) + marker
        return f"{prefix}{body_fit}{footer_blk}"

    domain_root = _find_domain_root()
    if domain_root is None:
        return f"ERROR: Domain skills root not found for '{cleaned}' (expected domain-skills/index.md).", False, None

    index_raw, idx_err = _read_text_bounded_nofollow(domain_root / "index.md")
    if idx_err is not None or index_raw is None:
        return f"ERROR: Cannot read domain-skills/index.md ({idx_err}).", False, None
    if _domain_poison_match(index_raw):
        return "ERROR: Blocked unsafe prompt-injection pattern in domain-skills/index.md.", False, None

    if low == "domain-tree":
        comp = _compact_markdown_or_text(
            index_raw, compact_tables=v_dsv, strip_html_comments=True, section_mode=False, filter_query=v_filter,
        )
        return _trim_utf8_lines(comp, _DOMAIN_INDEX_MAX_BYTES), False, None

    spec_raw = cleaned[7:]
    if not spec_raw or spec_raw != spec_raw.strip() or "\\" in spec_raw or ".." in spec_raw or ":" in spec_raw:
        return f"ERROR: Invalid domain skill target '{cleaned}'.", False, None

    parts = spec_raw.split("/")
    if not (1 <= len(parts) <= 3):
        return f"ERROR: Invalid domain skill target '{cleaned}'.", False, None

    for seg in parts:
        if not seg or seg.startswith(".") or seg.endswith((".", " ")):
            return f"ERROR: Invalid domain skill target '{cleaned}'.", False, None
        seg_low = seg.lower()
        if not _DOMAIN_SUBFILE_RE.fullmatch(seg_low):
            return f"ERROR: Invalid domain skill target '{cleaned}'.", False, None
        stem = seg_low.split(".", 1)[0]
        if seg_low in _WIN_RESERVED or stem in _WIN_RESERVED:
            return f"ERROR: Reserved domain target segment in '{cleaned}'.", False, None

    name = parts[0].lower()
    if not _DOMAIN_KEBAB_RE.fullmatch(name):
        return f"ERROR: Invalid domain skill target '{cleaned}'.", False, None

    def _find_entry_ci(parent: Path, target_name: str, *, want_dir: bool) -> Path | None:
        if not _path_chain_safe(parent) or not parent.is_dir():
            return None
        try:
            entries = sorted(parent.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return None
        for entry in entries:
            if entry.name.lower() != target_name:
                continue
            if _is_reparse_or_symlink(entry):
                return None
            if want_dir and entry.is_dir():
                return entry
            if not want_dir and entry.is_file():
                return entry
        return None

    skill_dir_cand = _find_entry_ci(domain_root, name, want_dir=True)
    if skill_dir_cand is None:
        manifest = _compact_markdown_or_text(index_raw, compact_tables=v_dsv, strip_html_comments=True, section_mode=False, filter_query=None)
        return f"ERROR: Unknown domain skill '{cleaned}'.\n\n{manifest}", False, None

    skill_dir = skill_dir_cand.resolve()
    if not _path_chain_safe(skill_dir) or not skill_dir.is_relative_to(domain_root):
        return f"ERROR: Unsafe domain skill path for '{cleaned}'.", False, None

    skill_md = _find_entry_ci(skill_dir, "skill.md", want_dir=False)
    if skill_md is None or not _path_chain_safe(skill_md) or not skill_md.resolve().is_relative_to(skill_dir):
        manifest = _compact_markdown_or_text(index_raw, compact_tables=v_dsv, strip_html_comments=True, section_mode=False, filter_query=None)
        return f"ERROR: Unknown domain skill '{cleaned}'.\n\n{manifest}", False, None

    if len(parts) == 1:
        skill_raw, sk_err = _read_text_bounded_nofollow(skill_md)
        if sk_err is not None or skill_raw is None:
            return f"ERROR: Cannot read domain skill '{cleaned}' ({sk_err}).", False, None
        if _domain_poison_match(skill_raw):
            return f"ERROR: Blocked unsafe prompt-injection pattern in '{cleaned}'.", False, None
        no_l0, err, leaf_comp = _extract_md_leaf(skill_raw, v_section, cleaned, v_dsv, v_filter)
        if err is not None:
            return err, False, None
        resolved_lines = ["# Resolved Domain Paths"]
        for sub_dir_name in ("references", "scripts"):
            sub_dir = _find_entry_ci(skill_dir, sub_dir_name, want_dir=True)
            if sub_dir is not None and _path_chain_safe(sub_dir):
                for p in sorted(sub_dir.iterdir(), key=lambda x: x.name.lower()):
                    if not _is_reparse_or_symlink(p) and p.is_file():
                        rp = p.resolve()
                        if _path_chain_safe(rp) and rp.is_relative_to(skill_dir):
                            resolved_lines.append(f"{sub_dir_name}/{p.name}: {rp}")
        learnings_p = _find_entry_ci(skill_dir, "learnings.md", want_dir=False)
        if learnings_p is not None and _path_chain_safe(learnings_p):
            rp = learnings_p.resolve()
            if _path_chain_safe(rp) and rp.is_relative_to(skill_dir):
                resolved_lines.append(f"learnings.md: {rp}")
        footer = "\n".join(resolved_lines) if len(resolved_lines) > 1 else ""
        return _bundle_l0_domain(f"# === domain:{name} ===", leaf_comp, no_l0, footer=footer), False, None

    def _lookup_subfile(search_dir: Path, file_seg: str) -> Path | None:
        if "." not in file_seg:
            hit = _find_entry_ci(search_dir, f"{file_seg}.md", want_dir=False)
            if hit is not None:
                return hit
        return _find_entry_ci(search_dir, file_seg, want_dir=False)

    chosen: Path | None = None
    if len(parts) == 3:
        sub_dir_seg = parts[1].lower()
        file_seg = parts[2].lower()
        if sub_dir_seg in ("references", "scripts"):
            sub_dir = _find_entry_ci(skill_dir, sub_dir_seg, want_dir=True)
            if sub_dir is not None:
                chosen = _lookup_subfile(sub_dir, file_seg)
    else:
        file_seg = parts[1].lower()
        for search_dir in (
            skill_dir,
            _find_entry_ci(skill_dir, "references", want_dir=True),
            _find_entry_ci(skill_dir, "scripts", want_dir=True),
        ):
            if search_dir is None:
                continue
            chosen = _lookup_subfile(search_dir, file_seg)
            if chosen is not None:
                break

    if chosen is None:
        manifest = _compact_markdown_or_text(index_raw, compact_tables=v_dsv, strip_html_comments=True, section_mode=False, filter_query=None)
        return f"ERROR: Unknown domain skill subfile '{cleaned}'.\n\n{manifest}", False, None

    chosen_res = chosen.resolve()
    if not _path_chain_safe(chosen) or not _path_chain_safe(chosen_res) or not chosen_res.is_relative_to(skill_dir):
        return f"ERROR: Unsafe domain subfile path for '{cleaned}'.", False, None

    raw_sub, sub_err = _read_text_bounded_nofollow(chosen_res)
    if sub_err is not None or raw_sub is None:
        return f"ERROR: Cannot read domain subfile '{cleaned}' ({sub_err}).", False, None
    if _domain_poison_match(raw_sub):
        return f"ERROR: Blocked unsafe prompt-injection pattern in '{cleaned}'.", False, None

    if chosen_res.suffix.lower() == ".md":
        no_l0, err, leaf_comp = _extract_md_leaf(raw_sub, v_section, cleaned, v_dsv, v_filter)
        if err is not None:
            return err, False, None
    else:
        no_l0, _ = _parse_no_l0_section(v_section)
        leaf_comp = raw_sub
    sub_label = "/".join(p.lower() for p in parts[1:])
    return _bundle_l0_domain(f"# === domain:{name}/{sub_label} ===", leaf_comp, no_l0), False, None


def _compress_single_target(
    v_file_path: str,
    v_section: str | None,
    v_dsv: bool,
    v_root: str | None,
    v_filter: str | None,
    *,
    include_brief: bool = True,
) -> tuple[str, bool, Path | None]:
    """Compress one validated file, directory, skill-tree, library, or domain-skill node; return (text, is_exact_mode, brief_target_path)."""
    skill_hit = _resolve_skill_tree_target(v_file_path, v_section, v_dsv, v_root, v_filter)
    if skill_hit is not None:
        return skill_hit
    lib_hit = _resolve_library_target(v_file_path, v_section, v_dsv, v_root, v_filter)
    if lib_hit is not None:
        return lib_hit
    dom_hit = _resolve_domain_skill_target(v_file_path, v_section, v_dsv, v_root, v_filter)
    if dom_hit is not None:
        return dom_hit
    targets = _resolve_safe_targets(v_file_path, v_root)
    if _touches_protected_target(v_file_path, v_root, targets):
        raw_err = _check_raw_roots_safe(v_root, v_file_path)
        if raw_err:
            return raw_err, False, None
    if not targets:
        if _targets_docs_archive(v_file_path, v_root):
            return (
                "ERROR: Target is in docs/archive/ — blocked to prevent stale side-quest context rot.",
                False,
                None,
            )
        return f"ERROR: Pad buiten workspace of bestand niet gevonden: '{v_file_path}'.", False, None
    if targets[0][1].is_dir():
        dir_targets = [(r, t) for r, t in targets if t.is_dir()]
        out = _compress_directory(
            dir_targets,
            v_file_path,
            v_filter,
            include_brief=include_brief,
            workspace_root=v_root,
        )
        brief_path = None if out.startswith("ERROR:") else dir_targets[0][1]
        return out, False, brief_path
    hit_root, target = next(((r, t) for r, t in targets if t.is_file()), (None, None))
    if target is None or hit_root is None:
        return f"ERROR: Pad buiten workspace of bestand niet gevonden: '{v_file_path}'.", False, None

    vp = Path(v_file_path)
    orig_target = vp if vp.is_absolute() else (hit_root / vp)
    raw_text, read_err = _read_if_protected(orig_target, v_file_path, encoding="utf-8-sig", res_path=target)
    if raw_text is None:
        return read_err or f"ERROR: Kan bestand '{v_file_path}' niet lezen.", False, None

    raw_sec = (v_section or "").strip()
    if raw_sec:
        raw_lines_out = _extract_raw_line_ranges(raw_text, raw_sec, v_file_path)
        if raw_lines_out is not None:
            return raw_lines_out, True, None
        grep_out = _extract_grep_lines(raw_text, raw_sec, v_file_path)
        if grep_out is not None:
            return grep_out, True, None

    exact_mode = False
    for pfx in ("--exact-symbol", "--raw-symbol", "--raw-section", "exact-symbol:", "raw-symbol:", "raw-section:"):
        if raw_sec.lower().startswith(pfx):
            raw_sec = raw_sec[len(pfx) :].lstrip(": ").strip()
            exact_mode = True
            if not raw_sec:
                return f"ERROR: Lege selector '{v_section}' in '{v_file_path}'.", True, None
            break

    suffix = target.suffix.lower()
    force_all = (not exact_mode) and raw_sec.lower() in ("--all", "all")
    full_mode = (not exact_mode) and (not raw_sec or force_all)
    eff_sec = None if force_all else (raw_sec or None)

    def _guard(result: str) -> str:
        # L4: full-file mode never returns output longer than the raw file.
        if full_mode and not result.startswith("ERROR:") and len(result) > len(raw_text):
            return raw_text
        return result

    if suffix == ".json":
        return _guard(_compress_json_content(
            raw_text,
            dsv_for_flat_lists=v_dsv,
            file_path=v_file_path,
            section=eff_sec,
            filter_query=v_filter,
        )), False, None

    if suffix in (".csv", ".tsv"):
        return _guard(_compress_csv_or_tsv(
            raw_text,
            delimiter="\t" if suffix == ".tsv" else ",",
            dsv_for_flat_lists=v_dsv,
        )), False, None

    if suffix in (".yaml", ".yml", ".toml"):
        return _guard(_compress_yaml_or_toml(
            raw_text,
            section=eff_sec,
            file_path=v_file_path,
        )), False, None

    if suffix == ".py":
        return _guard(_extract_python_code(
            raw_text,
            section=eff_sec,
            file_path=v_file_path,
        )), exact_mode, None

    if suffix in _CODE_EXTENSIONS:
        return _guard(_extract_js_ts_code(
            raw_text,
            section=eff_sec,
            file_path=v_file_path,
        )), exact_mode, None

    content = raw_text
    plan_notice: str | None = None
    if not full_mode:
        sec_clean = raw_sec
        if sec_clean.lower() in ("--frontmatter", "frontmatter"):
            fm = _extract_frontmatter(content)
            if fm is None:
                return f"ERROR: Geen frontmatter gevonden in '{v_file_path}'.", False, None
            return fm, False, None
        if sec_clean.lower() in ("--headings", "headings"):
            hd = _extract_markdown_headings(content)
            if hd is None:
                return f"ERROR: Geen headings gevonden in '{v_file_path}'.", False, None
            return hd, False, None

        lines = content.splitlines()
        queries = [q.strip() for q in sec_clean.split(",") if q.strip()]
        raw_ranges: list[tuple[int, int]] = []
        # Check if the full unsplit section string matches a single heading (e.g. a heading containing a comma)
        full_rng = _extract_markdown_section_range(lines, sec_clean) if len(queries) > 1 else None
        if full_rng is not None and all(
            (_extract_markdown_section_range(lines, q) in (None, full_rng)) for q in queries
        ):
            raw_ranges.append(full_rng)
        else:
            for q in queries:
                rng = _extract_markdown_section_range(lines, q)
                if rng is not None:
                    raw_ranges.append(rng)
            if not raw_ranges and full_rng is not None:
                raw_ranges.append(full_rng)

        merged_ranges = _merge_section_ranges(raw_ranges)
        if not merged_ranges:
            return f"ERROR: Sectie '{v_section}' niet gevonden in '{v_file_path}'.", exact_mode, None
        if exact_mode:
            return "\n\n".join(
                f"# L{s + 1}-L{e}\n" + "\n".join(lines[s:e]) for s, e in merged_ranges
            ), True, None
        extracted_sections = ["\n".join(lines[s:e]) for s, e in merged_ranges]
        content = "\n".join(extracted_sections)
    elif not force_all and suffix == ".md":
        content, plan_notice = _strip_heavy_plan_sections(content)

    compacted = _compact_markdown_or_text(
        content,
        compact_tables=v_dsv,
        strip_html_comments=True,
        section_mode=not full_mode,
        filter_query=v_filter,
    )
    if plan_notice:
        compacted = f"{compacted}\n{plan_notice}" if compacted else plan_notice
    compacted = _guard(compacted)
    if force_all:
        return compacted, False, None
    if not include_brief or os.environ.get("COMPRESS_CONTEXT_BRIEF", "1").strip() == "0":
        return compacted, False, target
    _d = str(Path(__file__).resolve().parent)
    if _d not in sys.path:
        sys.path.insert(0, _d)
    import brief_helper
    file_budget = 4500 if (plan_notice is not None or target.parent.name == "web_evidence") else _DIR_MAX_BYTES
    q_hint = v_filter or (target.stem if full_mode else raw_sec)
    out_with_brief = brief_helper.append_auto_playbook_brief(
        compacted,
        path_hint=target,
        workspace_root=v_root,
        query=q_hint,
        budget_cap=file_budget,
    )
    return out_with_brief, False, target


def _fit_batch_blocks(rendered_items: list[tuple[str, str]], content_budget: int) -> str:
    """Join multi-path blocks cleanly within content_budget using water-filling slack allocation."""
    blocks = [f"# === {p} ===\n{out}" for p, out in rendered_items]
    sizes = [len(b.encode("utf-8")) for b in blocks]
    n = len(blocks)
    sep_total = 2 * (n - 1)
    if sum(sizes) + sep_total <= content_budget:
        return "\n\n".join(blocks)

    avail = max(0, content_budget - sep_total)
    allocs = [0] * n
    rem_avail = avail
    rem_cnt = n
    for idx in sorted(range(n), key=lambda i: sizes[i]):
        share = rem_avail // rem_cnt
        take = min(sizes[idx], share)
        allocs[idx] = take
        rem_avail -= take
        rem_cnt -= 1

    trunc_marker = "\n<!-- truncated -->"
    trunc_b = len(trunc_marker.encode("utf-8"))
    fitted: list[str] = []
    for (item_path, item_out), blk, sz, alloc in zip(rendered_items, blocks, sizes, allocs):
        if sz <= alloc:
            fitted.append(blk)
            continue
        hdr = f"# === {item_path} ===\n"
        hdr_b = len(hdr.encode("utf-8"))
        footer_marker = "\n\n# Resolved Domain Paths\n"
        if item_path.strip().lower().startswith("domain:") and footer_marker in item_out:
            main_body, tail = item_out.rsplit(footer_marker, 1)
            footer_blk = footer_marker + tail
            footer_b = len(footer_blk.encode("utf-8"))
            main_cap = alloc - hdr_b - trunc_b - footer_b
            if main_cap > 0:
                kept_lines: list[str] = []
                used = 0
                for ln in main_body.splitlines():
                    ln_b = len(ln.encode("utf-8")) + (1 if kept_lines else 0)
                    if used + ln_b > main_cap:
                        break
                    kept_lines.append(ln)
                    used += ln_b
                if kept_lines:
                    body_txt = "\n".join(kept_lines)
                else:
                    body_txt = main_body.encode("utf-8")[:main_cap].decode("utf-8", errors="ignore")
                fitted.append(f"{hdr}{body_txt}{trunc_marker}{footer_blk}")
            elif hdr_b + footer_b <= alloc:
                fitted.append(f"{hdr}{footer_blk}")
            else:
                err_blk = f"{hdr}ERROR: Batch budget ({content_budget} B) too small for resolved paths; fetch separately."
                fitted.append(err_blk.encode("utf-8")[:alloc].decode("utf-8", errors="ignore"))
            continue
        if alloc <= hdr_b + trunc_b:
            raw_cut = (hdr + item_out).encode("utf-8")[:alloc].decode("utf-8", errors="ignore")
            fitted.append(raw_cut)
            continue
        body_cap = alloc - hdr_b - trunc_b
        kept_lines = []
        used = 0
        for ln in item_out.splitlines():
            ln_b = len(ln.encode("utf-8")) + (1 if kept_lines else 0)
            if used + ln_b > body_cap:
                break
            kept_lines.append(ln)
            used += ln_b
        if kept_lines:
            body_txt = "\n".join(kept_lines)
        else:
            body_txt = item_out.encode("utf-8")[:body_cap].decode("utf-8", errors="ignore")
        fitted.append(f"{hdr}{body_txt}{trunc_marker}")
    return "\n\n".join(fitted)


_SKIP_IMPACT_PARTS = frozenset({
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build",
})


def _extract_ast_list_strings(expr: ast.AST | None, var_strs: dict[str, set[str]]) -> set[str]:
    out: set[str] = set()
    if expr is None:
        return out
    for sub in ast.walk(expr):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            out.add(sub.value)
        elif isinstance(sub, ast.Name) and sub.id in var_strs:
            out.update(var_strs[sub.id])
        elif isinstance(sub, ast.Call):
            for a in sub.args:
                if isinstance(a, ast.Name) and a.id in var_strs:
                    out.update(var_strs[a.id])
    return out


class _AstImpactCollector(ast.NodeVisitor):
    """Collect Python definitions, call sites, imports, and CLI dispatches via stdlib ast."""

    def __init__(self) -> None:
        self.scope_stack: list[str] = []
        self.defs: list[dict[str, Any]] = []
        self.calls: list[dict[str, Any]] = []
        self.imports: list[dict[str, Any]] = []
        self.var_strings: dict[str, set[str]] = {}
        self.scope_argv_strings: dict[str, list[tuple[int, set[str]]]] = {}
        self.cli_dispatches: list[tuple[int, str, set[str]]] = []

    def _current_scope(self) -> str:
        return ".".join(self.scope_stack) if self.scope_stack else "<module>"

    @staticmethod
    def _dotted_name(node: ast.AST) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            base = _AstImpactCollector._dotted_name(node.value)
            return f"{base}.{node.attr}" if base else node.attr
        return ""

    def _visit_def(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
        self.scope_stack.append(node.name)
        qual = self._current_scope()
        start_line = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
        self.defs.append(
            {
                "name": node.name,
                "qualname": qual,
                "lineno": start_line,
                "end_lineno": getattr(node, "end_lineno", node.lineno) or node.lineno,
            }
        )
        self.generic_visit(node)
        self.scope_stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_def(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_def(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._visit_def(node)

    def visit_Import(self, node: ast.Import) -> None:
        self.imports.append(
            {
                "module": "",
                "names": [a.name for a in node.names],
                "lineno": node.lineno,
            }
        )
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self.imports.append(
            {
                "module": node.module or "",
                "names": [a.name for a in node.names],
                "lineno": node.lineno,
            }
        )
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        strs = _extract_ast_list_strings(node.value, self.var_strings)
        for tgt in node.targets:
            dname = self._dotted_name(tgt)
            if dname == "sys.argv":
                self.scope_argv_strings.setdefault(self._current_scope(), []).append(
                    (node.lineno, strs)
                )
            elif isinstance(tgt, ast.Name) and strs:
                self.var_strings.setdefault(tgt.id, set()).update(strs)
        self.generic_visit(node)

    def visit_Return(self, node: ast.Return) -> None:
        scope = self._current_scope().split(".")[-1]
        strs = _extract_ast_list_strings(node.value, self.var_strings)
        if scope and strs:
            self.var_strings.setdefault(scope, set()).update(strs)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        fn = node.func
        callee = (
            fn.id
            if isinstance(fn, ast.Name)
            else (fn.attr if isinstance(fn, ast.Attribute) else "")
        )
        qualified_callee = self._dotted_name(fn)
        str_args = [
            arg.value
            for arg in node.args
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
        ]
        all_call_strs: set[str] = set()
        for arg in node.args:
            all_call_strs.update(_extract_ast_list_strings(arg, self.var_strings))

        scope = self._current_scope()
        if qualified_callee == "runpy.run_path":
            argv_entries = self.scope_argv_strings.get(scope, [])
            merged = set(all_call_strs)
            for _, st in argv_entries:
                merged.update(st)
            if merged:
                for ln, st in argv_entries:
                    if st:
                        self.cli_dispatches.append((ln, f"cli-dispatch:{scope}", merged))
                self.cli_dispatches.append((node.lineno, f"cli-dispatch:{scope}", merged))
        elif callee in {"run", "check_output", "Popen", "call"} and all_call_strs:
            self.cli_dispatches.append((node.lineno, f"cli-dispatch:{qualified_callee or callee}", all_call_strs))

        self.calls.append(
            {
                "caller": scope,
                "callee": callee,
                "qualified_callee": qualified_callee,
                "lineno": node.lineno,
                "str_args": str_args,
            }
        )
        self.generic_visit(node)


def _merge_impact_windows(windows: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not windows:
        return []
    ordered = sorted(windows)
    merged: list[tuple[int, int]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_s, prev_e = merged[-1]
        if start <= prev_e + 1:
            merged[-1] = (prev_s, max(prev_e, end))
        else:
            merged.append((start, end))
    return merged


def _compress_ast_impact(
    scan_targets: list[tuple[Path, Path]],
    raw_symbols: str,
    orig_paths: list[str] | None = None,
    workspace_root: str | None = None,
) -> str:
    """Cross-file stdlib AST impact slicer returning exact defining/caller/import windows <= 10,240 B."""
    target_symbols = list(dict.fromkeys(s.strip() for s in raw_symbols.split(",") if s.strip()))
    if not target_symbols:
        return "ERROR: Geef minstens één symbool op voor --impact (bijv. --impact:fn1,fn2)."
    target_set = set(target_symbols)
    short_names = {s.split(".")[-1] for s in target_symbols}

    py_entries: list[tuple[str, Path, Path]] = []
    seen_files: set[Path] = set()
    for idx_t, (root, target) in enumerate(scan_targets):
        res_root = root.resolve()
        sp_raw = orig_paths[idx_t] if orig_paths and idx_t < len(orig_paths) else None
        sp = Path(sp_raw) if sp_raw else None
        orig_target = (sp if sp.is_absolute() else (root / sp)) if sp is not None else target
        if target.is_file():
            res_fp = target.resolve()
            if (
                res_fp.suffix.lower() == ".py"
                and res_fp.is_relative_to(res_root)
                and not _is_docs_archive_path(res_fp, res_root)
                and res_fp not in seen_files
            ):
                seen_files.add(res_fp)
                py_entries.append((res_fp.relative_to(res_root).as_posix(), orig_target, res_fp))
            continue
        is_dom_dir = _is_domain_or_l0_path(orig_target) or _is_domain_or_l0_path(target)
        if is_dom_dir and not _path_chain_safe(orig_target):
            return f"ERROR: Kan map '{sp_raw or orig_target.name}' niet lezen: unsafe symlink or reparse point in path"
        scan_dir = orig_target if is_dom_dir else target
        for fp in sorted(scan_dir.rglob("*.py")):
            if not fp.is_file():
                continue
            res_fp = fp.resolve()
            if res_fp in seen_files or not res_fp.is_relative_to(res_root):
                continue
            if _is_docs_archive_path(res_fp, res_root):
                continue
            if set(res_fp.relative_to(res_root).parts) & _SKIP_IMPACT_PARTS:
                continue
            seen_files.add(res_fp)
            py_entries.append((res_fp.relative_to(res_root).as_posix(), fp, res_fp))

    if not py_entries:
        return "ERROR: Geen .py-bestanden gevonden voor --impact."

    files_idx: dict[str, dict[str, Any]] = {}
    for rel, orig_fp, res_fp in sorted(py_entries, key=lambda x: (x[0], str(x[2]))):
        if _is_virtual_or_protected_tree(orig_fp) or _is_virtual_or_protected_tree(res_fp):
            raw_err = _check_raw_roots_safe(workspace_root, rel)
            if raw_err:
                return raw_err
        text, read_err = _read_if_protected(orig_fp, rel, res_path=res_fp)
        if text is None:
            if _is_domain_or_l0_path(orig_fp) or _is_domain_or_l0_path(res_fp):
                return read_err or f"ERROR: Kan bestand '{rel}' niet lezen."
            continue
        try:
            tree = ast.parse(text, filename=rel)
        except SyntaxError:
            continue
        collector = _AstImpactCollector()
        collector.visit(tree)
        rel_key = rel
        if rel_key in files_idx:
            cand = f"{orig_fp.parent.name}/{rel}"
            rel_key = cand if cand not in files_idx else str(orig_fp)
        files_idx[rel_key] = {
            "lines": text.splitlines(),
            "raw_bytes": len(text.encode("utf-8")),
            "defs": collector.defs,
            "calls": collector.calls,
            "imports": collector.imports,
            "cli_dispatches": collector.cli_dispatches,
        }

    if not files_idx:
        return "ERROR: Geen geldig Python-bestand gevonden voor --impact."

    impacted_windows: dict[str, list[tuple[int, int]]] = {}
    impacted_reasons: dict[str, list[str]] = {}

    def _add_hit(rel: str, start: int, end: int, reason: str) -> None:
        max_ln = len(files_idx[rel]["lines"])
        if max_ln <= 0:
            return
        s = max(1, start)
        e = min(max_ln, end)
        impacted_windows.setdefault(rel, []).append((s, e))
        reasons = impacted_reasons.setdefault(rel, [])
        if reason not in reasons:
            reasons.append(reason)

    defining_files: set[str] = set()
    defining_names: set[str] = set()
    match_cli_tokens = {s.lower() for s in short_names} | {
        s[4:].lower() for s in short_names if s.startswith("cmd_") and len(s) > 4
    }
    is_entry_query = bool(short_names & {"main", "cli", "app"})
    for rel, fdata in files_idx.items():
        defs_by_name: dict[str, list[dict[str, Any]]] = {}
        defs_by_qual: dict[str, dict[str, Any]] = {}
        for d in fdata["defs"]:
            defs_by_name.setdefault(d["name"], []).append(d)
            defs_by_qual[d["qualname"]] = d
        matched_defs: list[dict[str, Any]] = []
        seen_def_keys: set[tuple[str, int]] = set()
        for sym in target_symbols:
            cands = [defs_by_qual[sym]] if sym in defs_by_qual else defs_by_name.get(sym, [])
            for md in cands:
                dk = (md["qualname"], md["lineno"])
                if dk not in seen_def_keys:
                    seen_def_keys.add(dk)
                    matched_defs.append(md)
        if not matched_defs:
            continue
        defining_files.add(rel)
        defining_names.add(Path(rel).name)
        seeds = {d["name"] for d in matched_defs}
        frontier = set(seeds)
        visited = set(seeds)
        while frontier:
            nxt: set[str] = set()
            for c in fdata["calls"]:
                if c["callee"] in frontier:
                    caller = c["caller"].split(".")[-1]
                    _add_hit(rel, c["lineno"] - 1, c["lineno"] + 1, f"call:{c['callee']}")
                    if caller in defs_by_name and caller not in visited:
                        visited.add(caller)
                        nxt.add(caller)
            frontier = nxt
        for d in matched_defs:
            _add_hit(rel, d["lineno"], d["end_lineno"], f"def:{d['qualname']}")

    for rel, fdata in files_idx.items():
        if rel not in defining_files:
            for imp in fdata["imports"]:
                if any(
                    n in target_set or n in short_names or any(n.endswith(f".{s}") for s in short_names)
                    for n in imp["names"]
                ):
                    mod_lbl = imp["module"] or ",".join(imp["names"][:2])
                    _add_hit(rel, imp["lineno"], imp["lineno"], f"import:{mod_lbl}")
        for c in fdata["calls"]:
            callee = c["callee"]
            qcallee = c["qualified_callee"]
            if (callee in short_names or qcallee in target_set) and rel not in defining_files:
                _add_hit(rel, c["lineno"] - 1, c["lineno"] + 1, f"call:{callee}")
        if rel not in defining_files and defining_names:
            for ln, reason, tokens in fdata["cli_dispatches"]:
                tok_lows = {tok.lower() for tok in tokens}
                has_script = any(dname.lower() in tl for tl in tok_lows for dname in defining_names)
                has_subcmd = is_entry_query or bool(tok_lows & match_cli_tokens)
                if has_script and has_subcmd:
                    _add_hit(rel, ln - 1, ln + 1, reason)

    if not impacted_windows:
        return (
            f"ERROR: Geen definities of referenties gevonden voor --impact '{raw_symbols}' "
            f"({len(files_idx)} .py-bestanden gescand)."
        )

    ordered_rels = sorted(
        impacted_windows,
        key=lambda r: (0 if r in defining_files else 1, r),
    )
    summary_rows = ["#schema:file|reasons|line_windows|slice_bytes|full_bytes"]
    slice_blocks: list[str] = []
    for rel in ordered_rels:
        fdata = files_idx[rel]
        lines = fdata["lines"]
        merged = _merge_impact_windows(impacted_windows[rel])
        file_slices = [
            f"# --- {rel}:L{s}-L{e} ---\n" + "\n".join(lines[s - 1 : e])
            for s, e in merged
        ]
        slice_txt = "\n".join(file_slices)
        slice_blocks.append(slice_txt)
        win_str = ",".join(f"L{s}-L{e}" for s, e in merged)
        reasons_str = ",".join(impacted_reasons[rel])
        summary_rows.append(
            f"{rel}|{reasons_str}|{win_str}|{len(slice_txt.encode('utf-8'))}|{fdata['raw_bytes']}"
        )

    header = (
        f"# AST --impact: {', '.join(target_symbols)} "
        f"(scanned={len(files_idx)} files, impacted={len(ordered_rels)} files)"
    )
    rendered = "\n".join([header, *summary_rows, "", *slice_blocks])
    return _trim_utf8_lines(
        rendered,
        _DIR_MAX_BYTES,
        marker="\n... [truncated; narrow --impact symbols or path]",
    )


@mcp.tool(output_schema=None)
def compress_context(
    file_path: Annotated[
        str | list[str],
        Field(
            validation_alias=AliasChoices("file_path", "paths", "files", "path", "file", "filepath"),
            description=(
                "Relative/absolute path, list of 1..10 paths (file_path=[...]), 'skill-tree'/'library-tree'/'domain-tree', "
                "or 'skill:<node>'/'library:<target>'/'domain:<name>' (L0+leaf) for workspace .md/.txt/.json/.py/.ts/.js/.yaml/.toml/.csv files or directories."
            ),
        ),
    ],
    section: Annotated[
        str | None,
        Field(
            default=None,
            description=(
                "Optional selector: '--raw-lines:A-B' / 'LA-LB' (exact lines for Edit); '--grep:term1,term2@N' (BM25 ranked hit lines +-N ctx, <=9.5 KB, for logs/big files); "
                "for .md/.txt '--frontmatter', '--headings', '--all', 'Why,Scope', or '--raw-section:H'; "
                "for .py '--impact:fn1,fn2'; for .py/.ts/.js '--signatures' or '--exact-symbol:fn' / 'fn,Cls'; "
                "for .json/.yaml/.toml '--summary' or 'k1,k2'."
            ),
        ),
    ] = None,
    dsv_for_flat_lists: Annotated[
        bool,
        Field(
            default=True,
            description=(
                "When True (default), converts flat, dense JSON lists (top-level or nested under dict keys), "
                "Markdown tables (>= 2 data rows), and .csv/.tsv files into Positional Pipe-DSV (#schema:col1|col2...)."
            ),
        ),
    ] = True,
    workspace_root: Annotated[
        str | None,
        Field(
            default=None,
            validation_alias=AliasChoices("workspace_root", "root", "cwd"),
            description=(
                "Optional workspace root directory (or ';' / ','-separated multi-roots). Defaults to cwd; "
                "paths outside workspace_root are rejected."
            ),
        ),
    ] = None,
    filter_query: Annotated[
        str | None,
        Field(
            default=None,
            validation_alias=AliasChoices("filter_query", "filter", "query", "keywords"),
            description=(
                "Optional keyword filter for Markdown/#schema: tables, directories (>= 4 cols: matching rows keep all cols, "
                "others project to first 3) and .json lists/dicts."
            ),
        ),
    ] = None,
) -> str:
    """Losslessly compress workspace files/dirs (file_path="..." or file_path=[...], <=10) or resolve skill-tree / library-tree / domain-tree / skill:<node> / library:<target> / domain:<name> (MCP + CLI).

    Supports single or batch (file_path=[...]) reads, skill-tree / library-tree / domain-tree / skill:<node> / library:<target> / domain:<name> (auto-bundles L0 kernel + policy + leaf <=10 KB), directory lookup (docs/web_evidence + filter_query <=10 KB), edit-safe exact slicing (--raw-lines:A-B / LA-LB, --exact-symbol:fn, --raw-section:H),
    Markdown sections (--frontmatter, --headings, --all, A,B,C) & slim plan-reads, tiered table & JSON filter_query,
    JSON --summary, Python/TS/JS AST --signatures & symbols, Pipe-DSV (#schema:) and RFC 8259 compaction.
    """
    if _CLI_MODE or not _HAS_PYDANTIC:
        v_file_path = _validate_file_path_value(file_path)
        v_section, v_dsv, v_root, v_filter = (
            section,
            bool(dsv_for_flat_lists),
            workspace_root,
            filter_query,
        )
    else:
        validated = CompressContextInput(
            file_path=file_path,
            section=section,
            dsv_for_flat_lists=dsv_for_flat_lists,
            workspace_root=workspace_root,
            filter_query=filter_query,
        )
        v_file_path, v_section, v_dsv, v_root, v_filter = (
            validated.file_path,
            validated.section,
            validated.dsv_for_flat_lists,
            validated.workspace_root,
            validated.filter_query,
        )

    if isinstance(v_file_path, list):
        if len(v_file_path) == 1:
            v_file_path = v_file_path[0]

    raw_sec_top = (v_section or "").strip()
    low_sec_top = raw_sec_top.lower()
    if low_sec_top.startswith(("--impact", "impact:")):
        impact_spec = (
            raw_sec_top[len("--impact") :]
            if low_sec_top.startswith("--impact")
            else raw_sec_top[len("impact:") :]
        )
        impact_spec = impact_spec.lstrip(":= ").strip()
        paths_to_scan = v_file_path if isinstance(v_file_path, list) else [v_file_path]
        scan_targets: list[tuple[Path, Path]] = []
        scan_orig_paths: list[str] = []
        seen_scan: set[Path] = set()
        for sp in paths_to_scan:
            if _targets_docs_archive(sp, v_root):
                return "ERROR: Target is in docs/archive/ — blocked to prevent stale side-quest context rot."
            sp_targets = _resolve_safe_targets(sp, v_root)
            if _touches_protected_target(sp, v_root, sp_targets):
                raw_err = _check_raw_roots_safe(v_root, sp)
                if raw_err:
                    return raw_err
            for r, t in sp_targets:
                if t not in seen_scan:
                    seen_scan.add(t)
                    scan_targets.append((r, t))
                    scan_orig_paths.append(sp)
        if not scan_targets:
            return f"ERROR: Pad buiten workspace of bestand niet gevonden: '{v_file_path}'."
        return _compress_ast_impact(
            scan_targets,
            impact_spec,
            orig_paths=scan_orig_paths,
            workspace_root=v_root,
        )

    if isinstance(v_file_path, list):
        if len(v_file_path) == 1:
            v_file_path = v_file_path[0]
        else:
            no_l0_batch, clean_batch_sec = _parse_no_l0_section(v_section)
            rendered_items: list[tuple[str, str]] = []
            any_exact = False
            brief_target: Path | None = None
            for item_path in v_file_path:
                is_virtual_item = item_path.strip().lower().startswith(("skill:", "library:", "domain:"))
                item_sec = v_section if is_virtual_item else (clean_batch_sec or None)
                item_out, item_exact, item_brief = _compress_single_target(
                    item_path,
                    item_sec,
                    v_dsv,
                    v_root,
                    v_filter,
                    include_brief=False,
                )
                rendered_items.append((item_path, item_out))
                if item_exact:
                    any_exact = True
                if brief_target is None and item_brief is not None:
                    brief_target = item_brief

            if any_exact:
                blocks_out: list[str] = []
                cur_bytes = 0
                n_items = len(rendered_items)
                for idx_item, (item_path, item_out) in enumerate(rendered_items):
                    blk = f"# === {item_path} ===\n{item_out}"
                    sep_b = 2 if blocks_out else 0
                    blk_b = len(blk.encode("utf-8"))
                    reserve_err = 0
                    if idx_item >= 1 and idx_item < n_items - 1:
                        nxt_err = f"\n\n# ERROR: Batch budget ({_DIR_MAX_BYTES} B) reached before '{v_file_path[idx_item + 1]}'; fetch remaining paths in a 2nd call."
                        reserve_err = len(nxt_err.encode("utf-8"))
                    if (idx_item == 0 and blk_b > _DIR_MAX_BYTES) or (
                        idx_item >= 1 and cur_bytes + sep_b + blk_b + reserve_err > _DIR_MAX_BYTES
                    ):
                        blocks_out.append(
                            f"# ERROR: Batch budget ({_DIR_MAX_BYTES} B) reached before '{item_path}'; fetch remaining paths in a 2nd call."
                        )
                        break
                    blocks_out.append(blk)
                    cur_bytes += sep_b + blk_b
                return "\n\n".join(blocks_out)

            pb_reserve = 0
            brief_enabled = (
                brief_target is not None
                and os.environ.get("COMPRESS_CONTEXT_BRIEF", "1").strip() != "0"
            )
            if brief_enabled:
                _d = str(Path(__file__).resolve().parent)
                if _d not in sys.path:
                    sys.path.insert(0, _d)
                import brief_helper
                if brief_helper.discover_playbook_docs(brief_target, v_root):
                    pb_reserve = 320
                else:
                    brief_enabled = False

            l0_prefix_hdr = "# === L0 Kernel Invariants (mandatory ancestor) ==="
            l0_split_re = re.compile(r"\n\n(# === (?:skill|library|domain):)")
            l0_banner = ""
            if not no_l0_batch:
                l0_indices = [
                    idx_i
                    for idx_i, (ip, io) in enumerate(rendered_items)
                    if ip.strip().lower().startswith(("skill:", "library:", "domain:"))
                    and not io.startswith("ERROR:")
                    and io.startswith(l0_prefix_hdr)
                    and l0_split_re.search(io)
                ]
                if len(l0_indices) >= 2:
                    first_out = rendered_items[l0_indices[0]][1]
                    m_first = l0_split_re.search(first_out)
                    assert m_first is not None
                    l0_banner = first_out[: m_first.start()]
                    for idx_i in l0_indices:
                        ip, io = rendered_items[idx_i]
                        m_split = l0_split_re.search(io)
                        assert m_split is not None
                        node_part = io[m_split.start() + 2 :]
                        rendered_items[idx_i] = (ip, node_part)

            # Deduplicate repeated library:<cat>/_policy blocks across batched library items
            policy_banners: list[str] = []
            seen_policy_hdrs: set[str] = set()
            pol_blk_re = re.compile(
                r"(?:^|\n\n)(# === library:[a-z0-9_-]+/_policy ===\n.*?)(?=\n\n# === |\Z)",
                re.S,
            )

            def _dedupe_pol(match: re.Match[str]) -> str:
                pol_blk = match.group(1)
                pol_hdr = pol_blk.splitlines()[0]
                if pol_hdr not in seen_policy_hdrs:
                    seen_policy_hdrs.add(pol_hdr)
                    policy_banners.append(pol_blk)
                return ""

            for idx_i, (ip, io) in enumerate(rendered_items):
                if not ip.strip().lower().startswith("library:") or io.startswith("ERROR:"):
                    continue
                io = pol_blk_re.sub(_dedupe_pol, io).lstrip("\n")
                low_ip = ip.strip().lower()
                hdr_candidates = [f"# === {low_ip} ==="]
                if low_ip == "library:upgrade-skill":
                    hdr_candidates.append("# === library:upgrade ===")
                stripped_inner = False
                for hc in hdr_candidates:
                    pat_inner = re.compile(rf"(^|\n\n){re.escape(hc)}\n", re.I)
                    new_io, n_sub = pat_inner.subn(r"\1", io, count=1)
                    if n_sub:
                        io = new_io.lstrip("\n")
                        stripped_inner = True
                        break
                if not stripped_inner and "/" not in ip:
                    io = re.sub(
                        r"(^|\n\n)# === library:[a-z0-9_-]+/[a-z0-9_-]+ ===\n",
                        r"\1",
                        io,
                        count=1,
                        flags=re.I,
                    ).lstrip("\n")
                rendered_items[idx_i] = (ip, io)
            for idx_i, (ip, io) in enumerate(rendered_items):
                if ip.strip().lower().startswith(("skill:", "domain:")) and not io.startswith("ERROR:"):
                    dup_hdr = f"# === {ip.strip().lower()} ===\n"
                    if io.lower().startswith(dup_hdr):
                        rendered_items[idx_i] = (ip, io[len(dup_hdr) :])

            banner_parts: list[str] = []
            if l0_banner:
                banner_parts.append(l0_banner)
            banner_parts.extend(policy_banners)
            top_banner = "\n\n".join(banner_parts)
            l0_reserve = (len(top_banner.encode("utf-8")) + 2) if top_banner else 0
            joined = _fit_batch_blocks(
                rendered_items,
                max(256, _DIR_MAX_BYTES - pb_reserve - l0_reserve),
            )
            if top_banner:
                joined = f"{top_banner}\n\n{joined}"
            if brief_enabled and brief_target is not None:
                _d = str(Path(__file__).resolve().parent)
                if _d not in sys.path:
                    sys.path.insert(0, _d)
                import brief_helper
                joined = brief_helper.append_auto_playbook_brief(
                    joined,
                    path_hint=brief_target,
                    workspace_root=v_root,
                    query=v_filter,
                    budget_cap=_DIR_MAX_BYTES,
                )
            return joined

    out_single, _, _ = _compress_single_target(
        v_file_path,
        v_section,
        v_dsv,
        v_root,
        v_filter,
        include_brief=True,
    )
    return out_single


if __name__ == "__main__":
    if len(sys.argv) > 1:
        import argparse

        _val_flags = {"-s", "--section", "-q", "--filter-query", "-w", "--workspace-root", "--impact"}
        raw_argv, folded_argv, i = sys.argv[1:], [], 0
        while i < len(raw_argv):
            tok = raw_argv[i]
            if (
                tok in _val_flags
                and i + 1 < len(raw_argv)
                and raw_argv[i + 1].startswith("-")
                and raw_argv[i + 1] not in _val_flags
                and raw_argv[i + 1] not in ("--no-dsv", "-h", "--help")
            ):
                folded_argv.append(f"{tok}={raw_argv[i + 1]}")
                i += 2
            else:
                folded_argv.append(tok)
                i += 1

        parser = argparse.ArgumentParser(prog="compress_context")
        parser.add_argument("file_path", nargs="*")
        parser.add_argument("-s", "--section", default=None)
        parser.add_argument("-q", "--filter-query", default=None)
        parser.add_argument("-w", "--workspace-root", default=None)
        parser.add_argument("--impact", default=None)
        parser.add_argument("--no-dsv", action="store_true")
        args = parser.parse_args(folded_argv)
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
        eff_section = f"--impact:{args.impact}" if args.impact is not None else args.section
        if not args.file_path:
            if args.impact is not None:
                fp_arg: str | list[str] = "."
            else:
                parser.error("the following arguments are required: file_path")
        else:
            fp_arg = args.file_path[0] if len(args.file_path) == 1 else args.file_path
        try:
            res = compress_context(
                file_path=fp_arg,
                section=eff_section,
                dsv_for_flat_lists=not args.no_dsv,
                workspace_root=args.workspace_root,
                filter_query=args.filter_query,
            )
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            sys.exit(1)
        print(res)
        has_err = res.startswith(("ERROR:", "# ERROR: Batch budget ")) or bool(
            re.search(r"(?:^|\n)(?:# === [^\n]+ ===\nERROR:|# ERROR: Batch budget )", res)
        )
        sys.exit(1 if has_err else 0)
    mcp.run()
