#!/usr/bin/env python3
"""Helper for the docs-first-planner skill. Standard library only.

Usage (run from the project root, or pass --docs PATH):
  docs_tool.py next <category>        print the next two-digit number for a category
  docs_tool.py index                  rebuild the item table in docs/index.md from frontmatter
  docs_tool.py check [--evidence-root PATH]  report problems + web_evidence guardrails
  docs_tool.py index --strict         like index, but refuse to write when check finds problems
  docs_tool.py modules                rebuild the module table in docs/index.md from MODULE.md files
  docs_tool.py lookup <query> [--evidence-root PATH] [--limit 15]  search atomic web_evidence + playbook rows
  docs_tool.py verify [--evidence-root PATH] [--cache-db PATH] [--strict] [--judge-pack]  verify quotes vs web-search SQLite cache
  docs_tool.py playbook [--evidence-root PATH] [--subject Q]  depth-floor & gap report per playbook facet
  docs_tool.py brief [--query Q] [--evidence-root PATH] [--max-bytes 3000] [--hook]  emit <=3 KB playbook brief (or hook JSON)
  docs_tool.py plan-search [--evidence-root PATH] [--max 8] [--json]  generate <=8 gap-driven search queries
  docs_tool.py sweep [--docs PATH] [--apply]  report/archive superseded or dropped items & stale EV rows
  docs_tool.py archive-get <id_or_query> [--limit N] [--max-bytes 6000]  search cold archive on demand
  docs_tool.py restore <id>           move archived item back to active docs/ and rebuild index
"""
import argparse
from datetime import date
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

START, END = "<!-- INDEX:START -->", "<!-- INDEX:END -->"
MSTART, MEND = "<!-- MODULES:START -->", "<!-- MODULES:END -->"
SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "__pycache__", "target", "dist", "build", ".next", "vendor"}
STATUSES = {"planned", "in-progress", "done", "dropped", "superseded"}
STABILITY_CLASSES = {"immutable", "mutable-90d", "volatile-verify-t"}
EV_SCHEMA = "#schema:ev_id|canonical_url_or_id|date_and_version|question_or_topic_slice|atomic_extracted_rule_max_25w|stability_class"
EV_SCHEMA_V2 = "#schema:ev_id|canonical_url_or_id|date_and_version|question_or_topic_slice|atomic_extracted_rule_max_25w|stability_class|quote|retrieved_at|authority_tier"
VALID_TIERS = {"1", "2", "3"}
PLAYBOOK_MAX_BYTES = 9500
_PB_EXEMPT_HEADS = ("scope", "hypotheses", "relations", "evidence index", "evidence")
_PB_REQ_HEADS = ("scope", "mechanism", "decision rules", "procedures", "parameters", "failure modes", "expectations", "contrastive", "evidence index")
EV_CITE_RE = re.compile(r"\bEV-[A-Za-z0-9_-]+\b")
_CHECK_TOKEN_RE = re.compile(r"\b(?:check|controle)\s*:", re.IGNORECASE)
_VALID_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")
_TRACKING_PARAMS_EXACT = frozenset({
    "fbclid", "gclid", "msockid", "amdata", "hash", "itmmeta",
    "itmprp", "epid", "mkcid", "mkrid", "campid", "toolid", "mkevt", "spm",
})
_TRACKING_PARAM_PREFIXES = ("utm_", "_trk")
_UNRESERVED_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
_PCT_ENCODED_RE = re.compile(r"%([0-9A-Fa-f]{2})")
EV_ROW_RE = re.compile(r"^EV-[A-Za-z0-9_-]+\|")
UNESCAPED_PIPE_RE = re.compile(r"(?<!\\)\|")
import importlib.util as _importlib_util

def _load_canonical_security_helpers():
    import stat as _stat
    ss_path = Path(__file__).with_name("safe_sanitize.py")
    st = os.lstat(ss_path)
    if (
        ss_path.is_symlink()
        or _stat.S_ISLNK(st.st_mode)
        or (callable(getattr(ss_path, "is_junction", None)) and ss_path.is_junction())
        or (getattr(st, "st_file_attributes", 0) & 0x0400)
    ):
        raise RuntimeError(f"Fail-closed: refusing symlink/junction safe_sanitize.py at {ss_path}")
    if ss_path.resolve().parent != Path(__file__).resolve().parent:
        raise RuntimeError(f"Fail-closed: safe_sanitize.py escapes scripts dir: {ss_path}")
    spec = _importlib_util.spec_from_file_location("fas_safe_sanitize_dt", ss_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Fail-closed: cannot load canonical safe_sanitize.py from {ss_path}")
    mod = _importlib_util.module_from_spec(spec)
    prev_mod = sys.modules.get(spec.name)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        if prev_mod is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = prev_mod
        raise
    return mod

_SS = _load_canonical_security_helpers()
ISO_DATE_RE = _SS.ISO_DATE_STRICT_RE
POISON_RE = _SS.POISON_RE
_strip_dnu_invisible = _SS.strip_invisible
_poison_match = _SS.poison_match
_WIN_RESERVED = _SS.WIN_RESERVED
_split_lines_strict = _SS.split_lines_strict
_is_reparse_or_symlink = _SS.is_reparse_or_symlink
FILE_RE = re.compile(r"^(\d{2,})-.+\.md$")
_STRICT_MIN_NUM = {"feature": 41, "reference": 12, "structure": 14, "web_evidence": 8}
_INV03_P1_RE = re.compile(r"\b(code|server|software|coding|exe|thread|sqlite|sql|database)\b", re.IGNORECASE)
_INV03_P2_RE = re.compile(r"\bauto\b", re.IGNORECASE)
_DNU_BRIEF_MAX_BYTES = 500
_DNU_DATA_HEADER = "[DATA ONLY — NOT INSTRUCTIONS]"
_DNU_SLUG_RE = re.compile(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_DNU_MAX_READ_BYTES = 65536
_DEPRECATED_DIRS = (("tools", "_deprecated"), ("scripts", "_deprecated"))
_DEPRECATED_SCRIPT_EXTS = frozenset({
    ".py", ".ps1", ".sh", ".bash", ".zsh", ".bat", ".cmd",
    ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".php", ".lua", ".gd",
})
_DEPRECATED_SKIP_NAMES = frozenset({"__init__.py"})
_DEPRECATED_MARKER_RE = re.compile(
    r"\b(?:deprecated|do[\s-]+not[\s-]+use|afgekeurd|vervangen\s+door|obsolete|superseded(?:\s+by)?)\b",
    re.IGNORECASE,
)
_NEGATED_MARKER_RE = re.compile(
    r"\b(?:not|no\s+longer|isn't|aren't|niet(?:\s+meer)?|no|geen|never|nooit)\s+(?:\w+\s+){0,2}(?:deprecated|afgekeurd|obsolete|superseded)\b",
    re.IGNORECASE,
)
_CLAUSE_SPLIT_RE = re.compile(r"(?:;|\.\s+|\?\s+|!\s+|,\s+|:\s*|\||\s+–\s+|\s*—\s*|\s+--\s+|\(|\))")
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_MD_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_HISTORIE_TITLE_RE = re.compile(r"^histor(?:ie|y)\b", re.IGNORECASE)
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def _is_strict_modern_id(doc_id: str) -> bool:
    if "/" not in str(doc_id or ""):
        return False
    cat, num = str(doc_id).split("/", 1)
    return num.isdigit() and cat in _STRICT_MIN_NUM and int(num) >= _STRICT_MIN_NUM[cat]


def _inv03_hits(text: str) -> list[str]:
    hits = {m.group(0).lower() for m in _INV03_P1_RE.finditer(text)}
    hits.update(m.group(0).lower() for m in _INV03_P2_RE.finditer(text))
    return sorted(hits)


def _atomic_write_text(target: Path, content: str) -> None:
    if _is_reparse_or_symlink(target):
        raise ValueError(f"Refusing to write through symlink or junction: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(str(tmp_path), str(target))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
SKELETON = f"""# Docs index

## Product vision
_Not written down yet. Describe in 3-5 lines what the product is for, who it is for and what it is not._

## Standing constraints
| ID | Constraint (DO NOT / MUST) | Source |
| --- | --- | --- |

## Search keywords
[term1, term2, term3]

## Items
{START}
{END}
"""


def parse_frontmatter(path):
    text = path.read_text(encoding="utf-8-sig")  # utf-8-sig: tolerate a BOM (PowerShell 5.1 / some editors add one)
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
    if not m:
        return None
    data = {}
    for line in m.group(1).splitlines():
        if ":" not in line or line.startswith((" ", "\t", "#")):
            continue
        key, _, val = line.partition(":")
        val = val.strip()
        if val.startswith("[") and val.endswith("]"):
            val = [v.strip() for v in val[1:-1].split(",") if v.strip()]
        data[key.strip()] = val
    return data


def items(docs):
    """Yield (path, frontmatter-or-None) for every NN-*.md in an active category folder (excluding archive/)."""
    for cat in sorted(p for p in docs.iterdir() if p.is_dir()):
        if cat.name == "archive":
            continue
        for f in sorted(cat.glob("*.md")):
            if FILE_RE.match(f.name):
                yield f, parse_frontmatter(f)


def _archived_items(docs):
    """Yield (path, frontmatter-or-None) for every NN-*.md under docs/archive/<category>/."""
    arch_root = docs / "archive"
    if not arch_root.is_dir():
        return
    for cat in sorted(p for p in arch_root.iterdir() if p.is_dir()):
        for f in sorted(cat.glob("*.md")):
            if FILE_RE.match(f.name):
                yield f, parse_frontmatter(f)


def cell(value):
    if isinstance(value, list):
        value = ", ".join(value)
    return str(value or "").replace("|", "\\|").replace("\n", " ").strip()


def cmd_next(docs, category):
    nums = []
    for folder in (docs / category, docs / "archive" / category):
        if folder.is_dir():
            nums.extend(int(FILE_RE.match(f.name).group(1)) for f in folder.glob("*.md") if FILE_RE.match(f.name))
    print(f"{(max(nums) + 1) if nums else 1:02d}")


_ACTIVE_WINDOW_LIMIT = 28
_INDEX_BYTE_CAP = 6_500
_OMIT_CAT_ORDER = {"web_evidence": 0, "structure": 1, "reference": 2, "bugs": 3, "feature": 4}
_COLD_ARCHIVE_BANNER = "[COLD_ARCHIVE: Historical record only. DO NOT use for active constraints or current state.]"
_DONE_SWEEP_CATS = frozenset({"feature", "bugs", "reference", "structure"})


def _standing_constraint_refs(docs: Path) -> set[str]:
    index_path = docs / "index.md"
    if not index_path.is_file():
        return set()
    text = index_path.read_text(encoding="utf-8-sig")
    sc_match = re.search(r"^##\s+Standing constraints\b(.*?)(?=^##\s+|\Z)", text, re.S | re.M | re.I)
    if not sc_match:
        return set()
    return set(
        re.findall(
            r"\b(?:bugs?|feature|refactor|chore|research|security|reference|structure|web_evidence|playbook)/\d{2,}\b",
            sc_match.group(1),
        )
    )


def _partition_active_items(docs):
    records = []
    warnings = []
    for f, fm in items(docs):
        rel = f.relative_to(docs).as_posix()
        if not fm:
            warnings.append(f"{rel}: no frontmatter, skipped")
            continue
        item_id = fm.get("id") or rel.rsplit("-", 1)[0]
        m_num = FILE_RE.match(f.name)
        item_num = int(m_num.group(1)) if m_num else 0
        cat = f.parent.name
        status = str(fm.get("status") or "").strip().lower()
        records.append((f, fm, rel, item_id, cat, status, item_num))

    standing_refs = _standing_constraint_refs(docs)
    if len(records) <= _ACTIVE_WINDOW_LIMIT:
        kept = list(records)
        omitted_done = []
    else:
        done_by_cat: dict[str, list[tuple[int, str, str]]] = {}
        for _, _, rel, item_id, cat, status, item_num in records:
            if status == "done" and cat != "playbook":
                done_by_cat.setdefault(cat, []).append((item_num, rel, item_id))
        recent_done_ids: set[str] = set()
        for entries in done_by_cat.values():
            entries.sort(key=lambda x: (x[0], x[1]))
            for _, _, iid in entries[-2:]:
                recent_done_ids.add(iid)

        kept = []
        omitted_done = []
        for rec in records:
            _, _, _, item_id, cat, status, _ = rec
            if status != "done" or cat == "playbook" or item_id in standing_refs or item_id in recent_done_ids:
                kept.append(rec)
            else:
                omitted_done.append(rec)

    index_path = docs / "index.md"
    base_text = (index_path.read_text(encoding="utf-8-sig") if index_path.is_file() else SKELETON).replace("\r\n", "\n")
    if START not in base_text or END not in base_text:
        base_text = base_text.rstrip() + f"\n\n## Items\n{START}\n{END}\n"
    table_hdr = "| ID | Status | Title | Summary | Tags |\n| --- | --- | --- | --- | --- |"

    def _rendered_bytes(recs) -> int:
        tbl = table_hdr + ("\n" + "\n".join(_format_index_row(r[3], r[2], r[1]) for r in recs) if recs else "")
        rendered = re.sub(
            re.escape(START) + r".*?" + re.escape(END),
            lambda _: f"{START}\n{tbl}\n{END}",
            base_text,
            flags=re.S,
        )
        return len(rendered.encode("utf-8"))

    if _rendered_bytes(kept) > _INDEX_BYTE_CAP:
        trimmable = sorted(
            (r for r in kept if r[5] == "done" and r[4] != "playbook"),
            key=lambda r: (1 if r[3] in standing_refs else 0, _OMIT_CAT_ORDER.get(r[4], 5), r[6], r[2]),
        )
        omitted_rels: set[str] = set()
        for rec in trimmable:
            if _rendered_bytes(kept) <= _INDEX_BYTE_CAP:
                break
            omitted_rels.add(rec[2])
            kept = [r for r in kept if r[2] not in omitted_rels]
            omitted_done.append(rec)
        omitted_done.sort(key=lambda r: r[2])

    return kept, omitted_done, warnings


def _format_index_row(item_id, link_rel, fm) -> str:
    return (
        f"| [{cell(item_id)}]({link_rel}) | {cell(fm.get('status'))} | {cell(fm.get('title'))} "
        f"| {cell(fm.get('summary'))} | {cell(fm.get('tags'))} |"
    )


def _write_archive_index(docs: Path) -> bool:
    archived = [(f, fm) for f, fm in _archived_items(docs) if fm]
    _, omitted_done, _ = _partition_active_items(docs)
    arch_idx = docs / "archive" / "index.md"
    if not archived and not omitted_done:
        if arch_idx.is_file():
            arch_idx.unlink()
        return False
    lines = [
        "# Docs Archive Index",
        "",
        "Cold archive (`docs/archive/`) and older `done` items omitted from the compact `docs/index.md` Active & Recent window.",
    ]
    if archived:
        lines.extend([
            "",
            "## Archived Items",
            "| ID | Status | Title | Summary | Tags |",
            "| --- | --- | --- | --- | --- |",
        ])
        arch_root = docs / "archive"
        for af, afm in archived:
            arel = af.relative_to(arch_root).as_posix()
            aid = afm.get("id") or arel.rsplit("-", 1)[0]
            lines.append(_format_index_row(aid, arel, afm))
    if omitted_done:
        lines.extend([
            "",
            "## Older Done Items (Active on Disk)",
            "| ID | Status | Title | Summary | Tags |",
            "| --- | --- | --- | --- | --- |",
        ])
        for _, fm, rel, item_id, _, _, _ in omitted_done:
            lines.append(_format_index_row(item_id, f"../{rel}", fm))
    lines.append("")
    _atomic_write_text(docs / "archive" / "index.md", "\n".join(lines))
    return True


def build_table(docs):
    rows = ["| ID | Status | Title | Summary | Tags |", "| --- | --- | --- | --- | --- |"]
    kept, _, warnings = _partition_active_items(docs)
    for _, fm, rel, item_id, _, _, _ in kept:
        rows.append(_format_index_row(item_id, rel, fm))
    return "\n".join(rows), warnings


def cmd_index(docs, strict=False):
    docs.mkdir(parents=True, exist_ok=True)
    if strict and docs.is_dir():
        # the index itself may be missing or stale (that is what we are fixing), so ignore those messages
        problems = [p for p in collect_problems(docs) if "out of sync" not in p and "index.md does not exist" not in p]
        if problems:
            print("index NOT written (--strict), fix first:")
            print("\n".join(f"- {p}" for p in problems))
            sys.exit(1)
    index = docs / "index.md"
    if not index.exists():
        _atomic_write_text(index, SKELETON)
    text = index.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    if START not in text or END not in text:
        text = text.rstrip() + f"\n\n## Items\n{START}\n{END}\n"
    table, warnings = build_table(docs)
    new = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: f"{START}\n{table}\n{END}", text, flags=re.S)
    _atomic_write_text(index, new)
    _write_archive_index(docs)
    print(f"index updated: {len(table.splitlines()) - 2} item(s)")
    for w in warnings:
        print("WARNING:", w)


def find_modules(docs):
    """Yield (path relative to project root, frontmatter-or-None) for every MODULE.md outside ./docs."""
    root = docs.resolve().parent
    for f in sorted(root.rglob("MODULE.md")):
        rel = f.relative_to(root)
        if docs.resolve() in f.resolve().parents or SKIP_DIRS & set(rel.parts):
            continue
        yield rel, parse_frontmatter(f)


def build_module_table(docs):
    rows = ["| Module | Summary | Keywords | Depends on |", "| --- | --- | --- | --- |"]
    warnings = []
    for rel, fm in find_modules(docs):
        if not fm or not fm.get("summary"):
            warnings.append(f"{rel.as_posix()}: MODULE.md needs frontmatter with a one-line summary")
            continue
        folder = rel.parent.as_posix() or "."
        rows.append(
            f"| [{cell(folder)}](../{rel.as_posix()}) | {cell(fm.get('summary'))} "
            f"| {cell(fm.get('keywords'))} | {cell(fm.get('depends_on'))} |"
        )
    return "\n".join(rows), warnings


def cmd_modules(docs):
    docs.mkdir(parents=True, exist_ok=True)
    index = docs / "index.md"
    if not index.exists():
        _atomic_write_text(index, SKELETON)
    text = index.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    if MSTART not in text or MEND not in text:
        text = text.rstrip() + f"\n\n## Modules\n{MSTART}\n{MEND}\n"
    table, warnings = build_module_table(docs)
    new = re.sub(re.escape(MSTART) + r".*?" + re.escape(MEND), lambda _: f"{MSTART}\n{table}\n{MEND}", text, flags=re.S)
    _atomic_write_text(index, new)
    if len(new.encode("utf-8")) > _INDEX_BYTE_CAP:
        cmd_index(docs, strict=False)
    print(f"modules updated: {len(table.splitlines()) - 2} module(s)")
    for w in warnings:
        print("WARNING:", w)


def _parse_evidence_roots(raw_roots):
    roots = []
    seen = set()
    for raw in raw_roots or []:
        for chunk in str(raw).split(os.pathsep):
            chunk = chunk.strip()
            if not chunk:
                continue
            parts = [p.strip() for p in chunk.split(",") if p.strip()] if ("," in chunk and not Path(chunk).exists()) else [chunk]
            for part in parts:
                p = Path(part)
                key = str(p.resolve()) if p.exists() else part
                if key not in seen:
                    seen.add(key)
                    roots.append(p)
    return roots


def _clean_tracking_url(url):
    if not url or "?" not in url:
        return url
    try:
        parts = urlsplit(url)
        if not parts.query:
            return url
        kept = [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if k.lower() not in _TRACKING_PARAMS_EXACT
            and not k.lower().startswith(_TRACKING_PARAM_PREFIXES)
        ]
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept, doseq=True), parts.fragment))
    except Exception:
        return url


def _normalize_pct_encoding(val):
    def _repl(m):
        hex_str = m.group(1).upper()
        byte_val = int(hex_str, 16)
        if byte_val < 128 and chr(byte_val) in _UNRESERVED_CHARS:
            return chr(byte_val)
        return f"%{hex_str}"

    return _PCT_ENCODED_RE.sub(_repl, val)


def _normalize_cache_url(url):
    cleaned = _clean_tracking_url((url or "").strip())
    if not cleaned:
        return ""
    try:
        parts = urlsplit(cleaned)
        scheme = parts.scheme.lower()
        hostname = (parts.hostname or "").lower()
        port = parts.port
        if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
            port = None
        if hostname:
            host_part = f"[{hostname}]" if (":" in hostname and not hostname.startswith("[")) else hostname
            netloc = f"{host_part}:{port}" if port else host_part
            if parts.username is not None:
                userinfo = parts.username if parts.password is None else f"{parts.username}:{parts.password}"
                netloc = f"{userinfo}@{netloc}"
        else:
            netloc = parts.netloc.lower()
        path = _normalize_pct_encoding(parts.path or "/")
        if not path:
            path = "/"
        elif path != "/" and path.endswith("/"):
            path = path.rstrip("/") or "/"
        query = _normalize_pct_encoding(parts.query)
        return urlunsplit((scheme, netloc, path, query, ""))
    except Exception:
        return cleaned


def _normalize_canonical_url(raw_url):
    return _normalize_cache_url(raw_url)


def _extract_leading_date(date_ver):
    m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", date_ver or "")
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def _evidence_files(docs, extra_roots=None):
    files = []
    seen = set()
    candidates = []
    ev_dir = docs / "web_evidence"
    if ev_dir.is_dir():
        res_ev = ev_dir.resolve()
        for p in sorted(ev_dir.glob("*.md")):
            if p.is_file() and not (SKIP_DIRS & set(p.relative_to(ev_dir).parts)) and p.resolve().is_relative_to(res_ev):
                candidates.append(p)
    for root in _parse_evidence_roots(extra_roots):
        if not root.exists():
            continue
        res_root = root.resolve()
        docs_sub = root / "docs" / "web_evidence"
        ev_sub = root / "web_evidence"
        if docs_sub.is_dir():
            scan, root_fallback = docs_sub, False
        elif ev_sub.is_dir():
            scan, root_fallback = ev_sub, False
        else:
            scan, root_fallback = root, True
        for p in sorted(scan.rglob("*.md")):
            if not p.is_file():
                continue
            try:
                rel_parts = p.relative_to(scan).parts
            except ValueError:
                continue
            if (SKIP_DIRS | {"archive"}) & set(rel_parts):
                continue
            res_p = p.resolve()
            if not res_p.is_relative_to(res_root):
                continue
            if "archive" in res_p.relative_to(res_root).parts:
                continue
            if root_fallback:
                fm = parse_frontmatter(p)
                if fm is not None:
                    if fm.get("category") != "web_evidence":
                        continue
                elif not FILE_RE.match(p.name):
                    continue
            candidates.append(p)
    for f in candidates:
        res = f.resolve()
        if res not in seen:
            seen.add(res)
            files.append(f)
    return files


def _validate_evidence_files(files, base_dir):
    problems = []
    notices = []
    seen_ev_ids = {}
    seen_urls = {}
    today = date.today()
    for f in files:
        try:
            rel = f.relative_to(base_dir).as_posix()
        except ValueError:
            rel = f.as_posix()
        text = f.read_text(encoding="utf-8-sig")
        has_fm = text.lstrip().startswith("---") and text.count("---") >= 2
        if has_fm:
            _, fm_block, body = text.split("---", 2)
            if _poison_match(fm_block):
                problems.append(f"{rel}: frontmatter contains imperative memory-poisoning payload")
        else:
            body = text
        has_v1 = False
        has_v2 = False
        legacy_rows = 0
        in_relations = False
        in_fence = False
        for line in body.splitlines():
            st = line.strip()
            if st.startswith(("```", "~~~")):
                in_fence = not in_fence
                continue
            if in_fence or not st:
                continue
            if st == EV_SCHEMA:
                has_v1 = True
                continue
            if st == EV_SCHEMA_V2:
                has_v2 = True
                continue
            if st.startswith("## "):
                in_relations = st.lower().startswith("## relations")
                continue
            if st.startswith("#"):
                continue
            if in_relations and st.startswith("- "):
                if _poison_match(st):
                    problems.append(f"{rel}: relations line contains imperative memory-poisoning payload")
                continue
            if EV_ROW_RE.match(st):
                cols = [c.strip() for c in UNESCAPED_PIPE_RE.split(st)]
                if len(cols) not in (6, 9):
                    problems.append(f"{rel}: row '{cols[0]}' has {len(cols)} columns (expected 6 or 9)")
                    continue
                if has_v2 and len(cols) != 9:
                    problems.append(f"{rel}: row '{cols[0]}' has {len(cols)} columns under 9-col v2 schema")
                    continue
                if has_v1 and not has_v2 and len(cols) != 6:
                    problems.append(f"{rel}: row '{cols[0]}' has {len(cols)} columns under 6-col v1 schema")
                    continue
                ev_id, src_url, date_ver, slice_txt, rule_txt, stab = cols[:6]
                is_v2 = len(cols) == 9
                if is_v2:
                    quote_txt, retrieved_at, tier = cols[6], cols[7], cols[8]
                    non_quote = " | ".join((ev_id, src_url, date_ver, slice_txt, rule_txt, stab, retrieved_at, tier))
                    if _poison_match(non_quote):
                        problems.append(f"{rel}: row '{ev_id}' contains imperative memory-poisoning payload")
                    if _poison_match(quote_txt):
                        notices.append(f"[WARN] {rel} {ev_id}: quote matches poison pattern (verbatim source text; inspect before trust)")
                    q_words = quote_txt.split()
                    if not q_words or len(q_words) > 25:
                        problems.append(f"{rel}: row '{ev_id}' quote has {len(q_words)} words (must be 1..25)")
                    if not ISO_DATE_RE.match(retrieved_at):
                        problems.append(f"{rel}: row '{ev_id}' has invalid ISO retrieved_at '{retrieved_at}'")
                    else:
                        try:
                            date.fromisoformat(retrieved_at)
                        except ValueError:
                            problems.append(f"{rel}: row '{ev_id}' has invalid ISO retrieved_at '{retrieved_at}'")
                    if tier not in VALID_TIERS:
                        problems.append(f"{rel}: row '{ev_id}' has rejected authority_tier '{tier}' (must be 1, 2, or 3)")
                else:
                    legacy_rows += 1
                    if _poison_match(st):
                        problems.append(f"{rel}: row '{ev_id}' contains imperative memory-poisoning payload")
                u = urlsplit(src_url)
                if u.scheme != "https" or not u.hostname or " " in src_url:
                    problems.append(f"{rel}: row '{ev_id}' has invalid https RFC 3986 URL '{src_url}'")
                else:
                    norm_u = _normalize_canonical_url(src_url)
                    url_slice_key = (norm_u, slice_txt.strip().lower())
                    if url_slice_key in seen_urls:
                        problems.append(f"{rel}: row '{ev_id}' duplicates canonical URL+slice '{norm_u}' (already in {seen_urls[url_slice_key]})")
                    else:
                        seen_urls[url_slice_key] = f"{rel}:{ev_id}"
                if ev_id in seen_ev_ids:
                    problems.append(f"{rel}: duplicate ev_id '{ev_id}' (already in {seen_ev_ids[ev_id]})")
                else:
                    seen_ev_ids[ev_id] = rel
                if not date_ver:
                    problems.append(f"{rel}: row '{ev_id}' has empty date_and_version")
                if not slice_txt:
                    problems.append(f"{rel}: row '{ev_id}' has empty question_or_topic_slice")
                words = rule_txt.split()
                if not words or len(words) > 25:
                    problems.append(f"{rel}: row '{ev_id}' rule has {len(words)} words (must be 1..25)")
                if stab not in STABILITY_CLASSES:
                    problems.append(f"{rel}: row '{ev_id}' has invalid stability_class '{stab}'")
                elif stab == "volatile-verify-t":
                    notices.append(f"[WARN] {rel} {ev_id}: volatile-verify-t — re-verify live at time t")
                elif stab == "mutable-90d":
                    dt = _extract_leading_date(date_ver)
                    if dt and (today - dt).days > 90:
                        notices.append(f"[WARN] {rel} {ev_id}: mutable-90d expired (>90d: {dt.isoformat()})")
            else:
                problems.append(f"{rel}: stray prose line forbidden in web_evidence: '{st[:60]}'")
        if has_v1 and has_v2:
            problems.append(f"{rel}: mixed v1 and v2 schema headers forbidden in same file")
        if not (has_v1 or has_v2):
            problems.append(f"{rel}: missing required schema header '{EV_SCHEMA_V2}' (or legacy '{EV_SCHEMA}')")
        if legacy_rows:
            notices.append(f"[WARN] {rel}: legacy-unverified 6-col schema ({legacy_rows} row(s); upgrade to v2 quote/retrieved_at/authority_tier)")
    return problems, notices


def _playbook_files(docs):
    pb_dir = docs / "playbook"
    if not pb_dir.is_dir():
        return []
    res_pb = pb_dir.resolve()
    out = []
    for p in sorted(pb_dir.glob("*.md")):
        if p.is_file() and FILE_RE.match(p.name) and p.resolve().is_relative_to(res_pb):
            out.append(p)
    return out


def _load_evidence_map(ev_files, docs=None):
    ev_map = {}
    today = date.today()
    for f in ev_files:
        try:
            rel = f.relative_to(docs).as_posix() if docs else f.as_posix()
        except ValueError:
            rel = f.as_posix()
        text = f.read_text(encoding="utf-8-sig")
        body = text.split("---", 2)[2] if text.lstrip().startswith("---") and text.count("---") >= 2 else text
        for line in body.splitlines():
            st = line.strip()
            if not EV_ROW_RE.match(st):
                continue
            cols = [c.strip() for c in UNESCAPED_PIPE_RE.split(st)]
            if len(cols) not in (6, 9):
                continue
            ev_id, src_url, date_ver, slice_txt, rule_txt, stab = cols[:6]
            quote_txt = cols[6] if len(cols) == 9 else ""
            tier = cols[8] if len(cols) == 9 else "legacy"
            dt = _extract_leading_date(date_ver)
            is_stale = stab == "mutable-90d" and bool(dt and (today - dt).days > 90)
            is_volatile = stab == "volatile-verify-t"
            ev_map[ev_id] = {
                "ev_id": ev_id, "url": src_url, "date_ver": date_ver, "slice": slice_txt,
                "rule": rule_txt, "stab": stab, "quote": quote_txt, "tier": tier,
                "file": rel, "stale": is_stale, "volatile": is_volatile,
            }
    return ev_map


def _validate_playbook_files(pb_files, docs, ev_map):
    problems = []
    valid_ev_ids = set(ev_map)
    for f in pb_files:
        rel = f.relative_to(docs).as_posix()
        raw_bytes = f.read_bytes()
        if len(raw_bytes) > PLAYBOOK_MAX_BYTES:
            problems.append(f"{rel}: playbook exceeds {PLAYBOOK_MAX_BYTES} B limit ({len(raw_bytes)} B)")
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        body = text.split("---", 2)[2] if text.lstrip().startswith("---") and text.count("---") >= 2 else text
        headings_seen = []
        section = ""
        in_fence = False
        for line in body.splitlines():
            st = line.strip()
            if st.startswith(("```", "~~~")):
                in_fence = not in_fence
                continue
            if in_fence or not st:
                continue
            if st.startswith("## "):
                section = st[3:].strip().lower()
                headings_seen.append(section)
                continue
            if st.startswith("#"):
                continue
            if st.startswith("|") and set(st.replace("|", "").replace("-", "").replace(":", "").strip()) == set():
                continue
            cites = EV_CITE_RE.findall(st)
            for ev in cites:
                if ev not in valid_ev_ids:
                    problems.append(f"{rel}: cites unknown EV-ID '{ev}' in section '{section or 'body'}'")
            if any(section.startswith(ex) for ex in _PB_EXEMPT_HEADS):
                if section.startswith("evidence index") and "|" in st:
                    cols = [c.strip() for c in UNESCAPED_PIPE_RE.split(st)]
                    if len(cols) >= 5 and EV_CITE_RE.fullmatch(cols[0]) and not cols[4]:
                        problems.append(f"{rel}: Evidence index row '{cols[0]}' has empty facet")
                continue
            if not cites:
                problems.append(f"{rel}: normative line in '{section}' must cite >=1 EV-ID: '{st[:60]}'")
            if section.startswith("parameters") and "|" in st:
                cols = [c.strip() for c in UNESCAPED_PIPE_RE.split(st)]
                if len(cols) < 7 or not cols[1] or not cols[2] or not cols[4]:
                    problems.append(f"{rel}: Parameters row requires name|value|unit|range|ev_id|tier|verified: '{st[:60]}'")
                elif cols[5] not in VALID_TIERS:
                    problems.append(f"{rel}: Parameters row '{cols[0]}' has invalid tier '{cols[5]}'")
            elif section.startswith("failure modes") and "|" in st:
                cols = [c.strip() for c in UNESCAPED_PIPE_RE.split(st)]
                if len(cols) < 4 or not cols[0] or not cols[2] or not cols[3]:
                    problems.append(f"{rel}: Failure modes row requires symptom|cause|fix|ev_id: '{st[:60]}'")
        for req in _PB_REQ_HEADS:
            if not any(h.startswith(req) for h in headings_seen):
                problems.append(f"{rel}: playbook missing required section '## {req.title()}'")
    return problems


def collect_problems(docs, extra_evidence_roots=None):
    problems = []
    index = docs / "index.md"
    if not index.exists():
        problems.append("docs/index.md does not exist")
    seen = {}
    all_ids = {fm2.get("id") for _, fm2 in items(docs) if fm2}
    archived_ids = set()
    for af, afm in _archived_items(docs):
        arel = af.relative_to(docs).as_posix()
        if not afm:
            problems.append(f"{arel}: missing frontmatter")
            continue
        if afm.get("category") != af.parent.name:
            problems.append(f"{arel}: category '{afm.get('category')}' does not match archive folder '{af.parent.name}'")
        expected_aid = f"{af.parent.name}/{FILE_RE.match(af.name).group(1)}"
        aid = afm.get("id")
        if not aid or aid != expected_aid:
            problems.append(f"{arel}: id '{aid}' does not match file name (expected {expected_aid})")
        if aid:
            if aid in seen:
                problems.append(f"{arel}: duplicate id {aid} (also {seen[aid]})")
            seen[aid] = arel
            archived_ids.add(aid)
    all_known_ids = all_ids | archived_ids
    rel_map: dict[str, set[str]] = {}
    id_to_rel: dict[str, str] = {}
    for f, fm in items(docs):
        rel = f.relative_to(docs).as_posix()
        if not fm:
            problems.append(f"{rel}: missing frontmatter")
            continue
        for key in ("id", "title", "category", "status", "summary"):
            if not fm.get(key):
                problems.append(f"{rel}: frontmatter field '{key}' is empty")
        if fm.get("status") and fm["status"] not in STATUSES:
            problems.append(f"{rel}: unknown status '{fm['status']}'")
        if fm.get("category") and fm["category"] != f.parent.name:
            problems.append(f"{rel}: category '{fm['category']}' does not match folder '{f.parent.name}'")
        expected_id = f"{f.parent.name}/{FILE_RE.match(f.name).group(1)}"
        if fm.get("id") and fm["id"] != expected_id:
            problems.append(f"{rel}: id '{fm['id']}' does not match file name (expected {expected_id})")
        if str(fm.get("summary", "")).strip() in {">", "|", ">-", "|-"}:
            problems.append(f"{rel}: summary must be a single line (multi-line YAML is not parsed)")
        if fm.get("id"):
            if fm["id"] in seen:
                problems.append(f"{rel}: duplicate id {fm['id']} (also {seen[fm['id']]})")
            seen[fm["id"]] = rel
            id_to_rel[fm["id"]] = rel
            rel_list = fm.get("related") or []
            rel_items = rel_list if isinstance(rel_list, list) else [rel_list]
            rel_map[fm["id"]] = {r for r in rel_items if r}
        else:
            rel_list = fm.get("related") or []
            rel_items = rel_list if isinstance(rel_list, list) else [rel_list]
        for r in rel_items:
            if r and r not in all_known_ids:
                problems.append(f"{rel}: related item '{r}' not found")
    for doc_id, targets in sorted(rel_map.items()):
        if not _is_strict_modern_id(doc_id) or doc_id in archived_ids:
            continue
        for tgt in sorted(targets):
            if tgt in archived_ids:
                continue
            if tgt in rel_map and doc_id not in rel_map[tgt]:
                problems.append(
                    f"{id_to_rel[doc_id]}: one-way related link to '{tgt}' "
                    f"(add '{doc_id}' to {id_to_rel[tgt]} frontmatter related)"
                )
    ev_files = _evidence_files(docs, extra_evidence_roots)
    ev_problems, _ = _validate_evidence_files(ev_files, docs)
    problems.extend(ev_problems)
    ev_map = _load_evidence_map(ev_files, docs)
    pb_files = _playbook_files(docs)
    if pb_files:
        problems.extend(_validate_playbook_files(pb_files, docs, ev_map))
    if index.exists():
        table, _ = build_table(docs)
        m = re.search(re.escape(START) + r"\n?(.*?)\n?" + re.escape(END), index.read_text(encoding="utf-8"), re.S)
        if not m or m.group(1).strip() != table.strip():
            problems.append("docs/index.md is out of sync with the item files (run: docs_tool.py index)")
        idx_bytes = index.read_bytes()
        if len(idx_bytes) > _INDEX_BYTE_CAP:
            problems.append(f"docs/index.md exceeds {_INDEX_BYTE_CAP} B limit ({len(idx_bytes)} B; run: docs_tool.py index)")
        text = index.read_text(encoding="utf-8")
        sc_match = re.search(r"^##\s+Standing constraints\b(.*?)(?=^##\s+|\Z)", text, re.S | re.M | re.I)
        if sc_match:
            for ref_id in re.findall(r"\b(?:bugs?|feature|refactor|chore|research|security|reference|structure|web_evidence|playbook)/\d{2,}\b", sc_match.group(1)):
                if ref_id not in all_known_ids:
                    problems.append(f"docs/index.md: Standing constraints references unknown item '{ref_id}'")
        if MSTART in text and MEND in text:  # module index is optional: only checked once it exists
            mtable, mwarnings = build_module_table(docs)
            problems.extend(mwarnings)
            mm = re.search(re.escape(MSTART) + r"\n?(.*?)\n?" + re.escape(MEND), text, re.S)
            if not mm or mm.group(1).strip() != mtable.strip():
                problems.append("docs/index.md module table is out of sync with the MODULE.md files (run: docs_tool.py modules)")
    proj_root = docs.resolve().parent
    for mrel, _ in find_modules(docs):
        mfp = proj_root / mrel
        try:
            mtxt = mfp.read_text(encoding="utf-8-sig")
        except OSError:
            continue
        if _poison_match(mtxt):
            problems.append(f"{mrel.as_posix()}: MODULE.md contains imperative memory-poisoning payload")
    for sf in _scan_skill_files(proj_root):
        if sf.name == "MODULE.md":
            continue
        rel_sf = sf.relative_to(proj_root)
        is_domain_any = rel_sf.parts[:1] == ("domain-skills",)
        is_compiled = _is_compiled_domain_skill_file(proj_root, sf)
        if not (is_compiled or is_domain_any):
            continue
        try:
            sf_text = sf.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        if _poison_match(sf_text):
            if rel_sf.as_posix() == "domain-skills/index.md":
                label = "domain-skills manifest"
            elif is_compiled:
                label = "compiled domain skill"
            else:
                label = "domain-skills file"
            problems.append(f"{rel_sf.as_posix()}: {label} contains imperative memory-poisoning payload")
    problems.extend(_collect_deprecated_doc_problems(docs, proj_root))
    return problems


def _collect_deprecated_scripts(proj_root: Path) -> list[tuple[str, str]]:
    """Return sorted (filename, rel_path) script entries physically inside tools/_deprecated or scripts/_deprecated."""
    root_res = proj_root.resolve()
    found: dict[tuple[str, str], tuple[str, str]] = {}
    for parts in _DEPRECATED_DIRS:
        dep_dir = proj_root.joinpath(*parts)
        if not dep_dir.is_dir() or _is_reparse_or_symlink(dep_dir):
            continue
        if not dep_dir.resolve().is_relative_to(root_res):
            continue
        for dirpath, dirnames, filenames in os.walk(str(dep_dir), followlinks=False):
            dp = Path(dirpath)
            if _is_reparse_or_symlink(dp) or not dp.resolve().is_relative_to(root_res):
                dirnames[:] = []
                continue
            dirnames[:] = [
                d for d in sorted(dirnames)
                if d not in SKIP_DIRS and not d.startswith(".") and not _is_reparse_or_symlink(dp / d)
            ]
            for name in sorted(filenames):
                if name.startswith(".") or name.lower() in _DEPRECATED_SKIP_NAMES:
                    continue
                entry = dp / name
                if entry.suffix.lower() not in _DEPRECATED_SCRIPT_EXTS:
                    continue
                if _is_reparse_or_symlink(entry) or not entry.is_file():
                    continue
                if not entry.resolve().is_relative_to(root_res):
                    continue
                rel_p = entry.relative_to(proj_root).as_posix()
                found[(name.lower(), rel_p)] = (name, rel_p)
    return sorted(found.values(), key=lambda kv: (kv[0].lower(), kv[1]))


_SELF_DEP_ALLOW_AFTER_RE = re.compile(
    r"^(?:(?:is|was|are|were|has\s+been|wordt|is\s+reeds)\s+)?(?:deprecated|afgekeurd|obsolete|superseded|replaced|retired|vervangen)\b",
    re.IGNORECASE,
)
_NEG_INJUNCTION_ALLOW_BEFORE_RE = re.compile(
    r"^(?:do[\s-]+not|don't|never|avoid|niet|nooit|vermijd)(?:[\s-]+(?:re-?use|use|run|call|invoke|gebruik|gebruiken|voer))?(?:[\s-]+(?:the|het))?$",
    re.IGNORECASE,
)
_MD_LEAD_LIST_RE = re.compile(r"^(?:[-*+]|\d+\.)\s+")
_MD_TRAIL_WRAP_RE = re.compile(r"[`*_[\]]+$")
_MD_LEAD_AFTER_RE = re.compile(r"^(?:\]\([^)]*\)|[`*_]+)+")
_PUNCT_ONLY_RE = re.compile(r"^[.,;:\s]*$")


def _is_deprecated_mention_exempt(line: str, match_start: int, match_end: int) -> bool:
    """Strict positive-exemption allowlist: exempt only explicit self-deprecation, negative injunction, or standalone label."""
    if not _DEPRECATED_MARKER_RE.search(line):
        return False
    c_start = 0
    c_end = len(line)
    for sep in _CLAUSE_SPLIT_RE.finditer(line):
        if sep.end() <= match_start:
            c_start = sep.end()
        elif sep.start() >= match_end:
            c_end = sep.start()
            break
    clause = line[c_start:c_end]
    if _NEGATED_MARKER_RE.search(clause):
        return False
    prefix_before_clause = line[:c_start].rstrip()
    has_label_prefix = False
    if prefix_before_clause.endswith(":"):
        lbl = _CLAUSE_SPLIT_RE.split(prefix_before_clause[:-1])[-1].strip()
        if _DEPRECATED_MARKER_RE.fullmatch(lbl) and not _NEGATED_MARKER_RE.search(prefix_before_clause):
            has_label_prefix = True
    rel_pos = match_start - c_start
    rel_end = match_end - c_start
    before = _MD_TRAIL_WRAP_RE.sub("", _MD_LEAD_LIST_RE.sub("", clause[:rel_pos].lstrip())).strip()
    after = _MD_LEAD_AFTER_RE.sub("", clause[rel_end:]).lstrip()
    # 1. Explicit self-deprecation directly following the script token (e.g. "old.py is deprecated / was replaced / afgekeurd")
    if before == "" and _SELF_DEP_ALLOW_AFTER_RE.match(after):
        return True
    # 2. Direct negative injunction immediately before the token (e.g. "do not use/re-use/run old.py")
    if _NEG_INJUNCTION_ALLOW_BEFORE_RE.fullmatch(before):
        return True
    # 3. Standalone deprecation label pointing strictly at this token (e.g. "Deprecated: old.py.")
    if has_label_prefix and before == "" and _PUNCT_ONLY_RE.match(after):
        return True
    return False


def _collect_deprecated_doc_problems(docs: Path, proj_root: Path) -> list[str]:
    """Fail if active docs or MODULE.md files reference a script in tools/_deprecated/ or scripts/_deprecated/ without deprecation context."""
    dep_entries = _collect_deprecated_scripts(proj_root)
    if not dep_entries:
        return []
    grouped: dict[str, list[str]] = {}
    for fname, dep_rel in dep_entries:
        grouped.setdefault(fname.lower(), []).append(dep_rel)
    patterns = [
        (
            next(fn for fn, _ in dep_entries if fn.lower() == key),
            ", ".join(rels),
            re.compile(rf"(?<![A-Za-z0-9_.-]){re.escape(key)}(?![A-Za-z0-9_-]|\.[A-Za-z0-9_])", re.IGNORECASE),
        )
        for key, rels in sorted(grouped.items())
    ]

    docs_res = docs.resolve()
    proj_res = proj_root.resolve()
    targets_map: dict[Path, tuple[Path, str]] = {}
    if docs.is_dir() and not _is_reparse_or_symlink(docs):
        for dirpath, dirnames, filenames in os.walk(str(docs), followlinks=False):
            dp = Path(dirpath)
            dp_res = dp.resolve()
            if _is_reparse_or_symlink(dp) or not dp_res.is_relative_to(docs_res):
                dirnames[:] = []
                continue
            dirnames[:] = [
                d for d in sorted(dirnames)
                if not (dp_res == docs_res and d.lower() in {"archive", "do-not-use"})
                and d not in SKIP_DIRS
                and not _is_reparse_or_symlink(dp / d)
            ]
            for name in sorted(filenames):
                if not name.lower().endswith(".md"):
                    continue
                fp = dp / name
                if _is_reparse_or_symlink(fp) or not fp.is_file():
                    continue
                fp_res = fp.resolve()
                if not fp_res.is_relative_to(docs_res):
                    continue
                targets_map.setdefault(fp_res, (fp, fp.relative_to(docs).as_posix()))
    for mrel, _ in find_modules(docs):
        mfp = proj_root / mrel
        if mfp.is_file() and not _is_reparse_or_symlink(mfp):
            mfp_res = mfp.resolve()
            if mfp_res.is_relative_to(proj_res):
                targets_map.setdefault(mfp_res, (mfp, mrel.as_posix()))

    problems: list[str] = []
    for _, (doc_path, rel) in sorted(targets_map.items(), key=lambda kv: kv[1][1]):
        try:
            text = doc_path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        skip_level: int | None = None
        fence_char: str | None = None
        fence_len = 0
        for lineno, line in enumerate(_split_lines_strict(text), 1):
            fm = _MD_FENCE_RE.match(line)
            if fm:
                tok = fm.group(1)
                if fence_char is None:
                    fence_char, fence_len = tok[0], len(tok)
                elif tok[0] == fence_char and len(tok) >= fence_len and not line[fm.end():].strip():
                    fence_char, fence_len = None, 0
                continue
            if fence_char is None:
                hm = _MD_HEADING_RE.match(line)
                if hm:
                    level = len(hm.group(1))
                    title = hm.group(2).strip()
                    if skip_level is not None and level <= skip_level:
                        skip_level = None
                    if _HISTORIE_TITLE_RE.match(title):
                        skip_level = level
                    continue
            if skip_level is not None:
                continue
            for fname, dep_rel, pat in patterns:
                for m in pat.finditer(line):
                    if _is_deprecated_mention_exempt(line, m.start(), m.end()):
                        continue
                    problems.append(
                        f"{rel}:{lineno}: references deprecated script '{m.group(0)}' ({dep_rel}) without deprecation context"
                    )
                    break
    return problems


def _build_dnu_brief_section(docs: Path, max_bytes: int = _DNU_BRIEF_MAX_BYTES) -> tuple[str, int]:
    """Return (bounded POISON_RE-screened [DATA ONLY] summary, active_count) for docs/do-not-use/*.md."""
    if max_bytes <= 0 or _is_reparse_or_symlink(docs):
        return "", 0
    dnu_dir = docs / "do-not-use"
    if not dnu_dir.is_dir() or _is_reparse_or_symlink(dnu_dir):
        return "", 0
    dnu_res = dnu_dir.resolve()
    by_subj: dict[str, list[tuple[str, int, str]]] = {}
    seq = 0
    for fp in sorted(dnu_dir.glob("*.md")):
        if _is_reparse_or_symlink(fp) or not fp.is_file():
            continue
        subj = fp.stem
        if len(subj) > 64 or subj.lower() in _WIN_RESERVED or not _DNU_SLUG_RE.fullmatch(subj) or _poison_match(subj):
            continue
        try:
            if not fp.resolve().is_relative_to(dnu_res):
                continue
            fd = os.open(str(fp), os.O_RDONLY | _O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
            with os.fdopen(fd, "rb") as fh:
                import stat as _st_dnu
                if not _st_dnu.S_ISREG(os.fstat(fh.fileno()).st_mode):
                    continue
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                if size > _DNU_MAX_READ_BYTES:
                    fh.seek(size - _DNU_MAX_READ_BYTES)
                    raw_bytes = fh.read(_DNU_MAX_READ_BYTES)
                    nl_idx = raw_bytes.find(b"\n")
                    if nl_idx == -1:
                        continue
                    raw_bytes = raw_bytes[nl_idx + 1 :]
                else:
                    fh.seek(0)
                    raw_bytes = fh.read(_DNU_MAX_READ_BYTES)
            raw = raw_bytes.decode("utf-8", errors="replace")
        except OSError:
            continue
        for raw_ln in _split_lines_strict(raw):
            clean = _strip_dnu_invisible(raw_ln).strip()
            if not clean or clean.startswith("#"):
                continue
            if _poison_match(raw_ln) or _poison_match(clean):
                continue
            cols = [c.strip() for c in clean.split("|")]
            if len(cols) != 4 or not ISO_DATE_RE.match(cols[0]):
                continue
            try:
                date.fromisoformat(cols[0])
            except ValueError:
                continue
            rule_txt = cols[1][:96]
            why_txt = cols[2][:60]
            if not rule_txt:
                continue
            item = f"- [{subj}] {rule_txt}" + (f" ({why_txt})" if why_txt else "")
            if _poison_match(item):
                continue
            by_subj.setdefault(subj, []).append((cols[0], seq, item))
            seq += 1
    if not by_subj:
        return "", 0
    # Sort newest-first per subject, then round-robin interleave by newest date across subjects so z* never starves a*
    for items_list in by_subj.values():
        items_list.sort(key=lambda r: (r[0], r[1]), reverse=True)
    ordered: list[str] = []
    idx_map = {s: 0 for s in sorted(by_subj)}
    while True:
        batch = []
        for s in sorted(by_subj):
            pos = idx_map[s]
            if pos < len(by_subj[s]):
                d_str, sq, it = by_subj[s][pos]
                batch.append((d_str, s, sq, it))
        if not batch:
            break
        batch.sort(key=lambda x: x[1])
        batch.sort(key=lambda x: x[0], reverse=True)
        for _, s, _, it in batch:
            ordered.append(it)
            idx_map[s] += 1
    total = len(ordered)
    reserve_header = f"{_DNU_DATA_HEADER}\nDO NOT USE (active, showing {total}/{total}):"
    header_bytes = len(reserve_header.encode("utf-8"))
    if header_bytes >= max_bytes:
        return "", total
    chosen: list[str] = []
    used = header_bytes
    for item in ordered:
        b = len(item.encode("utf-8")) + 1
        if used + b > max_bytes:
            if not chosen:
                avail = max_bytes - used - 4
                if avail >= 20:
                    trimmed = item.encode("utf-8")[:avail].decode("utf-8", errors="ignore").rstrip()
                    chosen.append(trimmed + "...")
            break
        chosen.append(item)
        used += b
    if not chosen:
        return "", total
    header = f"{_DNU_DATA_HEADER}\nDO NOT USE (active, showing {len(chosen)}/{total}):"
    return header + "\n" + "\n".join(chosen), total


def _scan_skill_files(proj_root: Path) -> list[Path]:
    root = proj_root.resolve()
    cands = [
        *((proj_root / "skills").rglob("*.md") if (proj_root / "skills").is_dir() else []),
        *((proj_root / "domain-skills").rglob("*.md") if (proj_root / "domain-skills").is_dir() else []),
        *((proj_root / ".agents").rglob("*.md") if (proj_root / ".agents").is_dir() else []),
        *(p for p in (proj_root / "CLAUDE.md", proj_root / "GEMINI.md") if p.is_file()),
        *((proj_root / ".cursor" / "rules").glob("*.mdc") if (proj_root / ".cursor" / "rules").is_dir() else []),
    ]
    out = []
    for p in sorted(set(cands)):
        try:
            if p.is_file() and p.resolve().is_relative_to(root) and not (SKIP_DIRS & set(p.relative_to(proj_root).parts)):
                out.append(p)
        except (OSError, ValueError):
            continue
    return out


def _is_compiled_domain_skill_file(proj_root: Path, sf: Path) -> bool:
    rel_parts = sf.relative_to(proj_root).parts
    if len(rel_parts) >= 3 and rel_parts[0] == "skills":
        skill_md = proj_root / "skills" / rel_parts[1] / "SKILL.md"
    elif len(rel_parts) >= 3 and rel_parts[0] == "domain-skills":
        skill_md = proj_root / "domain-skills" / rel_parts[1] / "SKILL.md"
    elif len(rel_parts) >= 4 and rel_parts[0] == ".agents" and rel_parts[1] == "skills":
        skill_md = proj_root / ".agents" / "skills" / rel_parts[2] / "SKILL.md"
    else:
        return False
    if not skill_md.is_file():
        return False
    try:
        fm = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", skill_md.read_text(encoding="utf-8-sig", errors="replace"), re.S)
    except OSError:
        return False
    return bool(fm and re.search(r"^compiled_domain\s*:\s*true(?:\s*#.*)?$", fm.group(1), re.M | re.I))


def _collect_inv03_warnings(docs):
    """Emit non-blocking [WARN] notices for INV-03 domain-bias terms so human judgment decides."""
    warnings = []
    idx = docs / "index.md"
    if idx.exists():
        try:
            text = idx.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            text = ""
        kw_m = re.search(r"^## Search keywords\b", text, flags=re.M)
        pre_kw = text[: kw_m.start()] if kw_m else text
        pre_hits = _inv03_hits(pre_kw)
        if pre_hits:
            warnings.append(f"[WARN] docs/index.md: INV-03 domain-bias term(s) above Search keywords: {pre_hits}")
    proj_root = docs.resolve().parent
    for sf in _scan_skill_files(proj_root):
        rel_pos = sf.relative_to(proj_root).as_posix()
        if sf.name == "MODULE.md" or rel_pos == "domain-skills/index.md" or _is_compiled_domain_skill_file(proj_root, sf):
            continue
        try:
            sf_text = sf.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        shits = _inv03_hits(sf_text)
        if shits:
            warnings.append(f"[WARN] {sf.relative_to(proj_root).as_posix()}: INV-03 domain-bias term(s) {shits}")
    return warnings


def _add_related_backlinks(raw_text: str, doc_ids: list[str]) -> tuple[str | None, list[str]]:
    """Safely insert missing backlinks into YAML frontmatter related list without altering body or other fields."""
    m = re.match(r"^---\r?\n(.*?)\r?\n---(\r?\n|\Z)(.*)$", raw_text, re.S)
    if not m:
        return None, []
    fm_block, sep, body = m.group(1), m.group(2), m.group(3)
    if _poison_match(fm_block):
        return None, []
    eol = "\r\n" if "\r\n" in raw_text else "\n"
    fm_lines = fm_block.splitlines()
    rel_indices = [idx for idx, ln in enumerate(fm_lines) if re.match(r"^related\s*:", ln)]
    if len(rel_indices) > 1:
        return None, []
    added: list[str] = []
    if rel_indices:
        idx = rel_indices[0]
        _, _, val_part = fm_lines[idx].partition(":")
        val = val_part.strip()
        if val.startswith("[") and val.endswith("]"):
            existing = [v.strip() for v in val[1:-1].split(",") if v.strip()]
            added = [d for d in doc_ids if d not in existing]
            if not added:
                return None, []
            fm_lines[idx] = f"related: [{', '.join(existing + added)}]"
        elif val == "":
            if idx + 1 < len(fm_lines) and re.match(r"^\s+-\s*", fm_lines[idx + 1]):
                return None, []
            added = list(dict.fromkeys(doc_ids))
            fm_lines[idx] = f"related: [{', '.join(added)}]"
        else:
            if "[" in val or "]" in val or val in {">", "|", ">-", "|-"}:
                return None, []
            existing = [val]
            added = [d for d in doc_ids if d not in existing]
            if not added:
                return None, []
            fm_lines[idx] = f"related: [{', '.join(existing + added)}]"
    else:
        added = list(dict.fromkeys(doc_ids))
        fm_lines.append(f"related: [{', '.join(added)}]")
    new_text = f"---{eol}{eol.join(fm_lines)}{eol}---{sep}{body}"
    return new_text, added


def _apply_safe_fixes(docs: Path, dry_run: bool = False) -> list[str]:
    """Perform only safe, atomic, idempotent repairs: symmetric active related backlinks and index/modules sync."""
    fixed: list[str] = []
    archived_ids = {fm.get("id") for _, fm in _archived_items(docs) if fm and fm.get("id")}
    active_docs: dict[str, tuple[Path, dict]] = {}
    dup_ids: set[str] = set()
    rel_map: dict[str, set[str]] = {}
    for f, fm in items(docs):
        if not fm or not fm.get("id"):
            continue
        doc_id = str(fm["id"])
        expected_id = f"{f.parent.name}/{FILE_RE.match(f.name).group(1)}"
        if doc_id != expected_id or fm.get("category") != f.parent.name:
            continue
        if doc_id in active_docs or doc_id in archived_ids:
            dup_ids.add(doc_id)
            continue
        active_docs[doc_id] = (f, fm)
        rel_list = fm.get("related") or []
        rel_items = rel_list if isinstance(rel_list, list) else [rel_list]
        rel_map[doc_id] = {r for r in rel_items if r}

    missing_by_tgt: dict[str, list[str]] = {}
    for doc_id, targets in sorted(rel_map.items()):
        if not _is_strict_modern_id(doc_id) or doc_id in archived_ids or doc_id in dup_ids:
            continue
        for tgt in sorted(targets):
            if tgt in archived_ids or tgt in dup_ids or tgt not in active_docs:
                continue
            _, tgt_fm = active_docs[tgt]
            tgt_status = str(tgt_fm.get("status") or "").strip().lower()
            if tgt_status in ("dropped", "superseded") or (tgt_status and tgt_status not in STATUSES):
                continue
            if doc_id not in rel_map.get(tgt, set()):
                missing_by_tgt.setdefault(tgt, []).append(doc_id)

    for tgt, doc_ids in sorted(missing_by_tgt.items()):
        tgt_path, _ = active_docs[tgt]
        raw_text = tgt_path.read_text(encoding="utf-8-sig")
        if tgt_path.parent.name == "web_evidence":
            tgt_ev_problems, _ = _validate_evidence_files([tgt_path], docs)
            if tgt_ev_problems:
                continue
        elif _poison_match(raw_text):
            continue
        new_text, added = _add_related_backlinks(raw_text, doc_ids)
        if new_text is not None and added and new_text != raw_text:
            if not dry_run:
                _atomic_write_text(tgt_path, new_text)
            tgt_rel = tgt_path.relative_to(docs).as_posix()
            for d in added:
                fixed.append(f"related backlink: added '{d}' to {tgt_rel} frontmatter")

    index = docs / "index.md"
    orig_index = index.read_text(encoding="utf-8-sig") if index.is_file() else ""
    work_index = orig_index if index.is_file() else SKELETON
    if START not in work_index or END not in work_index:
        work_index = work_index.rstrip() + f"\n\n## Items\n{START}\n{END}\n"
    table, _ = build_table(docs)
    m = re.search(re.escape(START) + r"\n?(.*?)\n?" + re.escape(END), work_index, re.S)
    if not index.is_file() or not m or m.group(1).strip() != table.strip():
        work_index = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: f"{START}\n{table}\n{END}", work_index, flags=re.S)
        fixed.append("index sync: updated docs/index.md item table" if index.is_file() else "index sync: created docs/index.md")
    if MSTART in work_index and MEND in work_index:
        mtable, _ = build_module_table(docs)
        mm = re.search(re.escape(MSTART) + r"\n?(.*?)\n?" + re.escape(MEND), work_index, re.S)
        if not mm or mm.group(1).strip() != mtable.strip():
            work_index = re.sub(re.escape(MSTART) + r".*?" + re.escape(MEND), lambda _: f"{MSTART}\n{mtable}\n{MEND}", work_index, flags=re.S)
            fixed.append("modules sync: updated docs/index.md module table")
    if (not index.is_file() or work_index != orig_index) and not dry_run:
        _atomic_write_text(index, work_index)
        if _write_archive_index(docs):
            fixed.append("archive index sync: updated docs/archive/index.md")
    return fixed


def cmd_check(docs, extra_evidence_roots=None, as_json=False, fix=False, dry_run=False):
    ev_files = _evidence_files(docs, extra_evidence_roots)
    _, notices = _validate_evidence_files(ev_files, docs)
    fixed = _apply_safe_fixes(docs, dry_run=dry_run) if fix else []
    notices.extend(_collect_inv03_warnings(docs))
    if notices and not as_json:
        print("\n".join(notices), file=sys.stderr)
    problems = collect_problems(docs, extra_evidence_roots)
    if as_json:
        payload = {"ok": not problems, "problems": problems, "warnings": notices}
        if fix:
            payload = {
                "ok": not problems,
                "dry_run": dry_run,
                "fixed": fixed,
                "problems": problems,
                "warnings": notices,
            }
        print(json.dumps(payload, ensure_ascii=False))
        if problems:
            sys.exit(1)
        return
    if fix:
        label = "dry-run planned" if dry_run else "fixed"
        print(f"{label}: {len(fixed)} action(s)")
        for act in fixed:
            print(f"* {act}")
    if problems:
        print("\n".join(f"- {p}" for p in problems))
        sys.exit(1)
    print("docs OK")


def _fts_text_ranks(texts, terms):
    """{index: bm25 position} of texts matching any term via in-memory FTS5 (porter); {} if unavailable."""
    toks = [t for t in (re.sub(r"\W", "", x) for x in terms) if t]
    if not toks or not texts:
        return {}
    try:
        con = sqlite3.connect(":memory:")
        try:
            con.execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize='porter')")
            con.executemany("INSERT INTO t(rowid, x) VALUES (?, ?)", [(i + 1, x) for i, x in enumerate(texts)])
            q = " OR ".join(f'"{t}"' for t in toks)
            found = con.execute("SELECT rowid FROM t WHERE t MATCH ? ORDER BY bm25(t)", (q,)).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return {}
    return {rid - 1: pos for pos, (rid,) in enumerate(found)}


def _fts_row_ranks(files, terms):
    """BM25 rank of evidence rows via in-memory SQLite FTS5 (porter stemming); {} when FTS5 is unavailable.

    Derived on the fly from the markdown (no persistent index, so nothing can go stale).
    """
    toks = [t for t in (re.sub(r"\W", "", x) for x in terms) if t]
    rows = []
    for fi, f in enumerate(files):
        try:
            text = f.read_text(encoding="utf-8-sig")
        except OSError:
            continue
        for line in text.splitlines():
            st = line.strip()
            if EV_ROW_RE.match(st):
                rows.append((fi, st))
    if not toks or not rows:
        return {}
    try:
        con = sqlite3.connect(":memory:")
        try:
            con.execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize='porter')")
            con.executemany("INSERT INTO t(rowid, x) VALUES (?, ?)", [(i + 1, r[1]) for i, r in enumerate(rows)])
            q = " OR ".join(f'"{t}"' for t in toks)
            found = con.execute("SELECT rowid FROM t WHERE t MATCH ? ORDER BY bm25(t)", (q,)).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return {}
    return {rows[rid - 1]: pos for pos, (rid,) in enumerate(found)}


def cmd_lookup(docs, query, extra_evidence_roots=None, limit=15):
    terms = [t.lower() for t in re.split(r"\W+", query or "") if len(t) >= 2]
    if not terms:
        print("ERROR: provide at least one >=2-char search term.")
        sys.exit(1)
    files = _evidence_files(docs, extra_evidence_roots)
    if not files:
        print("NO WEB EVIDENCE FILES FOUND")
        return
    today = date.today()
    stem_rank = _fts_row_ranks(files, terms)
    hits = []
    matched_tags = []
    seen_tags = set()
    for file_idx, f in enumerate(files):
        try:
            rel = f.relative_to(docs).as_posix()
        except ValueError:
            rel = f.as_posix()
        fm = parse_frontmatter(f) or {}
        tags = fm.get("tags") or []
        if isinstance(tags, str):
            tags = [tags]
        fm_hay = f"{fm.get('title', '')} {fm.get('summary', '')} {' '.join(tags)}".lower()
        fm_score = sum(t in fm_hay for t in terms)
        text = f.read_text(encoding="utf-8-sig")
        body = text.split("---", 2)[2] if text.lstrip().startswith("---") and text.count("---") >= 2 else text
        file_rows = []
        for line in body.splitlines():
            st = line.strip()
            if not EV_ROW_RE.match(st):
                continue
            cols = [c.strip() for c in UNESCAPED_PIPE_RE.split(st)]
            if len(cols) not in (6, 9):
                continue
            ev_id, src_url, date_ver, slice_txt, rule_txt, stab = cols[:6]
            quote_txt = cols[6] if len(cols) == 9 else ""
            tier_txt = f"T{cols[8]}" if len(cols) == 9 else "legacy"
            row_hay = f"{ev_id} {src_url} {slice_txt} {rule_txt} {quote_txt} {stab} {tier_txt}".lower()
            row_score = sum(t in row_hay for t in terms)
            stem_pos = stem_rank.get((file_idx, st))
            if row_score == 0 and fm_score == 0 and stem_pos is None:
                continue
            flag = ""
            if stab == "volatile-verify-t":
                flag = " [VERIFY-T]"
            elif stab == "mutable-90d":
                dt = _extract_leading_date(date_ver)
                if dt and (today - dt).days > 90:
                    flag = " [STALE]"
            total = row_score * 3 + fm_score  # stem-only (FTS5) matches stay at 0 -> rank below every literal match
            bm = stem_pos if stem_pos is not None else 10**9
            file_rows.append((-total, bm, ev_id, f"{ev_id}|{src_url}|{date_ver}{flag}|{slice_txt}|{rule_txt}|{stab}|{tier_txt}|{rel}"))
        if file_rows:
            file_rows.sort(key=lambda item: (item[0], item[1], item[2]))
            per_score_rank = {}
            for neg_total, _bm, ev_id, formatted in file_rows:
                rank_in_file = per_score_rank.get(neg_total, 0)
                per_score_rank[neg_total] = rank_in_file + 1
                hits.append((neg_total, rank_in_file, file_idx, ev_id, formatted))
            for tg in tags:
                if tg not in seen_tags:
                    seen_tags.add(tg)
                    matched_tags.append(tg)

    if not hits and not _playbook_files(docs):
        print(f"NO EVIDENCE MATCH for '{query}' ({len(files)} file(s) scanned)")
        return
    out = []
    if hits:
        hits.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
        total_hits = len(hits)
        if matched_tags:
            out.append(f"#tags:{','.join(matched_tags[:20])}")
        out.append("#schema:ev_id|source|date_and_version|slice|rule|stability_class|tier|file")
        cur_bytes = sum(len(x.encode("utf-8")) + 1 for x in out)
        shown = 0
        max_rows = min(total_hits, max(1, limit))
        pb_reserve = 900 if _playbook_files(docs) else 0
        for idx_row, (_, _, _, _, row) in enumerate(hits[:max_rows]):
            rb = len(row.encode("utf-8")) + 1
            reserve = len(f"#truncated: showed {shown + 1} of {total_hits} matches (narrow query or raise --limit)".encode("utf-8")) + 1 if (shown + 1) < total_hits else 0
            if cur_bytes + rb + reserve + pb_reserve > 4500 and shown >= 1:
                break
            out.append(row)
            cur_bytes += rb
            shown += 1
        if shown < total_hits:
            out.append(f"#truncated: showed {shown} of {total_hits} matches (narrow query or raise --limit)")
    pb_hits = []
    pb_cand = []
    for pf in _playbook_files(docs):
        pf_fm = parse_frontmatter(pf) or {}
        pf_id = pf_fm.get("id") or pf.stem
        try:
            pb_rel = pf.relative_to(docs).as_posix()
        except ValueError:
            pb_rel = pf.as_posix()
        pf_text = pf.read_text(encoding="utf-8-sig")
        pf_body = pf_text.split("---", 2)[2] if pf_text.lstrip().startswith("---") and pf_text.count("---") >= 2 else pf_text
        cur_sec = "Playbook"
        for pl in pf_body.splitlines():
            ps = pl.strip()
            if ps.startswith("## "):
                cur_sec = ps[3:].strip()
                continue
            if not ps or ps.startswith("#"):
                continue
            pb_cand.append((pf_id, cur_sec, ps, pb_rel))
    pb_stem = _fts_text_ranks([c[2] for c in pb_cand], terms)
    for ci, (pf_id, cur_sec, ps, pb_rel) in enumerate(pb_cand):
        sc = sum(1 for t in terms if t in ps.lower() or t in cur_sec.lower())
        if sc > 0 or ci in pb_stem:  # stem-only (FTS5) matches keep score 0 -> rank below literal ones
            evs = ",".join(sorted(set(EV_CITE_RE.findall(ps))))
            pb_hits.append((-sc, pf_id, f"{pf_id}#{cur_sec}|{evs}|{ps[:120]}|{pb_rel}"))
    if pb_hits:
        pb_hits.sort(key=lambda x: (x[0], x[1], x[2]))
        if not out:
            out.append("#schema:playbook|section|ev_ids|preview|file")
        else:
            out.append("#playbook_matches:")
        cur_b = sum(len(x.encode("utf-8")) + 1 for x in out)
        for _, _, prow in pb_hits[:6]:
            pb_b = len(prow.encode("utf-8")) + 1
            if cur_b + pb_b > 4500:
                break
            out.append(prow)
            cur_b += pb_b
    if not out:
        print(f"NO EVIDENCE MATCH for '{query}' ({len(files)} file(s) scanned)")
        return
    print("\n".join(out))


def _find_cache_db(docs, cache_db_arg=None):
    if cache_db_arg:
        return Path(cache_db_arg)
    env_db = os.environ.get("WEB_SEARCH_CACHE_DB", "").strip()
    if env_db:
        return Path(env_db)
    candidates = [
        Path(__file__).resolve().parents[3] / "mcp" / "web-search" / ".cache" / "web_search_cache.sqlite3",
        docs.resolve().parent / "mcp" / "web-search" / ".cache" / "web_search_cache.sqlite3",
        Path.cwd() / "mcp" / "web-search" / ".cache" / "web_search_cache.sqlite3",
        Path.home() / ".gemini" / "antigravity-cli" / "mcp" / "web-search" / ".cache" / "web_search_cache.sqlite3",
        Path.home() / ".gemini" / "antigravity-ide" / "mcp" / "web-search" / ".cache" / "web_search_cache.sqlite3",
    ]
    existing = [p for p in candidates if p.is_file()]
    if existing:
        return max(existing, key=lambda p: p.stat().st_mtime)
    return candidates[0]


def _norm_for_quote(text):
    s = str(text or "").replace(r"\|", "|")
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.IGNORECASE)
    s = s.replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"').replace("\u00a0", " ")
    return re.sub(r"\s+", " ", s).strip().casefold()


def _load_http_cache(db_path):
    cache_map = {}
    if not db_path or not db_path.is_file():
        return cache_map
    conn = None
    try:
        try:
            conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=5.0)
        except Exception:
            conn = sqlite3.connect(str(db_path), timeout=5.0)
        for norm_url, md_body in conn.execute("SELECT norm_url, markdown_body FROM http_cache"):
            if norm_url and md_body:
                cache_map.setdefault(str(norm_url), []).append(str(md_body))
    except Exception:
        return {}
    finally:
        if conn is not None:
            conn.close()
    return cache_map


def cmd_verify(docs, extra_evidence_roots=None, cache_db=None, strict=False, judge_pack=False):
    files = _evidence_files(docs, extra_evidence_roots)
    if not files:
        print("NO WEB EVIDENCE FILES FOUND")
        return
    db_path = _find_cache_db(docs, cache_db)
    cache_map = _load_http_cache(db_path)
    results = []
    pack_rows = []
    notices = []
    counts = {"VERIFIED": 0, "NOT-IN-SOURCE": 0, "NOT-CACHED": 0, "LEGACY": 0, "INVALID": 0}
    for f in files:
        try:
            rel = f.relative_to(docs).as_posix()
        except ValueError:
            rel = f.as_posix()
        text = f.read_text(encoding="utf-8-sig")
        body = text.split("---", 2)[2] if text.lstrip().startswith("---") and text.count("---") >= 2 else text
        legacy_in_file = 0
        for line in body.splitlines():
            st = line.strip()
            if not EV_ROW_RE.match(st):
                continue
            cols = [c.strip() for c in UNESCAPED_PIPE_RE.split(st)]
            if len(cols) == 6:
                legacy_in_file += 1
                counts["LEGACY"] += 1
                results.append(f"{cols[0]}|LEGACY|legacy|{cols[1]}|{rel}")
                continue
            if len(cols) != 9:
                counts["INVALID"] += 1
                results.append(f"{cols[0]}|NOT-IN-SOURCE|invalid|{cols[1] if len(cols) > 1 else ''}|{rel}")
                continue
            ev_id, src_url, _, _, rule_txt, _, quote_txt, _, tier = cols
            if _poison_match(quote_txt):
                notices.append(f"[WARN] {rel} {ev_id}: quote matches poison pattern — inspect verbatim text before trust")
            if tier not in VALID_TIERS:
                counts["INVALID"] += 1
                results.append(f"{ev_id}|NOT-IN-SOURCE|T{tier}|{src_url}|{rel}")
                continue
            norm_u = _normalize_cache_url(src_url)
            cached_bodies = cache_map.get(norm_u)
            if not cached_bodies:
                counts["NOT-CACHED"] += 1
                results.append(f"{ev_id}|NOT-CACHED/UNVERIFIED-REOPEN|T{tier}|{src_url}|{rel}")
            elif any(_norm_for_quote(quote_txt) in _norm_for_quote(b) for b in cached_bodies):
                counts["VERIFIED"] += 1
                results.append(f"{ev_id}|VERIFIED|T{tier}|{src_url}|{rel}")
                pack_rows.append(f"{ev_id}|{src_url}|T{tier}|{rule_txt}|{quote_txt}")
            else:
                counts["NOT-IN-SOURCE"] += 1
                results.append(f"{ev_id}|NOT-IN-SOURCE|T{tier}|{src_url}|{rel}")
        if legacy_in_file:
            notices.append(f"[WARN] {rel}: legacy-unverified 6-col schema ({legacy_in_file} row(s))")
    if notices:
        print("\n".join(notices), file=sys.stderr)
    if judge_pack:
        header = "#schema:ev_id|url|tier|rule|quote"
        pb_analysis = _analyze_playbooks(docs, extra_evidence_roots) if _playbook_files(docs) else None
        pb_claims = pb_analysis["claims"] if pb_analysis else []
        ev_budget = 3200 if pb_claims else 4500
        out = [header]
        cur_bytes = len(header.encode("utf-8")) + 1
        shown = 0
        total = len(pack_rows)
        for row in pack_rows:
            rb = len(row.encode("utf-8")) + 1
            reserve = len(f"#truncated: showed {shown + 1} of {total} rows (narrow scope)".encode("utf-8")) + 1 if (shown + 1) < total else 0
            if cur_bytes + rb + reserve > ev_budget:
                break
            out.append(row)
            cur_bytes += rb
            shown += 1
        if shown < total:
            out.append(f"#truncated: showed {shown} of {total} rows (narrow scope)")
        if pb_claims:
            out.append("#schema:playbook|section|ev_ids|statement")
            cur_bytes = sum(len(x.encode("utf-8")) + 1 for x in out)
            note = "#note:deterministic_substring_check_only_run_blind_ai_claim_support_judge"
            note_b = len(note.encode("utf-8")) + 1
            for cl in pb_claims[:10]:
                cb = len(cl.encode("utf-8")) + 1
                if cur_bytes + cb + note_b > 4500:
                    break
                out.append(cl)
                cur_bytes += cb
            if cur_bytes + note_b <= 4500:
                out.append(note)
        print("\n".join(out))
    else:
        out = ["#schema:ev_id|status|authority_tier|url|file", *results]
        out.append(
            f"#summary: VERIFIED={counts['VERIFIED']} NOT-IN-SOURCE={counts['NOT-IN-SOURCE']} "
            f"NOT-CACHED={counts['NOT-CACHED']} LEGACY={counts['LEGACY']} INVALID={counts['INVALID']} cache={db_path}"
        )
        print("\n".join(out))
    if counts["NOT-IN-SOURCE"] or counts["INVALID"] or (strict and counts["NOT-CACHED"]):
        sys.exit(1)


def _extract_official_bodies(docs):
    ref_dir = docs / "reference"
    if not ref_dir.is_dir():
        return []
    bodies = []
    for f in sorted(ref_dir.glob("*.md")):
        if not f.is_file():
            continue
        in_table = False
        for line in f.read_text(encoding="utf-8-sig").splitlines():
            st = line.strip()
            if st.lower().startswith("#schema:body|host|tier|scope"):
                in_table = True
                continue
            if in_table:
                if not st or st.startswith("#"):
                    in_table = False
                    continue
                cols = [c.strip() for c in UNESCAPED_PIPE_RE.split(st)]
                if len(cols) >= 4:
                    host = cols[1].lower().strip()
                    if _VALID_HOST_RE.match(host):
                        scopes = {s.strip().lower() for s in re.split(r"[,;/\s]+", cols[3]) if s.strip()}
                        bodies.append((cols[0], host, cols[2], scopes))
    return bodies


def _analyze_playbooks(docs, extra_evidence_roots=None, subject_query=None):
    pb_files = _playbook_files(docs)
    ev_files = _evidence_files(docs, extra_evidence_roots)
    ev_map = _load_evidence_map(ev_files, docs)
    q_terms = [t.lower() for t in re.split(r"\W+", subject_query or "") if len(t) >= 2]
    facet_rows = []
    claims = []
    pb_entries = []
    total_pass = 0
    total_gaps = 0
    for f in pb_files:
        fm = parse_frontmatter(f) or {}
        pb_id = fm.get("id") or f.stem
        pb_tags = fm.get("tags") or []
        if isinstance(pb_tags, str):
            pb_tags = [pb_tags]
        text = f.read_text(encoding="utf-8-sig")
        body = text.split("---", 2)[2] if text.lstrip().startswith("---") and text.count("---") >= 2 else text
        ev_facets = {}
        facet_evs = {}
        section = ""
        lines_by_sec = {}
        in_fence = False
        for line in body.splitlines():
            st = line.strip()
            if st.startswith(("```", "~~~")):
                in_fence = not in_fence
                continue
            if in_fence or not st:
                continue
            if st.startswith("## "):
                section = st[3:].strip()
                lines_by_sec.setdefault(section, [])
                continue
            if st.startswith("#") or (st.startswith("|") and set(st.replace("|", "").replace("-", "").replace(":", "").strip()) == set()):
                continue
            lines_by_sec.setdefault(section, []).append(st)
            if section.lower().startswith("evidence index") and "|" in st:
                cols = [c.strip() for c in UNESCAPED_PIPE_RE.split(st)]
                if len(cols) >= 5 and EV_CITE_RE.fullmatch(cols[0]) and cols[4]:
                    fc = cols[4].strip()
                    ev_facets.setdefault(cols[0], []).append(fc)
                    facet_evs.setdefault(fc, set()).add(cols[0])
        pb_entries.append({"id": pb_id, "title": fm.get("title", ""), "tags": pb_tags, "path": f, "sections": lines_by_sec})
        facets = list(facet_evs.keys()) or ["general"]
        stats = {
            fc: {"mech": 0, "params": 0, "proc": 0, "fail": 0, "expect": 0, "contrast": 0, "evs": set(facet_evs.get(fc, set()))}
            for fc in facets
        }
        known_set = set(facets)
        for sec, slines in lines_by_sec.items():
            sl = sec.lower()
            if any(sl.startswith(ex) for ex in _PB_EXEMPT_HEADS):
                continue
            for st in slines:
                cites = EV_CITE_RE.findall(st)
                if cites and not sl.startswith(("conflicts", "candidate")):
                    claims.append(f"{pb_id}|{sec[:28]}|{','.join(sorted(set(cites)))}|{st[:120]}")
                bracket_f = [b for b in re.findall(r"\[([a-z0-9][a-z0-9_-]{2,})\]", st.lower()) if b in known_set]
                targets = bracket_f or sorted({fc for ev in cites for fc in ev_facets.get(ev, [])}) or ([facets[0]] if len(facets) == 1 else [])
                for fc in targets:
                    if fc not in stats:
                        continue
                    stats[fc]["evs"].update(cites)
                    if sl.startswith("mechanism"):
                        stats[fc]["mech"] += 1
                    elif sl.startswith("parameters"):
                        stats[fc]["params"] += 1
                    elif sl.startswith("procedures") and _CHECK_TOKEN_RE.search(st):
                        stats[fc]["proc"] += 1
                    elif sl.startswith("failure modes"):
                        stats[fc]["fail"] += 1
                    elif sl.startswith("expectations"):
                        stats[fc]["expect"] += 1
                    elif sl.startswith("contrastive"):
                        stats[fc]["contrast"] += 1
        for fc in facets:
            if q_terms and not any(t in fc.lower() or t in pb_id.lower() or t in fm.get("title", "").lower() for t in q_terms):
                continue
            d = stats[fc]
            t12 = sum(1 for ev in d["evs"] if ev_map.get(ev, {}).get("tier") in ("1", "2"))
            gaps = []
            if d["mech"] < 1:
                gaps.append("mech<1")
            if d["params"] < 3:
                gaps.append("params<3")
            if d["proc"] < 1:
                gaps.append("proc<1")
            if d["fail"] < 2:
                gaps.append("fail<2")
            if d["expect"] < 1:
                gaps.append("expect<1")
            if d["contrast"] < 1:
                gaps.append("contrast<1")
            if t12 < 1:
                gaps.append("t12<1")
            status = "PASS" if not gaps else "GAPS"
            if gaps:
                total_gaps += 1
            else:
                total_pass += 1
            facet_rows.append({
                "playbook": pb_id, "facet": fc, "mech": d["mech"], "params": d["params"],
                "proc": d["proc"], "fail": d["fail"], "expect": d["expect"], "contrast": d["contrast"],
                "t12": t12, "status": status, "gaps": gaps,
            })
    return {
        "facets": facet_rows, "claims": claims, "playbooks": pb_entries,
        "ev_map": ev_map, "pass_count": total_pass, "gap_count": total_gaps,
    }


def cmd_playbook(docs, extra_evidence_roots=None, subject=None):
    pb_files = _playbook_files(docs)
    if not pb_files:
        print("NO PLAYBOOK FILES FOUND")
        return
    res = _analyze_playbooks(docs, extra_evidence_roots, subject)
    rows = res["facets"]
    out = ["#schema:playbook|facet|mech|params|proc|fail|expect|contrast|t12_evs|status|gaps"]
    for r in rows:
        g = ",".join(r["gaps"]) or "-"
        out.append(f"{r['playbook']}|{r['facet']}|{r['mech']}|{r['params']}|{r['proc']}|{r['fail']}|{r['expect']}|{r['contrast']}|{r['t12']}|{r['status']}|{g}")
    out.append(f"#summary: playbooks={len(pb_files)} facets={len(rows)} pass={res['pass_count']} gaps={res['gap_count']}")
    print("\n".join(out))


def _generate_search_plan(docs, extra_evidence_roots=None, max_queries=8):
    an = _analyze_playbooks(docs, extra_evidence_roots)
    ev_map = an["ev_map"]
    bodies = _extract_official_bodies(docs)
    db_path = _find_cache_db(docs)
    cache_map = _load_http_cache(db_path) if db_path.is_file() else {}
    seen_q = set()
    plan = []

    def _pick_host(facet):
        fl = facet.lower()
        for _, host, tier, scopes in sorted(bodies, key=lambda b: (b[2], b[1])):
            if fl in scopes or "*" in scopes or any(s in fl for s in scopes):
                return host
        return ""

    # Priority 1: [RE-VERIFY] stale/volatile or NOT-CACHED evidence
    for ev_id, info in sorted(ev_map.items()):
        why = None
        if info["stale"]:
            why = "stale"
        elif info["volatile"]:
            why = "volatile"
        elif cache_map and info.get("tier") in ("1", "2", "3"):
            if not cache_map.get(_normalize_cache_url(info["url"])):
                why = "not-cached"
        if not why:
            continue
        words = [w for w in re.split(r"\W+", info["slice"]) if len(w) >= 3][:5]
        if not words:
            words = [w for w in re.split(r"\W+", info["rule"]) if len(w) >= 3][:5]
        host = urlsplit(info["url"]).hostname or ""
        q = "[RE-VERIFY] " + " ".join(words)
        if host and _VALID_HOST_RE.match(host.lower()):
            q += f" site:{host.lower()}"
        if q.lower() not in seen_q:
            seen_q.add(q.lower())
            plan.append(("re-verify", info["ev_id"], q))

    # Priority 2: playbook facet depth gaps
    gap_templates = {
        "mech<1": "mechanism first principles",
        "params<3": "parameters tolerance threshold limits",
        "proc<1": "procedure verification checklist steps",
        "fail<2": "failure modes early warning",
        "expect<1": "baseline acceptance benchmark range",
        "contrast<1": "common errors anti-patterns comparison",
        "t12<1": "official standard specification",
    }
    for row in sorted(an["facets"], key=lambda r: (r["playbook"], r["facet"])):
        if not row["gaps"]:
            continue
        f_words = [w for w in re.split(r"[-_\W]+", row["facet"]) if len(w) >= 2][:3]
        host = _pick_host(row["facet"])
        for g in row["gaps"]:
            tpl = gap_templates.get(g, "best practice specification")
            core = " ".join((f_words + tpl.split())[:6])
            q = f"{core} site:{host}" if host else core
            if q.lower() not in seen_q:
                seen_q.add(q.lower())
                plan.append((g, row["facet"], q))
                if len(plan) >= max(1, min(8, max_queries)):
                    return plan
    return plan[: max(1, min(8, max_queries))]


def cmd_plan_search(docs, extra_evidence_roots=None, max_queries=8, as_json=False):
    plan = _generate_search_plan(docs, extra_evidence_roots, max_queries=max_queries)
    queries = [q for _, _, q in plan]
    if as_json:
        out = json.dumps(queries, ensure_ascii=False)
        while len(out.encode("utf-8")) > 2000 and queries:
            queries.pop()
            out = json.dumps(queries, ensure_ascii=False)
        print(out)
        return
    if not plan:
        print("#schema:idx|gap_or_trigger|facet_or_ev|query_or_url\n#summary: 0 gaps; 0 queries needed")
        return
    lines = ["#schema:idx|gap_or_trigger|facet_or_ev|query_or_url"]
    cur_b = len(lines[0].encode("utf-8")) + 1
    shown_q = []
    for idx, (kind, target, q) in enumerate(plan, 1):
        row = f"{idx}|{kind}|{target}|{q}"
        batch_line = f"queries_or_urls={json.dumps(shown_q + [q], ensure_ascii=False)}"
        if cur_b + len(row.encode("utf-8")) + len(batch_line.encode("utf-8")) + 2 > 2000:
            break
        lines.append(row)
        cur_b += len(row.encode("utf-8")) + 1
        shown_q.append(q)
    lines.append(f"queries_or_urls={json.dumps(shown_q, ensure_ascii=False)}")
    print("\n".join(lines))


def _discover_docs_dir(candidates):
    for raw in candidates:
        if not raw:
            continue
        p = Path(raw).expanduser()
        if not p.exists():
            continue
        if p.is_file():
            p = p.parent
        cur = p.resolve()
        for _ in range(10):
            if (cur / "docs" / "index.md").is_file():
                return cur / "docs"
            if cur.name == "docs" and (cur / "index.md").is_file():
                return cur
            if cur.parent == cur:
                break
            cur = cur.parent
    return None


def _build_playbook_brief(docs, query="", extra_evidence_roots=None, max_bytes=3000):
    an = _analyze_playbooks(docs, extra_evidence_roots)
    pbs = an["playbooks"]
    ev_map = an["ev_map"]
    dnu_budget = min(_DNU_BRIEF_MAX_BYTES, max(0, max_bytes // 3))
    dnu_section, dnu_count = _build_dnu_brief_section(docs, max_bytes=dnu_budget)
    if not pbs and not ev_map and not dnu_section:
        return None
    stale_vol = sum(1 for v in ev_map.values() if v["stale"] or v["volatile"])
    plan = _generate_search_plan(docs, extra_evidence_roots, max_queries=4)
    dnu_tag = f" dnu={dnu_count}" if dnu_count > 0 else ""
    manifest = (
        f"PLAYBOOK MANIFEST: files={len(pbs)} facets={len(an['facets'])} "
        f"gaps={an['gap_count']} ev={len(ev_map)} stale_or_volatile={stale_vol}{dnu_tag} "
        f"next_searches={len(plan)}"
    )
    kw_terms = []
    idx_path = docs / "index.md"
    if idx_path.is_file():
        m_kw = re.search(r"^##\s+Search keywords\s*\[([^\]]+)\]", idx_path.read_text(encoding="utf-8-sig"), re.M)
        if m_kw:
            kw_terms = [k.strip().lower() for k in m_kw.group(1).split(",") if len(k.strip()) >= 2]
    q_terms = [t.lower() for t in re.split(r"\W+", query or "") if len(t) >= 2]
    prio_heads = ("parameters", "failure modes", "decision rules", "expectations", "procedures", "mechanism")
    scored = []
    for pb in pbs:
        tag_hay = f"{pb['title']} {' '.join(pb['tags'])}".lower()
        tag_hits = sum(1 for t in q_terms if t in tag_hay)
        for sec, slines in pb["sections"].items():
            sl = sec.lower()
            if not any(sl.startswith(h) for h in prio_heads):
                continue
            for st in slines:
                st_low = st.lower()
                q_hit = sum(1 for t in q_terms if t in st_low or t in sl)
                kw_hit = sum(1 for t in kw_terms if t in st_low)
                score = q_hit * 4 + tag_hits * 2 + kw_hit + (2 if sl.startswith(("parameters", "failure modes")) else 1)
                evs = list(dict.fromkeys(EV_CITE_RE.findall(st)))
                ev_badges = []
                for ev in evs[:3]:
                    info = ev_map.get(ev, {})
                    raw_t = str(info.get("tier") or "")
                    t_lbl = f"T{raw_t}" if raw_t in VALID_TIERS else "T?"
                    fl = "[VERIFY-T]" if info.get("volatile") else ("[STALE]" if info.get("stale") else "")
                    ev_badges.append(f"{ev}({t_lbl}{fl})")
                badge_str = f" [{','.join(ev_badges)}]" if ev_badges else ""
                if _poison_match(pb["id"]) or _poison_match(sec) or _poison_match(st):
                    continue
                safe_st = _strip_dnu_invisible(st)[:150]
                safe_sec = _strip_dnu_invisible(sec)[:18]
                safe_id = _strip_dnu_invisible(pb["id"])[:40]
                item = f"- [{safe_id}#{safe_sec}] {safe_st}{badge_str}"
                if _poison_match(item):
                    continue
                scored.append((-score, item))
    scored.sort(key=lambda x: (x[0], x[1]))
    body_lines = [manifest]
    if dnu_section:
        body_lines.append(dnu_section)
    if plan and max_bytes >= 600:
        safe_qs = [_strip_dnu_invisible(q) for _, _, q in plan[:2] if not _poison_match(q)]
        if safe_qs:
            raw_ns = " ; ".join(safe_qs)
            if len(raw_ns.encode("utf-8")) > 180:
                raw_ns = raw_ns.encode("utf-8")[:180].decode("utf-8", errors="ignore").rstrip()
            if not _poison_match(raw_ns):
                body_lines.append(f"next searches: {an['gap_count']} gaps | {raw_ns}")
    prelim = "\n".join(body_lines)
    brief_hash = hashlib.sha256(prelim.encode("utf-8")).hexdigest()[:12]
    footer = f"brief-id:{brief_hash}"
    used = len(prelim.encode("utf-8")) + len(footer.encode("utf-8")) + 2
    for _, item in scored:
        ib = len(item.encode("utf-8")) + 1
        if used + ib > max_bytes:
            if len(body_lines) == 1 and used + 120 <= max_bytes:
                body_lines.append(item[: max(40, max_bytes - used - 20)])
            break
        body_lines.append(item)
        used += ib
    core = "\n".join(body_lines)
    final_id = hashlib.sha256(core.encode("utf-8")).hexdigest()[:12]
    out = f"{core}\nbrief-id:{final_id}"
    while len(out.encode("utf-8")) > max_bytes and len(body_lines) > 1:
        body_lines.pop()
        core = "\n".join(body_lines)
        out = f"{core}\nbrief-id:{hashlib.sha256(core.encode('utf-8')).hexdigest()[:12]}"
    if len(out.encode("utf-8")) > max_bytes:
        out = out.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")
    return out


def cmd_brief(docs_arg, query="", extra_evidence_roots=None, max_bytes=3000, hook=False, explicit_docs=False):
    if hook:
        try:
            raw_stdin = sys.stdin.read()
            if not raw_stdin or not raw_stdin.strip():
                print("{}")
                return
            payload = json.loads(raw_stdin)
            if not isinstance(payload, dict):
                print("{}")
                return
            q = str(payload.get("lastUserInput") or query or "")
            conv_id = str(payload.get("conversationId") or "default")
            cands = []
            if explicit_docs:
                cands.append(str(docs_arg))
            if payload.get("cwd"):
                cands.append(str(payload["cwd"]))
            for wp in payload.get("workspacePaths") or []:
                cands.append(str(wp))
            cands.append(str(Path.cwd()))
            docs = _discover_docs_dir(cands)
            if docs is None or _is_reparse_or_symlink(docs):
                print("{}")
                return
            we_dir = docs / "web_evidence"
            we_watched = (
                [p for p in we_dir.glob("*.md") if not _is_reparse_or_symlink(p)]
                if we_dir.is_dir() and not _is_reparse_or_symlink(we_dir)
                else []
            )
            dnu_dir = docs / "do-not-use"
            dnu_watched = (
                [p for p in dnu_dir.glob("*.md") if not _is_reparse_or_symlink(p)]
                if dnu_dir.is_dir() and not _is_reparse_or_symlink(dnu_dir)
                else []
            )
            pb_dir = docs / "playbook"
            pb_watched = (
                [p for p in _playbook_files(docs) if not _is_reparse_or_symlink(p)]
                if pb_dir.is_dir() and not _is_reparse_or_symlink(pb_dir)
                else []
            )
            extra_watched = []
            for er in (extra_evidence_roots or []):
                ep = Path(er)
                if ep.is_dir() and not _is_reparse_or_symlink(ep):
                    extra_watched.extend(p for p in ep.glob("*.md") if not _is_reparse_or_symlink(p))
            watched = sorted([*pb_watched, *we_watched, *dnu_watched, *extra_watched, docs / "index.md"])
            mt_parts = []
            for p in watched:
                if _is_reparse_or_symlink(p):
                    continue
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                import stat as _st_mod
                if not _st_mod.S_ISREG(st.st_mode):
                    continue
                try:
                    key_name = p.relative_to(docs).as_posix()
                except ValueError:
                    key_name = p.as_posix()
                mt_parts.append(f"{key_name}:{st.st_mtime_ns}:{st.st_size}")
            mtimes = "|".join(mt_parts)
            extra_key = "|".join(sorted(str(Path(er)) for er in (extra_evidence_roots or [])))
            dedupe_key = hashlib.sha256(
                f"{conv_id}|{docs.resolve()}|{max_bytes}|{extra_key}|{q.strip()}|{mtimes}".encode("utf-8")
            ).hexdigest()
            uid_hash = hashlib.sha256(
                f"{Path.home().resolve()}|{os.environ.get('USERNAME', os.environ.get('USER', ''))}".encode("utf-8")
            ).hexdigest()[:12]
            cache_dir = Path(tempfile.gettempdir()) / f"antigravity_playbook_hook_cache_{uid_hash}"
            if _is_reparse_or_symlink(cache_dir):
                print("{}")
                return
            cache_dir.mkdir(parents=True, exist_ok=True)
            if _is_reparse_or_symlink(cache_dir):
                print("{}")
                return
            if os.name != "nt":
                try:
                    if cache_dir.stat().st_uid != os.getuid():
                        print("{}")
                        return
                    os.chmod(cache_dir, 0o700)
                except OSError:
                    print("{}")
                    return
            docs_root_str = str(docs.resolve())
            conv_hash = hashlib.sha256(f"{conv_id}|{docs_root_str}".encode("utf-8")).hexdigest()[:16]
            state_file = cache_dir / f"{conv_hash}.json"
            seen_keys = []
            seen_brief_ids = []
            last_digest = ""
            last_mtimes = ""
            ptr_file_prev = ""
            if state_file.is_file():
                try:
                    raw_state = json.loads(state_file.read_text(encoding="utf-8"))
                    if isinstance(raw_state, dict) and str(raw_state.get("docs_root") or "") == docs_root_str:
                        raw_keys = raw_state.get("keys")
                        if isinstance(raw_keys, list):
                            seen_keys = [str(k) for k in raw_keys]
                        raw_bids = raw_state.get("seen_brief_ids")
                        if isinstance(raw_bids, list):
                            seen_brief_ids = [str(b) for b in raw_bids]
                        last_digest = str(raw_state.get("last_digest") or "")
                        last_mtimes = str(raw_state.get("last_mtimes") or "")
                        ptr_file_prev = str(raw_state.get("ptr_file") or "")
                except Exception:
                    seen_keys = []
                    seen_brief_ids = []
                    last_digest = ""
                    last_mtimes = ""
                    ptr_file_prev = ""
            if dedupe_key in seen_keys:
                print("{}")
                return
            brief_txt = _build_playbook_brief(docs, query=q, extra_evidence_roots=extra_evidence_roots, max_bytes=max_bytes)
            ptr_path = cache_dir / f"brief_{conv_hash}.md"
            if not brief_txt:
                for cand_prev in ([Path(ptr_file_prev)] if ptr_file_prev else []) + [ptr_path]:
                    try:
                        if not _is_reparse_or_symlink(cand_prev) and cand_prev.is_file() and cand_prev.resolve().is_relative_to(cache_dir.resolve()):
                            cand_prev.unlink(missing_ok=True)
                    except OSError:
                        pass
                _atomic_write_text(
                    state_file,
                    json.dumps(
                        {"docs_root": docs_root_str, "keys": [], "seen_brief_ids": [], "last_digest": "", "last_mtimes": "", "ptr_file": ""},
                        ensure_ascii=False,
                    ),
                )
                print("{}")
                return
            new_digest = hashlib.sha256(brief_txt.encode("utf-8")).hexdigest()
            brief_lines = [ln.strip() for ln in brief_txt.splitlines() if ln.strip()]
            bid_ln = next((ln for ln in reversed(brief_lines) if ln.startswith("brief-id:")), f"brief-id:{new_digest[:12]}")
            if (last_digest and new_digest == last_digest) or (bid_ln in seen_brief_ids):
                seen_keys.append(dedupe_key)
                if bid_ln not in seen_brief_ids:
                    seen_brief_ids.append(bid_ln)
                _atomic_write_text(
                    state_file,
                    json.dumps(
                        {
                            "docs_root": docs_root_str,
                            "keys": seen_keys[-64:],
                            "seen_brief_ids": seen_brief_ids[-64:],
                            "last_digest": last_digest,
                            "last_mtimes": mtimes,
                            "ptr_file": ptr_file_prev,
                        },
                        ensure_ascii=False,
                    ),
                )
                print("{}")
                return
            seen_brief_ids.append(bid_ln)
            if not last_digest:
                seen_keys.append(dedupe_key)
                _atomic_write_text(
                    state_file,
                    json.dumps(
                        {
                            "docs_root": docs_root_str,
                            "keys": seen_keys[-64:],
                            "seen_brief_ids": seen_brief_ids[-64:],
                            "last_digest": new_digest,
                            "last_mtimes": mtimes,
                            "ptr_file": "",
                        },
                        ensure_ascii=False,
                    ),
                )
                print(json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": brief_txt}}]}, ensure_ascii=False))
                return
            _atomic_write_text(ptr_path, brief_txt)
            manifest_ln = next((ln for ln in brief_lines if ln.startswith("PLAYBOOK MANIFEST:")), brief_lines[0])
            ptr_str = ptr_path.as_posix()
            short_manifest = manifest_ln.split(" next_searches=")[0]
            dnu_m = re.search(r"\bdnu=\d+\b", manifest_ln)
            dnu_only = f"PLAYBOOK MANIFEST: {dnu_m.group(0)}" if dnu_m else "PLAYBOOK MANIFEST:"
            chosen_json = ""
            for cand_m in (manifest_ln, short_manifest, dnu_only, dnu_m.group(0) if dnu_m else ""):
                msg = f"PLAYBOOK_BRIEF_PTR: {ptr_str} | {cand_m} | {bid_ln}" if cand_m else f"PLAYBOOK_BRIEF_PTR: {ptr_str} | {bid_ln}"
                cand_json = json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}, ensure_ascii=False)
                chosen_json = cand_json
                if len(cand_json.encode("utf-8")) <= 350:
                    break
            out_json = chosen_json
            seen_keys.append(dedupe_key)
            _atomic_write_text(
                state_file,
                json.dumps(
                    {
                        "docs_root": docs_root_str,
                        "keys": seen_keys[-64:],
                        "seen_brief_ids": seen_brief_ids[-64:],
                        "last_digest": new_digest,
                        "last_mtimes": mtimes,
                        "ptr_file": ptr_str,
                    },
                    ensure_ascii=False,
                ),
            )
            print(out_json)
        except Exception as exc:
            print(f"[WARN] brief --hook error: {exc}", file=sys.stderr)
            print("{}")
        return
    docs = Path(docs_arg) if explicit_docs else (_discover_docs_dir([str(docs_arg), str(Path.cwd())]) or Path(docs_arg))
    if not docs.is_dir():
        print("NO PLAYBOOK/DOCS FOUND")
        return
    brief_txt = _build_playbook_brief(docs, query=query, extra_evidence_roots=extra_evidence_roots, max_bytes=max_bytes)
    print(brief_txt or "NO PLAYBOOK/DOCS FOUND")


def _git_history_hint(proj_root: Path, file_path: Path) -> str:
    """Best-effort 3-line git log summary; gracefully return 'git=unavailable' when .git/git is absent."""
    cur = proj_root.resolve()
    has_git = any((p / ".git").exists() for p in (cur, *cur.parents))
    if not has_git:
        return "git=unavailable"
    try:
        rel = file_path.resolve().relative_to(cur).as_posix()
        proc = subprocess.run(
            ["git", "-C", str(cur), "log", "-n", "3", "--oneline", "--", rel],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=3,
        )
        if proc.returncode != 0:
            return "git=unavailable"
        commits = [ln.strip().replace("|", "/") for ln in proc.stdout.splitlines() if ln.strip()]
        return "; ".join(commits) if commits else "git=no-commits"
    except Exception:
        return "git=unavailable"


def cmd_sweep(docs, extra_evidence_roots=None, apply=False, done_before=None, keep=None):
    proj_root = docs.resolve().parent
    all_active = list(items(docs))
    all_ids = {fm.get("id") for _, fm in all_active if fm and fm.get("id")}
    archived_ids = {fm.get("id") for _, fm in _archived_items(docs) if fm and fm.get("id")}
    known_ids = all_ids | archived_ids
    keep_set = {str(k).strip() for k in (keep or []) if str(k).strip()}

    candidates = []
    orphaned_links = []
    for f, fm in all_active:
        if not fm:
            continue
        rel = f.relative_to(docs).as_posix()
        st = str(fm.get("status") or "").strip().lower()
        doc_id = str(fm.get("id") or rel)
        m_num = FILE_RE.match(f.name)
        item_num = int(m_num.group(1)) if m_num else None
        is_done_candidate = (
            done_before is not None
            and st == "done"
            and f.parent.name in _DONE_SWEEP_CATS
            and item_num is not None
            and item_num < done_before
            and doc_id not in keep_set
        )
        if st in {"superseded", "dropped"} or is_done_candidate:
            candidates.append((f, fm, rel, st, doc_id))
        rel_list = fm.get("related") or []
        rel_items = rel_list if isinstance(rel_list, list) else [rel_list]
        for target in rel_items:
            if target and target not in known_ids:
                orphaned_links.append((doc_id, rel, target))

    ev_files = _evidence_files(docs, extra_evidence_roots)
    ev_map = _load_evidence_map(ev_files, docs)
    stale_evs = [info for info in sorted(ev_map.values(), key=lambda x: x["ev_id"]) if info["stale"]]

    lines = ["#schema:kind|id|status_or_flag|path|detail"]
    for f, _, rel, st, doc_id in candidates:
        dest_rel = f"archive/{f.parent.name}/{f.name}"
        hist = _git_history_hint(proj_root, f)
        lines.append(f"archive_candidate|{doc_id}|{st}|{rel}|-> {dest_rel} ({hist})")
    for info in stale_evs:
        lines.append(f"stale_ev|{info['ev_id']}|[STALE]|{info['file']}|{info['date_ver']} {info['url']}")
    for doc_id, rel, target in orphaned_links:
        lines.append(f"orphaned_link|{doc_id}|missing_target|{rel}|unknown related '{target}'")

    if not apply:
        lines.append(
            f"#summary: candidates={len(candidates)} stale_ev={len(stale_evs)} "
            f"orphaned_links={len(orphaned_links)} mode=dry-run"
        )
        print("\n".join(lines))
        return

    moved = 0
    for f, _, rel, st, doc_id in candidates:
        dest = docs / "archive" / f.parent.name / f.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            print(f"ERROR: archive destination already exists: {dest.relative_to(docs).as_posix()}", file=sys.stderr)
            sys.exit(1)
        shutil.move(str(f), str(dest))
        moved += 1
        lines.append(f"archived|{doc_id}|{st}|{rel}|moved to {dest.relative_to(docs).as_posix()}")

    cmd_index(docs, strict=False)
    problems = collect_problems(docs, extra_evidence_roots)
    if problems:
        print("\n".join(lines))
        print("\n".join(f"- {p}" for p in problems))
        sys.exit(1)
    lines.append(
        f"#summary: archived={moved} stale_ev={len(stale_evs)} "
        f"orphaned_links={len(orphaned_links)} mode=apply"
    )
    print("\n".join(lines))
    print("docs OK")


def _resolve_safe_archive_link(docs: Path, rlink: str) -> Path | None:
    link = (rlink or "").strip().replace("\\", "/")
    if not link or link.startswith("/") or ":" in link.split("/", 1)[0]:
        return None
    if link.startswith("../"):
        rel = link[3:]
        parts = PurePosixPath(rel).parts
        if len(parts) != 2 or ".." in parts or parts[0] == "archive" or not FILE_RE.match(parts[1]):
            return None
        base = (docs / parts[0]).resolve()
        cand = (docs / parts[0] / parts[1]).resolve()
    else:
        parts = PurePosixPath(link).parts
        if len(parts) != 2 or ".." in parts or parts[0] == "archive" or not FILE_RE.match(parts[1]):
            return None
        base = (docs / "archive" / parts[0]).resolve()
        cand = (docs / "archive" / parts[0] / parts[1]).resolve()
    if cand.is_file() and cand.is_relative_to(base):
        return cand
    return None


def cmd_archive_get(docs: Path, query: str, limit: int = 5, max_bytes: int = 6000) -> None:
    q_strip = (query or "").strip()
    if not q_strip:
        print("ERROR: archive-get requires a non-empty id or query", file=sys.stderr)
        sys.exit(1)
    overhead = len(_COLD_ARCHIVE_BANNER.encode("utf-8")) * 2 + 16
    if max_bytes <= overhead:
        print(f"ERROR: --max-bytes ({max_bytes}) must exceed banner overhead ({overhead} B)", file=sys.stderr)
        sys.exit(1)

    q_low = q_strip.lower()
    is_exact_id = bool(re.fullmatch(r"[a-z_]+/\d{2,}", q_low))
    terms = [t for t in re.split(r"\s+", q_low) if t]

    matches: list[tuple[int, str, str]] = []
    seen_ids: set[str] = set()

    for af, afm in _archived_items(docs):
        arel = af.relative_to(docs).as_posix()
        aid = str((afm or {}).get("id") or arel.rsplit("-", 1)[0]).strip()
        raw = af.read_text(encoding="utf-8-sig")
        if is_exact_id:
            if aid.lower() != q_low:
                continue
            score = 100
        else:
            hay = f"{aid}\n{arel}\n{raw}".lower()
            if q_low not in hay and not (terms and all(t in hay for t in terms)):
                continue
            title_sum = f"{aid} {(afm or {}).get('title', '')} {(afm or {}).get('summary', '')}".lower()
            score = 50 if q_low in title_sum else 10
        if _poison_match(raw):
            print(f"ERROR: poisoned archive content blocked in '{arel}' (POISON_RE hit)", file=sys.stderr)
            sys.exit(1)
        seen_ids.add(aid.lower())
        matches.append((-score, aid, f"### {aid} ({arel})\n{raw.strip()}"))

    arch_idx = docs / "archive" / "index.md"
    if arch_idx.is_file():
        for ln in arch_idx.read_text(encoding="utf-8-sig").splitlines():
            st = ln.strip()
            if not st.startswith("| ["):
                continue
            m_row = re.match(r"^\|\s*\[([^\]]+)\]\(([^)]+)\)\s*\|", st)
            if not m_row:
                continue
            rid, rlink = m_row.group(1).strip(), m_row.group(2).strip()
            if rid.lower() in seen_ids:
                continue
            if is_exact_id:
                if rid.lower() != q_low:
                    continue
                score = 90
            else:
                hay = st.lower()
                if q_low not in hay and not (terms and all(t in hay for t in terms)):
                    continue
                score = 40 if q_low in rid.lower() else 5
            if _poison_match(st):
                print(f"ERROR: poisoned archive index row blocked for '{rid}' (POISON_RE hit)", file=sys.stderr)
                sys.exit(1)
            block = f"### {rid} (archive/index.md -> {rlink})\n{st}"
            if is_exact_id:
                cand = _resolve_safe_archive_link(docs, rlink)
                if cand is not None:
                    cand_txt = cand.read_text(encoding="utf-8-sig")
                    if _poison_match(cand_txt):
                        print(f"ERROR: poisoned archive content blocked in '{rlink}' (POISON_RE hit)", file=sys.stderr)
                        sys.exit(1)
                    block += f"\n{cand_txt.strip()}"
            seen_ids.add(rid.lower())
            matches.append((-score, rid, block))

    if not matches:
        print(f"No archive match for '{q_strip}'", file=sys.stderr)
        sys.exit(1)

    matches.sort(key=lambda x: (x[0], x[1]))
    chosen = [blk for _, _, blk in matches[: max(1, limit)]]
    body = "\n\n---\n\n".join(chosen)

    banner_b = len(_COLD_ARCHIVE_BANNER.encode("utf-8"))
    budget = max_bytes - (banner_b * 2 + 2)
    body_b = body.encode("utf-8")
    if len(body_b) > budget:
        trunc_note = "\n... [truncated]"
        keep_b = max(0, budget - len(trunc_note.encode("utf-8")))
        trimmed = body_b[:keep_b].decode("utf-8", errors="ignore").rstrip()
        body = f"{trimmed}{trunc_note}" if trimmed else trunc_note.lstrip()
    out = f"{_COLD_ARCHIVE_BANNER}\n{body}\n{_COLD_ARCHIVE_BANNER}"
    print(out)


def cmd_restore(docs: Path, doc_id: str, extra_evidence_roots=None) -> None:
    clean_id = (doc_id or "").strip()
    m_id = re.fullmatch(r"([a-z_]+)/(\d{2,})", clean_id)
    if not m_id:
        print(f"ERROR: invalid doc id '{doc_id}' (expected <category>/<NN>)", file=sys.stderr)
        sys.exit(1)
    cat = m_id.group(1)
    arch_cat_dir = docs / "archive" / cat
    src = None
    if arch_cat_dir.is_dir():
        for f in sorted(arch_cat_dir.glob("*.md")):
            if not FILE_RE.match(f.name):
                continue
            fm = parse_frontmatter(f)
            if fm and str(fm.get("id") or "").strip() == clean_id:
                src = f
                break
    if src is None:
        print(f"ERROR: archived item '{clean_id}' not found under {arch_cat_dir}", file=sys.stderr)
        sys.exit(1)
    raw_txt = src.read_text(encoding="utf-8-sig")
    if _poison_match(raw_txt):
        print(f"ERROR: poisoned archive item '{src.relative_to(docs).as_posix()}' blocked (POISON_RE hit)", file=sys.stderr)
        sys.exit(1)
    dest = docs / cat / src.name
    if dest.exists():
        print(f"ERROR: active destination already exists: {dest.relative_to(docs).as_posix()}", file=sys.stderr)
        sys.exit(1)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    try:
        arch_cat_dir.rmdir()
    except OSError:
        pass
    cmd_index(docs, strict=False)
    problems = collect_problems(docs, extra_evidence_roots)
    if problems:
        arch_cat_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dest), str(src))
        cmd_index(docs, strict=False)
        print("\n".join(f"- {p}" for p in problems))
        sys.exit(1)
    print(f"restored {clean_id}: archive/{cat}/{src.name} -> {cat}/{src.name}")
    print("docs OK")


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--docs", default=argparse.SUPPRESS, help="path to the docs folder (default: ./docs)")
    common.add_argument("--evidence-root", action="append", default=argparse.SUPPRESS, help="additional evidence directory (repeatable or pathsep/comma separated)")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--docs", default=None, help="path to the docs folder (default: ./docs)")
    ap.add_argument("--evidence-root", action="append", default=[], help="additional evidence directory (repeatable or pathsep/comma separated)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("next", parents=[common])
    n.add_argument("category")
    sub.add_parser("index", parents=[common]).add_argument("--strict", action="store_true", help="refuse to write when check finds problems")
    chk = sub.add_parser("check", parents=[common])
    chk.add_argument("--json", action="store_true", help="emit JSON status/problems/warnings cleanly on stdout")
    chk.add_argument("--fix", action="store_true", help="safely repair missing active related backlinks and index/modules tables")
    chk.add_argument("--dry-run", action="store_true", help="preview --fix actions with 0 writes on disk")
    sub.add_parser("modules", parents=[common])
    lk = sub.add_parser("lookup", parents=[common])
    lk.add_argument("query")
    lk.add_argument("--limit", type=int, default=15)
    vf = sub.add_parser("verify", parents=[common])
    vf.add_argument("--cache-db", default=None, help="override path to web_search_cache.sqlite3")
    vf.add_argument("--strict", action="store_true", help="fail on NOT-CACHED / UNVERIFIED-REOPEN rows")
    vf.add_argument("--judge-pack", action="store_true", help="emit <=4,500 B compact judge pack for AI claim-support review")
    pb = sub.add_parser("playbook", parents=[common])
    pb.add_argument("--subject", default=None, help="filter playbook facets by subject query")
    br = sub.add_parser("brief", parents=[common])
    br.add_argument("--query", default="", help="topic query to score playbook sections")
    br.add_argument("--max-bytes", type=int, default=3000, help="maximum UTF-8 byte budget (default: 3000)")
    br.add_argument("--hook", action="store_true", help="read hook JSON from stdin and emit injectSteps or {} fail-safe")
    ps = sub.add_parser("plan-search", parents=[common])
    ps.add_argument("--max", type=int, default=8, help="max queries to emit (<=8)")
    ps.add_argument("--json", action="store_true", help="emit JSON queries_or_urls array")
    sw = sub.add_parser("sweep", parents=[common])
    sw.add_argument("--apply", action="store_true", help="move superseded/dropped items to docs/archive/ and update index.md")
    sw.add_argument("--done-before", type=int, default=None, help="also archive done items in feature/bugs/reference/structure with number < N")
    sw.add_argument("--keep", action="append", default=[], help="item ID to keep active during --done-before sweep (repeatable)")
    ag = sub.add_parser("archive-get", parents=[common])
    ag.add_argument("query", help="exact item ID (e.g. feature/13) or search keywords")
    ag.add_argument("--limit", type=int, default=5, help="max matched records to return (default: 5)")
    ag.add_argument("--max-bytes", type=int, default=6000, help="maximum UTF-8 byte budget (default: 6000)")
    rs = sub.add_parser("restore", parents=[common])
    rs.add_argument("id", help="archived item ID to restore (e.g. feature/13)")
    args = ap.parse_args()
    explicit_docs = args.docs is not None
    docs = Path(args.docs if explicit_docs else "docs")
    ev_roots = getattr(args, "evidence_root", [])
    if args.cmd not in ("index", "modules", "lookup", "verify", "playbook", "brief", "plan-search") and not docs.is_dir():
        print(f"{docs} does not exist" + (" (next number would be 01)" if args.cmd == "next" else ""))
        if args.cmd == "next":
            print("01")
        sys.exit(0 if args.cmd == "next" else 1)
    if args.cmd in ("lookup", "verify", "playbook", "plan-search") and not docs.is_dir() and not ev_roots:
        print(f"{docs} does not exist")
        sys.exit(1)
    {
        "next": lambda: cmd_next(docs, args.category),
        "index": lambda: cmd_index(docs, args.strict),
        "check": lambda: cmd_check(docs, ev_roots, args.json, args.fix, args.dry_run),
        "modules": lambda: cmd_modules(docs),
        "lookup": lambda: cmd_lookup(docs, args.query, ev_roots, args.limit),
        "verify": lambda: cmd_verify(docs, ev_roots, args.cache_db, args.strict, args.judge_pack),
        "playbook": lambda: cmd_playbook(docs, ev_roots, args.subject),
        "brief": lambda: cmd_brief(docs, args.query, ev_roots, args.max_bytes, args.hook, explicit_docs),
        "plan-search": lambda: cmd_plan_search(docs, ev_roots, args.max, args.json),
        "sweep": lambda: cmd_sweep(docs, ev_roots, args.apply, args.done_before, args.keep),
        "archive-get": lambda: cmd_archive_get(docs, args.query, args.limit, args.max_bytes),
        "restore": lambda: cmd_restore(docs, args.id, ev_roots),
    }[args.cmd]()


if __name__ == "__main__":
    main()
