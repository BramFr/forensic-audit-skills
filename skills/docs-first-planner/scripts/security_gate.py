#!/usr/bin/env python3
"""Deterministic security, byte-budget, trigger, and syntax gate for compiled skills (100% stdlib)."""
from __future__ import annotations

import ast
import importlib.util
import json
import math
import os
import re
import stat
import sys
import unicodedata
from pathlib import Path, PurePosixPath

MAX_SKILL_BYTES = 4000
MAX_SCAN_BYTES = 256 * 1024
MAX_GP_BYTES = 65536
MAX_JSON_DEPTH = 32


def _load_safe_sanitize():
    ss_path = Path(__file__).with_name("safe_sanitize.py")
    if ss_path.is_symlink() or (callable(getattr(ss_path, "is_junction", None)) and ss_path.is_junction()):
        raise RuntimeError(f"Fail-closed: refusing symlink/junction {ss_path}")
    st = os.lstat(ss_path)
    if stat.S_ISLNK(st.st_mode) or (getattr(st, "st_file_attributes", 0) & 0x0400):
        raise RuntimeError(f"Fail-closed: refusing reparse point {ss_path}")
    if ss_path.resolve().parent != Path(__file__).resolve().parent:
        raise RuntimeError(f"Fail-closed: safe_sanitize.py escapes scripts dir: {ss_path}")
    spec = importlib.util.spec_from_file_location("fas_safe_sanitize", ss_path)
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
_O_NOFOLLOW = _SS.O_NOFOLLOW
_WIN_RESERVED = _SS.WIN_RESERVED
POISON_RE = _SS.POISON_RE
_ANSI_CTRL_RE = _SS.ANSI_CTRL_RE
_WS_CTRL_RE = _SS.WS_CTRL_RE
_SHADOW_ESC_RE = _SS.SHADOW_ESC_RE
_strip_invisible = _SS.strip_invisible
_poison_match = _SS.poison_match
_is_reparse_or_symlink = _SS.is_reparse_or_symlink
_path_chain_safe = _SS.path_chain_safe
_split_lines_strict = _SS.split_lines_strict

_SCANNED_SUFFIXES = frozenset({
    ".md", ".py", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
    ".js", ".mjs", ".cjs", ".ts", ".yaml", ".yml", ".json", ".txt",
})
_KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)


def _read_bytes_bounded(path: Path, max_bytes: int) -> tuple[bytes | None, str | None]:
    """Open regular non-symlink file with O_NOFOLLOW (plus O_NONBLOCK on POSIX), verify via fstat, and read <= max_bytes + 1."""
    if _is_reparse_or_symlink(path):
        return None, "reparse_or_symlink"
    flags = os.O_RDONLY | _O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(str(path), flags)
    except OSError as exc:
        return None, f"open_error:{exc}"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None, "not_regular_file"
        if st.st_size > max_bytes:
            return None, f"too_large:{st.st_size}"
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
            return None, f"too_large:{len(data)}"
        return data, None
    except OSError as exc:
        return None, f"read_error:{exc}"
    finally:
        os.close(fd)


def _safe_snippet(text: str) -> str:
    return " ".join(_strip_invisible(text).split())[:80]


def _is_safe_rel_path(val: str) -> bool:
    if (
        not val
        or val != val.strip()
        or any(
            ord(c) < 0x20 or ord(c) == 0x7F or 0x80 <= ord(c) <= 0x9F or unicodedata.category(c) == "Cf" or c in "\u2028\u2029"
            for c in val
        )
    ):
        return False
    if val.startswith(("/", "\\")) or val.endswith(("/", "\\")):
        return False
    norm = val.replace("\\", "/")
    parts = PurePosixPath(norm).parts
    if not parts:
        return False
    for seg in parts:
        if seg in ("..", "") or ":" in seg:
            return False
        if seg.endswith((".", " ")):
            return False
        stem = seg.split(".", 1)[0].rstrip(" ").lower()
        if stem in _WIN_RESERVED:
            return False
    return True


def _validate_frontmatter(fm_text: str) -> list[str]:
    """Validate minimal YAML frontmatter keys: kebab-case name and description with non-empty NOT_WHEN."""
    errors: list[str] = []
    fields: dict[str, str] = {}
    current_key: str | None = None

    for raw_line in _split_lines_strict(fm_text):
        if raw_line.startswith("\t"):
            errors.append("FRONTMATTER: Tab indentation is invalid in YAML frontmatter.")
            continue
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if raw_line[0].isspace():
            if current_key is not None:
                fields[current_key] = (fields[current_key] + " " + stripped).strip()
            continue
        if ":" not in raw_line:
            errors.append(f"FRONTMATTER: Malformed YAML line '{stripped}'.")
            current_key = None
            continue
        key, val = raw_line.split(":", 1)
        key = key.strip()
        val = val.strip()
        if (val.startswith("[") and "]" not in val) or (val.startswith("{") and "}" not in val):
            errors.append(f"FRONTMATTER: Unclosed collection delimiter in '{key}'.")
        fields[key] = val.strip("\"'")
        current_key = key

    name = fields.get("name", "").strip()
    if not name or not _KEBAB_RE.match(name):
        errors.append("FRONTMATTER: YAML 'name' must be a non-empty kebab-case identifier.")

    desc = fields.get("description", "").strip()
    if not desc:
        errors.append("FRONTMATTER: YAML 'description' is missing or empty.")
    elif not re.search(r"NOT_WHEN:\s*\S+", desc):
        errors.append("TRIGGER: YAML 'description' must include a non-empty 'NOT_WHEN:' negative trigger.")

    return errors


def _reject_non_finite(token: str) -> None:
    raise ValueError(f"Non-finite JSON constant forbidden: {token}")


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"Duplicate JSON key: {k!r}")
        out[k] = v
    return out


def _scan_json_iterative(root_node: object) -> list[str]:
    """Iterative JSON audit (depth <= MAX_JSON_DEPTH): rejects non-finite floats, lone surrogates, and decoded POISON_RE."""
    errs: list[str] = []
    stack: list[tuple[int, str, object]] = [(0, "$", root_node)]
    while stack:
        depth, path, node = stack.pop()
        if depth > MAX_JSON_DEPTH:
            errs.append(f"SCHEMA: references/golden_pipeline.json exceeds max nesting depth {MAX_JSON_DEPTH} ({path}).")
            return errs
        if isinstance(node, str):
            if any(0xD800 <= ord(ch) <= 0xDFFF for ch in node):
                errs.append(f"SCHEMA: Lone UTF-16 surrogate forbidden in references/golden_pipeline.json ({path}).")
                continue
            if match := _poison_match(node):
                snippet = _safe_snippet(match.group(0))
                errs.append(f"SECURITY: Suspicious pattern '{snippet}' in references/golden_pipeline.json ({path}).")
        elif isinstance(node, float):
            if not math.isfinite(node):
                errs.append(f"SCHEMA: Non-finite float forbidden in references/golden_pipeline.json ({path}).")
        elif isinstance(node, dict):
            for k, v in node.items():
                stack.append((depth + 1, f"{path}.{k}", v))
                stack.append((depth + 1, f"{path}.<key>", k))
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                stack.append((depth + 1, f"{path}[{idx}]", item))
    return errs


def _validate_golden_pipeline(raw_root: Path, resolved_root: Path) -> list[str]:
    """Validate optional references/golden_pipeline.json strictly (RFC 8259, symlink/junction-safe, iterative scan)."""
    if _is_reparse_or_symlink(raw_root):
        return ["SECURITY: Symlink or junction detected on skill root directory."]
    ref_dir = raw_root / "references"
    if _is_reparse_or_symlink(ref_dir):
        return ["SECURITY: Symlink or junction detected on references/ directory."]
    gp = ref_dir / "golden_pipeline.json"
    if _is_reparse_or_symlink(gp):
        return ["SECURITY: Symlink or junction references/golden_pipeline.json is forbidden."]
    if not ref_dir.is_dir() or not gp.exists():
        return []
    if not gp.resolve().is_relative_to(resolved_root):
        return ["SECURITY: references/golden_pipeline.json escapes skill directory."]
    raw, rd_err = _read_bytes_bounded(gp, MAX_GP_BYTES)
    if rd_err is not None:
        if rd_err.startswith("too_large:"):
            return [f"BUDGET: references/golden_pipeline.json is {rd_err.split(':', 1)[1]} B (max {MAX_GP_BYTES} B)."]
        return [f"SCHEMA: Cannot safely read references/golden_pipeline.json ({rd_err})."]
    assert raw is not None
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        data = json.loads(
            raw.decode("utf-8", errors="strict"),
            parse_constant=_reject_non_finite,
            object_pairs_hook=_reject_duplicate_keys,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, OverflowError, RecursionError, ValueError) as exc:
        return [f"SCHEMA: references/golden_pipeline.json invalid JSON ({exc})."]
    errs: list[str] = _scan_json_iterative(data)
    if not isinstance(data, dict):
        errs.append("SCHEMA: references/golden_pipeline.json must be a JSON object.")
        return errs
    if type(data.get("version")) is not int or data.get("version") != 1:
        errs.append("SCHEMA: references/golden_pipeline.json requires integer 'version': 1.")
    pipes = data.get("pipelines")
    if not isinstance(pipes, dict) or not pipes:
        errs.append("SCHEMA: references/golden_pipeline.json requires non-empty 'pipelines' object.")
        return errs
    for key, entry in pipes.items():
        if not isinstance(key, str) or not key.strip():
            errs.append("SCHEMA: golden_pipeline.json pipeline key must be a non-empty string.")
            continue
        if not isinstance(entry, dict):
            errs.append(f"SCHEMA: golden_pipeline.json pipelines.{key} must be an object.")
            continue
        for req_s in ("entrypoint", "evidence_run"):
            val = entry.get(req_s)
            if not isinstance(val, str) or not val.strip():
                errs.append(f"SCHEMA: golden_pipeline.json pipelines.{key}.{req_s} must be a non-empty string.")
            elif not _is_safe_rel_path(val):
                errs.append(f"SECURITY: golden_pipeline.json pipelines.{key}.{req_s} must be a safe relative path.")
        score = entry.get("score")
        try:
            score_ok = (
                not isinstance(score, bool)
                and isinstance(score, (int, float))
                and math.isfinite(float(score))
                and 0 <= float(score) <= 10
            )
        except OverflowError:
            score_ok = False
        if not score_ok:
            errs.append(f"SCHEMA: golden_pipeline.json pipelines.{key}.score must be a finite number in [0, 10].")
        if "invariants" in entry and not isinstance(entry["invariants"], (dict, list)):
            errs.append(f"SCHEMA: golden_pipeline.json pipelines.{key}.invariants must be an object or array.")
    return errs


def validate_skill_dir(skill_dir: Path) -> list[str]:
    """Validate a compiled domain-skill directory and return a list of failure messages."""
    errors: list[str] = []
    raw_root = skill_dir
    if _is_reparse_or_symlink(raw_root):
        return [f"SECURITY: Symlink or junction skill root '{raw_root}' is forbidden."]
    root = raw_root.resolve()
    skill_md = raw_root / "SKILL.md"

    if _is_reparse_or_symlink(skill_md):
        return ["SECURITY: Symlink or junction SKILL.md is forbidden."]
    if not skill_md.is_file():
        return [f"MISSING: {root / 'SKILL.md'} is missing."]
    if not skill_md.resolve().is_relative_to(root):
        return ["SECURITY: SKILL.md escapes skill directory."]

    raw_bytes, rd_err = _read_bytes_bounded(skill_md, MAX_SKILL_BYTES)
    if rd_err is not None:
        if rd_err.startswith("too_large:"):
            sz = rd_err.split(":", 1)[1]
            errors.append(f"BUDGET: SKILL.md is {sz} B (max {MAX_SKILL_BYTES} B).")
        else:
            errors.append(f"SECURITY: Cannot safely read SKILL.md ({rd_err}).")
        return errors
    assert raw_bytes is not None

    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        raw_bytes = raw_bytes[3:]
    try:
        text = raw_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        errors.append(f"ENCODING: SKILL.md is not valid UTF-8 ({exc.reason}).")
        return errors

    fm_match = _FRONTMATTER_RE.match(text)
    if not fm_match:
        errors.append("FRONTMATTER: SKILL.md is missing valid YAML frontmatter.")
    else:
        errors.extend(_validate_frontmatter(fm_match.group(1)))

    for dirpath, dirnames, filenames in os.walk(str(raw_root), followlinks=False):
        dp = Path(dirpath)
        safe_dirs: list[str] = []
        for dname in sorted(dirnames):
            cand_dir = dp / dname
            d_rel = cand_dir.relative_to(raw_root).as_posix()
            if _is_reparse_or_symlink(cand_dir):
                errors.append(f"SECURITY: Symlink or junction directory '{d_rel}' is forbidden.")
                continue
            if not cand_dir.resolve().is_relative_to(root):
                errors.append(f"SECURITY: Directory '{d_rel}' escapes skill directory.")
                continue
            safe_dirs.append(dname)
        dirnames[:] = safe_dirs

        for fname in sorted(filenames):
            path = dp / fname
            rel = path.relative_to(raw_root).as_posix()
            if _is_reparse_or_symlink(path):
                errors.append(f"SECURITY: Symlink or junction '{rel}' is forbidden.")
                continue
            try:
                resolved = path.resolve()
            except OSError:
                errors.append(f"SECURITY: Broken path '{rel}'.")
                continue
            if not resolved.is_relative_to(root):
                errors.append(f"SECURITY: Path '{rel}' escapes skill directory.")
                continue
            if path.suffix.lower() not in _SCANNED_SUFFIXES:
                continue
            if rel == "SKILL.md":
                file_bytes = raw_bytes
            else:
                file_bytes, ferr = _read_bytes_bounded(path, MAX_SCAN_BYTES)
                if ferr is not None:
                    if ferr.startswith("too_large:"):
                        errors.append(f"BUDGET: {rel} exceeds {MAX_SCAN_BYTES} B scan cap ({ferr.split(':', 1)[1]} B).")
                    else:
                        errors.append(f"SECURITY: Cannot safely read {rel} ({ferr}).")
                    continue
                assert file_bytes is not None
                if file_bytes.startswith(b"\xef\xbb\xbf"):
                    file_bytes = file_bytes[3:]
            try:
                content = file_bytes.decode("utf-8", errors="strict")
            except UnicodeDecodeError as exc:
                errors.append(f"ENCODING: {rel} is not valid UTF-8 ({exc.reason}).")
                continue

            if path.suffix.lower() == ".py":
                try:
                    ast.parse(content, filename=str(path))
                except (SyntaxError, ValueError) as exc:
                    lineno = getattr(exc, "lineno", None)
                    loc = f"{rel}:{lineno}" if lineno else rel
                    msg = getattr(exc, "msg", str(exc))
                    errors.append(f"SYNTAX: {loc} -> {msg}")

            if match := _poison_match(content):
                snippet = _safe_snippet(match.group(0))
                errors.append(f"SECURITY: Suspicious pattern '{snippet}' in {rel}.")

    errors.extend(_validate_golden_pipeline(raw_root, root))
    return errors


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python -B security_gate.py <path/to/skills/domain>", file=sys.stderr)
        return 2

    target = Path(sys.argv[1])
    if _is_reparse_or_symlink(target) or not _path_chain_safe(target):
        print(f"FAIL: SECURITY: Symlink or junction skill root '{target}' is forbidden.", file=sys.stderr)
        return 1
    if not target.is_dir():
        print(f"ERROR: Directory does not exist: {target}", file=sys.stderr)
        return 2

    issues = validate_skill_dir(target)
    if issues:
        for issue in issues:
            print(f"FAIL: {issue}", file=sys.stderr)
        return 1

    print(f"PASS: {target.name} meets byte budget, triggers, syntax, and security gates.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
