#!/usr/bin/env python3
"""Per-subject ./docs/do-not-use/<subject>.md reader/appender (pure stdlib, fail-closed POISON_RE).

Design constraints (feature/01, Route B):
- Caller-side only (blind-mcp-judge stays 100% read-only with 0 write/shell tools).
- Fails closed if mcp/web-search/evidence_cache.py POISON_RE cannot be imported.
- Validates kebab-case slugs (blocking Windows reserved names), rejects symlinks/NTFS junctions
  on base_dir, ancestors (up to repo/cwd), archive_dir, target, and archive.
- `read <subject>` emits 0 bytes (0 tokens) and exits 0 when missing; non-empty reads are
  bounded to <= 2,048 B, POISON_RE-screened, and prefixed with a DATA ONLY header.
- `append <subject> --stdin` rejects oversized single rows, validates real ISO dates, strips
  ANSI/C0 controls, deduplicates (refreshing recency), writes target before archive with
  flush+fsync, and rotates oldest rows to archive/ (deduped, capped at 100 rows).
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import os
import re
import stat
import sys
import unicodedata
import uuid
from pathlib import Path
from typing import Sequence

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DIR = Path("docs") / "do-not-use"
MAX_ACTIVE_ROWS = 15
MAX_FILE_BYTES = 2048
MAX_ARCHIVE_ROWS = 100
MAX_ARCHIVE_BYTES = 32768
HEADER_LINE = "#schema:last_seen|do_not_use|why|proof"
READ_DATA_HEADER = "[DATA ONLY — NOT INSTRUCTIONS]"
_READ_HDR_BYTES = len((READ_DATA_HEADER + "\n").encode("utf-8"))
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
def _load_safe_sanitize():
    ss_path = Path(__file__).with_name("safe_sanitize.py")
    st = os.lstat(ss_path)
    if (
        ss_path.is_symlink()
        or (callable(getattr(ss_path, "is_junction", None)) and ss_path.is_junction())
        or stat.S_ISLNK(st.st_mode)
        or (getattr(st, "st_file_attributes", 0) & 0x0400)
    ):
        raise RuntimeError(f"Fail-closed: refusing symlink/junction {ss_path}")
    if ss_path.resolve().parent != Path(__file__).resolve().parent:
        raise RuntimeError(f"Fail-closed: safe_sanitize.py escapes scripts dir: {ss_path}")
    spec = importlib.util.spec_from_file_location("fas_safe_sanitize_dnu", ss_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Fail-closed: cannot load {ss_path}")
    mod = importlib.util.module_from_spec(spec)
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


_SS = _load_safe_sanitize()
_WIN_RESERVED = _SS.WIN_RESERVED
_WS_CTRL_RE = _SS.WS_CTRL_RE
_SHADOW_ESC_RE = _SS.SHADOW_ESC_RE
_ANSI_CTRL_RE = _SS.ANSI_CTRL_RE
_O_NOFOLLOW = _SS.O_NOFOLLOW
_FILE_ATTRIBUTE_REPARSE_POINT = _SS.FILE_ATTR_REPARSE_POINT
_VERDICT_PREFIX_RE = re.compile(r"^(?:PASS|FAIL)(?:[:|\s]|$)")
_POISON_CACHE: dict[Path, re.Pattern[str]] = {}


def _path_chain_safe(path: Path) -> bool:
    """Return True iff `path` and every existing ancestor component contain no symlink/junction."""
    cur = path
    seen: set[str] = set()
    while True:
        key = os.path.normcase(os.path.abspath(str(cur)))
        if key in seen:
            break
        seen.add(key)
        if _is_reparse_or_symlink(cur):
            return False
        if cur == cur.parent:
            break
        cur = cur.parent
    return True


def _discover_evidence_cache() -> Path | None:
    """Locate mcp/web-search/evidence_cache.py cleanly and fail-closed across repo/plugin contexts."""
    def _accept(p: Path) -> Path | None:
        if p.is_absolute() and p.is_file() and _path_chain_safe(p):
            return p.resolve()
        return None

    local = _accept(REPO_ROOT / "mcp" / "web-search" / "evidence_cache.py")
    if local is not None:
        return local

    # Explicit FORENSIC_REPO_ROOT fails closed on invalid/relative/reparse paths (no silent fallthrough)
    env_root = os.environ.get("FORENSIC_REPO_ROOT")
    if env_root is not None and env_root.strip():
        env_p = Path(env_root.strip())
        return _accept(env_p / "mcp" / "web-search" / "evidence_cache.py") if env_p.is_absolute() else None

    # Resolve from Antigravity/Gemini mcp_config.json when running from global plugin copy
    mcp_cfg = Path.home() / ".gemini" / "config" / "mcp_config.json"
    if mcp_cfg.is_file() and _path_chain_safe(mcp_cfg):
        try:
            import json
            data = json.loads(mcp_cfg.read_text(encoding="utf-8"))
            servers = data.get("mcpServers") if isinstance(data, dict) else None
            entry = servers.get("web-search") if isinstance(servers, dict) else None
            if (
                isinstance(entry, dict)
                and entry.get("disabled") is not True
                and entry.get("enabled", True) is not False
            ):
                args = entry.get("args", [])
                if isinstance(args, list):
                    for idx, val in enumerate(args):
                        cand_dir: str | None = None
                        if val == "--directory" and idx + 1 < len(args):
                            cand_dir = str(args[idx + 1])
                        elif isinstance(val, str) and val.startswith("--directory="):
                            cand_dir = val.split("=", 1)[1]
                        if cand_dir:
                            dp = Path(cand_dir)
                            if dp.is_absolute():
                                found = _accept(dp / "evidence_cache.py")
                                if found is not None:
                                    return found
        except Exception:
            return None
    return None


def _load_poison_re() -> re.Pattern[str]:
    """Fail-closed import of POISON_RE from mcp/web-search/evidence_cache.py, cached per resolved path."""
    ev_path = _discover_evidence_cache()
    if ev_path is None:
        raise RuntimeError("Fail-closed: missing POISON_RE source (evidence_cache.py)")
    cached = _POISON_CACHE.get(ev_path)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location("fas_dnu_evidence_cache", ev_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Fail-closed: cannot load spec for {ev_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    pat = getattr(mod, "POISON_RE", None)
    if not isinstance(pat, re.Pattern):
        raise RuntimeError("Fail-closed: POISON_RE missing or invalid in evidence_cache.py")
    _POISON_CACHE[ev_path] = pat
    return pat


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
        if getattr(st, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT:
            return True
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return False


def _validate_iso_date(date_str: str) -> str:
    clean = str(date_str or "").strip()
    if not _SS.ISO_DATE_STRICT_RE.fullmatch(clean):
        raise ValueError(f"Invalid ISO date: {date_str!r}")
    try:
        parsed = dt.date.fromisoformat(clean)
    except ValueError as exc:
        raise ValueError(f"Invalid ISO date: {date_str!r}") from exc
    return parsed.isoformat()


def validate_subject(subject: str) -> str:
    clean = str(subject or "").strip()
    if not clean or len(clean) > 64 or not _SLUG_RE.match(clean):
        raise ValueError(f"Invalid subject slug {subject!r}: must match kebab-case [a-z0-9-]+")
    if clean in _WIN_RESERVED:
        raise ValueError(f"Invalid subject slug {subject!r}: reserved Windows device name")
    return clean


def _check_ancestors(base_dir: Path) -> None:
    """Reject symlinks/junctions on base_dir and its relative ancestors."""
    # Check base_dir and parents while inside cwd or base_dir's own tree
    cur = base_dir
    checked: set[str] = set()
    cwd_abs = Path(os.path.abspath(os.getcwd()))
    while True:
        key = os.path.normcase(os.path.abspath(str(cur)))
        if key in checked:
            break
        checked.add(key)
        if _is_reparse_or_symlink(cur):
            raise ValueError(f"Refusing symlink or junction path: {cur}")
        if cur == cur.parent or cur == cwd_abs:
            break
        cur = cur.parent


def _safe_paths(base_dir: Path, subject: str) -> tuple[Path, Path]:
    slug = validate_subject(subject)
    raw_base = Path(os.path.abspath(str(base_dir)))
    _check_ancestors(raw_base)
    root_res = raw_base.resolve()
    target = raw_base / f"{slug}.md"
    archive_dir = raw_base / "archive"
    archive = archive_dir / f"{slug}.md"
    for p in (target, archive_dir, archive):
        if _is_reparse_or_symlink(p):
            raise ValueError(f"Refusing symlink or junction path: {p}")
    if not target.resolve().is_relative_to(root_res) or not archive.resolve().is_relative_to(root_res):
        raise ValueError(f"Path escape detected for subject {slug!r}")
    return target, archive


def _norm_key(text: str) -> str:
    s = re.sub(r"\s+", " ", str(text or "").strip().casefold())
    return re.sub(r"[.!?,;:]+$", "", s).strip()


def _split_row(line: str) -> list[str]:
    return [c.strip() for c in line.split("|")]


def _strip_invisible(text: str) -> str:
    """Delegate to canonical safe_sanitize.strip_invisible."""
    return _SS.strip_invisible(text)


def _is_poisoned(poison_re: re.Pattern[str], text: str) -> bool:
    return bool(_SS.poison_match(text, pattern=poison_re))


def _sanitize_cell(val: str) -> str:
    return re.sub(r"\s+", " ", _strip_invisible(val).replace("|", "/")).strip()


def _parse_active_rows(text: str) -> list[tuple[str, str, str, str]]:
    rows: list[tuple[str, str, str, str]] = []
    for raw in _SS.split_lines_strict(text):
        st = raw.strip()
        if not st or st.startswith("#"):
            continue
        cols = _split_row(st)
        if len(cols) == 4:
            try:
                iso_d = _validate_iso_date(cols[0])
            except ValueError:
                continue
            rows.append((iso_d, cols[1], cols[2], cols[3]))
    return rows


def _render_file(slug: str, rows: Sequence[tuple[str, str, str, str]], *, title_prefix: str = "DO NOT USE") -> str:
    lines = [
        f"# {title_prefix}: {slug}",
        "",
        HEADER_LINE,
        "",
    ]
    for d, rule, why, proof in rows:
        lines.append(f"{d}|{rule}|{why}|{proof}")
    return "\n".join(lines) + "\n"


def _atomic_write_bytes(dest: Path, data: bytes) -> None:
    if _is_reparse_or_symlink(dest):
        raise ValueError(f"Refusing to write through symlink or junction: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW
    fd = os.open(str(tmp), flags, 0o600)
    try:
        fh = os.fdopen(fd, "wb")
        fd = -1
        with fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        if fd != -1:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    try:
        os.replace(tmp, dest)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _atomic_write_text(dest: Path, content: str) -> None:
    _atomic_write_bytes(dest, content.encode("utf-8"))


def _read_bytes_nofollow(path: Path, *, max_bytes: int, strict: bool = False) -> bytes:
    flags = os.O_RDONLY | _O_NOFOLLOW | _SS.O_NONBLOCK
    fd = os.open(str(path), flags)
    try:
        fh = os.fdopen(fd, "rb")
        fd = -1
    except BaseException:
        if fd != -1:
            try:
                os.close(fd)
            except OSError:
                pass
        raise
    with fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            raise ValueError(f"Refusing non-regular file: {path}")
        if strict:
            raw = fh.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise ValueError(f"Refusing oversized DNU file (>{max_bytes} B): {path}")
            return raw
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        if size > max_bytes:
            fh.seek(size - max_bytes)
            raw = fh.read(max_bytes)
            cut = raw.find(b"\n")
            return b"" if cut == -1 else raw[cut + 1 :]
        fh.seek(0)
        return fh.read(max_bytes)


def _read_text_nofollow(path: Path, *, max_bytes: int, strict: bool = False) -> str:
    return _read_bytes_nofollow(path, max_bytes=max_bytes, strict=strict).decode("utf-8", errors="replace")


def read_subject(subject: str, *, base_dir: Path = DEFAULT_DIR, max_bytes: int = MAX_FILE_BYTES) -> str:
    """Return bounded, POISON_RE-screened contents of <base_dir>/<subject>.md, or '' when absent."""
    target, _ = _safe_paths(base_dir, subject)
    if not target.is_file():
        return ""
    poison_re = _load_poison_re()
    raw_text = _read_text_nofollow(target, max_bytes=max_bytes * 4)
    hdr_lines: list[str] = []
    data_lines: list[str] = []
    for raw_ln in _SS.split_lines_strict(raw_text):
        ln = _strip_invisible(raw_ln)
        st = ln.strip()
        if not st:
            continue
        if _is_poisoned(poison_re, raw_ln):
            continue
        if st.startswith("#"):
            hdr_lines.append(ln)
        else:
            cols = _split_row(st)
            if len(cols) != 4:
                continue
            try:
                _validate_iso_date(cols[0])
            except ValueError:
                continue
            data_lines.append(ln)
    if not data_lines:
        return ""
    # Keep #schema: header line separately; drop non-schema comment lines if they starve data rows
    schema_hdrs = [ln for ln in hdr_lines if ln.strip().startswith("#schema:")]
    full_prefix = READ_DATA_HEADER + "\n" + ("\n".join(hdr_lines) + "\n" if hdr_lines else "")
    slim_prefix = READ_DATA_HEADER + "\n" + ("\n".join(schema_hdrs) + "\n" if schema_hdrs else "")
    total_data_bytes = sum(len((d + "\n").encode("utf-8")) for d in data_lines)
    prefix = full_prefix if len(full_prefix.encode("utf-8")) + total_data_bytes <= max_bytes else slim_prefix
    if len((prefix + data_lines[-1] + "\n").encode("utf-8")) > max_bytes:
        prefix = READ_DATA_HEADER + "\n"
    while data_lines:
        candidate = prefix + "\n".join(data_lines) + "\n"
        if len(candidate.encode("utf-8")) <= max_bytes:
            return "" if _is_poisoned(poison_re, candidate) else candidate
        data_lines.pop(0)
    return ""


def append_rows(
    subject: str,
    raw_lines: Sequence[str],
    *,
    base_dir: Path = DEFAULT_DIR,
    today: str | None = None,
    max_rows: int = MAX_ACTIVE_ROWS,
    max_bytes: int = MAX_FILE_BYTES,
) -> dict:
    """Screen, validate, deduplicate, cap, and append proven defect rows for `subject`."""
    slug = validate_subject(subject)
    target, archive = _safe_paths(base_dir, slug)
    poison_re = _load_poison_re()
    date_str = _validate_iso_date(today) if today is not None else dt.date.today().isoformat()

    prev_target_bytes = _read_bytes_nofollow(target, max_bytes=max_bytes * 4, strict=True) if target.is_file() else None
    raw_existing = _parse_active_rows(prev_target_bytes.decode("utf-8", errors="replace")) if prev_target_bytes is not None else []
    existing = [r for r in raw_existing if not _is_poisoned(poison_re, "|".join(r))]
    purged_poison = len(raw_existing) - len(existing)
    added = 0
    refreshed = 0
    rejected: list[str] = []
    skipped_none = 0

    # Reserve READ_DATA_HEADER bytes so full files always round-trip through read_subject without loss
    file_byte_budget = max_bytes - _READ_HDR_BYTES
    for raw in raw_lines:
        st = _strip_invisible(raw).strip()
        if not st or st.startswith("#"):
            continue
        if st.lower() == "none":
            skipped_none += 1
            continue
        if _is_poisoned(poison_re, raw):
            rejected.append("poison_match")
            continue
        cols = _split_row(st)
        if len(cols) != 4:
            rejected.append("bad_schema")
            continue
        row_subj, dnu, why, proof = cols
        row_subj_clean = row_subj.strip().lower()
        if row_subj_clean != slug:
            rejected.append(f"subject_mismatch:{row_subj_clean[:24]}")
            continue
        dnu_c, why_c, proof_c = _sanitize_cell(dnu), _sanitize_cell(why), _sanitize_cell(proof)
        if not dnu_c or not why_c or not proof_c:
            rejected.append("empty_field")
            continue
        if _is_poisoned(poison_re, f"{dnu_c}|{why_c}|{proof_c}"):
            rejected.append("poison_match")
            continue
        if _VERDICT_PREFIX_RE.match(dnu_c):
            rejected.append("verdict_prefix")
            continue

        candidate = (date_str, dnu_c, why_c, proof_c)
        if len(_render_file(slug, [candidate]).encode("utf-8")) > file_byte_budget:
            rejected.append("row_too_large")
            continue

        key = _norm_key(dnu_c)
        match_idx = next((i for i, r in enumerate(existing) if _norm_key(r[1]) == key), None)
        if match_idx is not None:
            # Pop and re-append so refreshed same-day rows stay newest on rotation
            existing.pop(match_idx)
            existing.append(candidate)
            refreshed += 1
        else:
            existing.append(candidate)
            added += 1

    # Rotate oldest rows to archive/ when exceeding max_rows or file_byte_budget
    archived: list[tuple[str, str, str, str]] = []
    existing.sort(key=lambda r: r[0])
    while len(existing) > max_rows:
        archived.append(existing.pop(0))
    rendered = _render_file(slug, existing)
    while existing and len(rendered.encode("utf-8")) > file_byte_budget:
        archived.append(existing.pop(0))
        rendered = _render_file(slug, existing)

    if len(rendered.encode("utf-8")) > file_byte_budget:
        raise ValueError(f"Header alone exceeds file_byte_budget={file_byte_budget}")

    # Pre-read archive before mutating target so oversized archive never drops rotated rows
    prev_archive_rows: list[tuple[str, str, str, str]] = (
        _parse_active_rows(_read_text_nofollow(archive, max_bytes=MAX_ARCHIVE_BYTES * 2, strict=True))
        if (archived and archive.is_file())
        else []
    )

    # Write target BEFORE archive (so target failure never touches archive/), rolling back target on archive write failure
    if added or refreshed or archived or purged_poison:
        _atomic_write_text(target, rendered)

    if archived:
        merged: list[tuple[str, str, str, str]] = list(prev_archive_rows)
        seen_arch = {_norm_key(r[1]) for r in merged}
        for row in archived:
            rk = _norm_key(row[1])
            if rk in seen_arch:
                merged = [r for r in merged if _norm_key(r[1]) != rk]
            merged.append(row)
            seen_arch.add(rk)
        while len(merged) > MAX_ARCHIVE_ROWS:
            merged.pop(0)
        arch_rendered = _render_file(slug, merged, title_prefix="ARCHIVED DO NOT USE")
        while merged and len(arch_rendered.encode("utf-8")) > MAX_ARCHIVE_BYTES:
            merged.pop(0)
            arch_rendered = _render_file(slug, merged, title_prefix="ARCHIVED DO NOT USE")
        try:
            _atomic_write_text(archive, arch_rendered)
        except BaseException:
            if prev_target_bytes is not None:
                try:
                    _atomic_write_bytes(target, prev_target_bytes)
                except OSError as rb_exc:
                    sys.stderr.write(
                        f"CRITICAL: DNU rollback failed for {target} ({rb_exc}); target may be inconsistent with {archive}\n"
                    )
            elif target.exists() and not _is_reparse_or_symlink(target):
                try:
                    target.unlink(missing_ok=True)
                except OSError as rb_exc:
                    sys.stderr.write(
                        f"CRITICAL: DNU rollback unlink failed for {target} ({rb_exc}); target may be inconsistent with {archive}\n"
                    )
            raise

    return {
        "subject": slug,
        "added": added,
        "refreshed": refreshed,
        "archived": len(archived),
        "purged_poison": purged_poison,
        "skipped_none": skipped_none,
        "rejected": rejected,
        "active_rows": len(existing),
        "bytes": len(rendered.encode("utf-8")) if target.is_file() else 0,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Per-subject do-not-use memory tool (Route B, fail-closed POISON_RE).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("read", help="Print bounded <root>/<subject>.md (0 bytes, exit 0 if missing)")
    pr.add_argument("subject")
    pr.add_argument("--root", type=Path, default=DEFAULT_DIR)

    pa = sub.add_parser("append", help="Append validated #schema:subject|do_not_use|why|proof rows")
    pa.add_argument("subject")
    pa.add_argument("--stdin", action="store_true", required=True, help="Read candidate rows from stdin")
    pa.add_argument("--root", type=Path, default=DEFAULT_DIR)
    pa.add_argument("--date", default=None, help="Override ISO date (YYYY-MM-DD)")
    args = parser.parse_args(argv)

    try:
        if args.cmd == "read":
            content = read_subject(args.subject, base_dir=args.root)
            if content:
                sys.stdout.write(content)
            return 0
        raw_lines = _SS.split_lines_strict(sys.stdin.read())
        res = append_rows(args.subject, raw_lines, base_dir=args.root, today=args.date)
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if res["rejected"]:
        print(f"REJECTED {res['subject']}: {res['rejected']}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
