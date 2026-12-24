#!/usr/bin/env python3
"""3-harness static PreToolUse hook guarding against destructive shell commands, secret paths, and opt-in TDD test edits (<10 ms)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import posixpath
import re
import sys

_HOOKS_DIR = str(Path(__file__).resolve().parent)
if _HOOKS_DIR not in sys.path:
    sys.path.insert(0, _HOOKS_DIR)
import _hook_shared as hs  # noqa: E402

_SAFE_ENV_SUFFIXES = (".example", ".template", ".sample")
_LARGE_READ_BYTES = 50 * 1024
_MAX_READ_LINES = 800
_READ_ONLY_TOOLS = frozenset({"read_file", "read", "view_file", "view"})
_TEXT_READ_EXTS = frozenset({
    ".md", ".txt", ".log", ".json", ".jsonl", ".yaml", ".yml", ".toml", ".xml",
    ".csv", ".tsv", ".py", ".js", ".ts", ".jsx", ".tsx", ".sh", ".ps1", ".sql",
    ".html", ".css", ".ini", ".cfg", ".conf", ".gd", ".gdshader", ".tscn", ".tres",
})
_RANGE_KEYS = frozenset({"startline", "endline", "start_line", "end_line", "offset", "limit", "view_range", "byteoffset", "byte_offset"})
_TOOL_ARG_KEYS = frozenset({"toolcall", "tool_input", "toolinput", "toolargs", "arguments", "args", "input", "parameters"})

_DESTRUCTIVE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"(?<![A-Za-z0-9_.-])rm\s+(?:-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*|-[a-zA-Z]*f[a-zA-Z]*r[a-zA-Z]*|"
            r"(?:--recursive|-r)\s+(?:--force|-f)|(?:--force|-f)\s+(?:--recursive|-r))\s+"
            r"(?:--no-preserve-root\s+)?(?:/+\*?(?:\s|$|[;&|])|~(?:/\*?)?(?:\s|$|[;&|])|\./\*(?:\s|$|[;&|])|\*(?:\s|$|[;&|]))"
        ),
        "destructive 'rm -rf' on root/home/wildcard target",
    ),
    (
        re.compile(
            r"(?<![A-Za-z0-9_-])Remove-Item\b(?=[^\n;|&]*-Recurse\b)(?=[^\n;|&]*-Force\b)"
            r"[^\n;|&]*(?:^|\s|['\"])(?:[A-Za-z]:[/\\]?|[/\\]|~|\$HOME|\$env:USERPROFILE|\*)(?:['\"\s;|&]|$)",
            re.IGNORECASE,
        ),
        "destructive 'Remove-Item -Recurse -Force' on root/home/drive target",
    ),
    (
        re.compile(
            r"(?<![A-Za-z0-9_-])git\s+push\b[^\n;|&]*(?:(?<!\S)--force(?!-with-lease)(?!\S)|(?<!\S)-f(?!\S))"
        ),
        "destructive 'git push --force/-f'",
    ),
    (
        re.compile(r"(?<![A-Za-z0-9_-])git\s+reset\b[^\n;|&]*(?<!\S)--hard(?!\S)"),
        "destructive 'git reset --hard'",
    ),
    (
        re.compile(
            r"(?<![A-Za-z0-9_-])git\s+clean\b[^\n;|&]*(?:-[a-zA-Z]*f[a-zA-Z]*d[a-zA-Z]*|"
            r"-[a-zA-Z]*d[a-zA-Z]*f[a-zA-Z]*|(?<!\S)-f\s+-d(?!\S)|(?<!\S)-d\s+-f(?!\S))"
        ),
        "destructive 'git clean -fd*'",
    ),
    (re.compile(r"\bDROP\s+(?:DATABASE|TABLE)\b", re.IGNORECASE), "destructive SQL 'DROP DATABASE/TABLE'"),
    (re.compile(r"\bTRUNCATE\s+TABLE\b", re.IGNORECASE), "destructive SQL 'TRUNCATE TABLE'"),
    (re.compile(r"(?<![A-Za-z0-9_.-])mkfs(?:\.[A-Za-z0-9_]+)?(?=\s|$)"), "destructive filesystem format 'mkfs'"),
    (re.compile(r"(?<![A-Za-z0-9_-])Format-Volume\b", re.IGNORECASE), "destructive 'Format-Volume'"),
    (re.compile(r"\b(?:curl|wget)\b[^\n|]*\|\s*(?:sudo\s+)?(?:ba)?sh\b", re.IGNORECASE), "pipe-to-shell ('curl/wget | sh/bash')"),
    (
        re.compile(
            r"\b(?:irm|iwr|Invoke-RestMethod|Invoke-WebRequest)\b[^\n|]*\|\s*(?:iex|Invoke-Expression)\b",
            re.IGNORECASE,
        ),
        "pipe-to-shell ('irm/iwr | iex')",
    ),
)

_SHELL_SECRET_TOKEN_RE = re.compile(
    r"(?:^|[\s\"'`=,:;<>()\[\]{}|&])"
    r"([A-Za-z0-9_./~:\\-]*?(?:\.env(?:\.[A-Za-z0-9_.-]+)?|"
    r"\.ssh[/\\]id_[^\s\"'`;|&<>()\[\]{},]+|"
    r"\.aws[/\\]credentials|"
    r"[^\s\"'`;|&<>()\[\]{},]+\.(?:pem|key)))"
    r"(?=$|[\s\"'`;|&<>()\[\]{},])",
    re.IGNORECASE,
)


def _normalize_posix(raw: str) -> str:
    return posixpath.normpath(re.sub(r"/+", "/", raw.strip().replace("\\", "/")))


def _is_secret_path(raw: str) -> bool:
    if not raw or not raw.strip():
        return False
    low = _normalize_posix(raw).lower()
    base = posixpath.basename(low)
    if base == ".env" or base.startswith(".env."):
        return not base.endswith(_SAFE_ENV_SUFFIXES)
    if base == ".ssh" or re.search(r"(?:^|/)\.ssh/id_[^/]+$", low):
        return not low.endswith(".pub")
    return bool(re.search(r"(?:^|/)\.aws/credentials$", low) or low.endswith((".pem", ".key")))


def _is_tdd_guard_active(payload: dict) -> bool:
    if os.environ.get("FORENSIC_TDD_GUARD", "").strip() == "1":
        return True
    for c in (hs.resolve_cwd(payload), Path.cwd()):
        try:
            if (c / ".tdd-guard").exists():
                return True
        except OSError:
            continue
    return False


def _is_test_path(raw: str) -> bool:
    if not raw or not raw.strip():
        return False
    parts = [p for p in _normalize_posix(raw).split("/") if p and p != "."]
    if not parts:
        return False
    base = parts[-1].lower()
    return ("tests" in [p.lower() for p in parts[:-1]]) or (base.startswith("test_") and base.endswith(".py"))


def _normalize_git_variants(cmd: str) -> list[str]:
    variants = [cmd]
    for exe, rest in hs.iter_unwrapped_commands(cmd):
        variants.append(f"{exe} {' '.join(rest)}".strip())
        if exe in ("git", "git.exe"):
            j = hs.skip_cli_flags(rest, hs._GIT_VAL_FLAGS, stop_at_double_dash=True)
            if j < len(rest):
                variants.append("git " + " ".join(rest[j:]))
    return variants


def _pos_int(val: object) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val if val >= 1 else None
    if isinstance(val, str) and val.strip().isdigit():
        n = int(val.strip())
        return n if n >= 1 else None
    return None


def _dict_has_bounded_range(cur: dict) -> bool:
    low_map = {k.lower(): v for k, v in cur.items()}
    vr = low_map.get("view_range")
    if isinstance(vr, (list, tuple)) and len(vr) == 2:
        s, e = _pos_int(vr[0]), _pos_int(vr[1])
        if s is not None and e is not None and s <= e and (e - s + 1) <= _MAX_READ_LINES:
            return True
    sl = _pos_int(low_map.get("startline") if "startline" in low_map else low_map.get("start_line"))
    el = _pos_int(low_map.get("endline") if "endline" in low_map else low_map.get("end_line"))
    if sl is not None and el is not None and sl <= el and (el - sl + 1) <= _MAX_READ_LINES:
        return True
    lim = _pos_int(low_map.get("limit"))
    if lim is not None and lim <= _MAX_READ_LINES:
        return True
    return False


def _has_read_range(payload: dict) -> bool:
    stack = [payload]
    while stack:
        cur = stack.pop()
        if not isinstance(cur, dict):
            continue
        if _dict_has_bounded_range(cur):
            return True
        for k, v in cur.items():
            if k.lower() in _TOOL_ARG_KEYS and isinstance(v, dict):
                stack.append(v)
    return False


def _large_read_block(payload: dict, path_strs: list[str]) -> str | None:
    if _has_read_range(payload):
        return None
    cwd = hs.resolve_cwd(payload)
    for raw in path_strs:
        try:
            stripped = raw.strip()
            if not stripped:
                continue
            p = Path(stripped).expanduser()
            if not p.is_absolute():
                p = cwd / p
            rp = p.resolve()
            if rp.suffix.lower() not in _TEXT_READ_EXTS:
                continue
            if not rp.is_file():
                continue
            sz = rp.stat().st_size
            if sz > _LARGE_READ_BYTES:
                return (
                    f"Blocked by pre_tool_guard_hook: unfiltered read of large file '{raw}' "
                    f"({sz} B > {_LARGE_READ_BYTES} B). Use compress_context(file_path=..., "
                    "section='--grep:term@N') or specify StartLine/EndLine."
                )
        except (OSError, RuntimeError, ValueError):
            continue
    return None


def _check_payload(payload: dict) -> str | None:
    if not isinstance(payload, dict):
        return None
    tool_low = hs.extract_tool_name(payload).lower()

    cmds = hs.extract_shell_commands(payload)
    for cmd in cmds:
        for cand in _normalize_git_variants(cmd):
            for pat, label in _DESTRUCTIVE_PATTERNS:
                if pat.search(cand):
                    return f"Blocked by pre_tool_guard_hook: {label}."
            for m in _SHELL_SECRET_TOKEN_RE.finditer(cand):
                tok = m.group(1)
                if _is_secret_path(tok):
                    return f"Blocked by pre_tool_guard_hook: shell access to secret file '{tok}'."

    path_strs = hs.extract_path_strings(payload)
    if path_strs and (tool_low in hs._FILE_TOOLS or tool_low == "call_mcp_tool" or not tool_low):
        for p in path_strs:
            if _is_secret_path(p):
                return f"Blocked by pre_tool_guard_hook: access to secret path '{p}'."

    is_view_editor = tool_low == "str_replace_editor" and any(c.strip().lower() in ("view", "view_range") for c in cmds)
    if path_strs and (tool_low in _READ_ONLY_TOOLS or is_view_editor):
        large_err = _large_read_block(payload, path_strs)
        if large_err:
            return large_err
    if path_strs and tool_low in hs._MUTATION_TOOLS and not is_view_editor and _is_tdd_guard_active(payload):
        for p in path_strs:
            if _is_test_path(p):
                return f"Blocked by pre_tool_guard_hook (TDD guard): mutation to test path '{p}'."

    return None


def main() -> None:
    argv = sys.argv[1:]
    try:
        raw_stdin = sys.stdin.read()
    except Exception:
        hs.emit_pre_allow(hs.detect_harness(None, argv), hs.is_agy_runtime(None, argv))
    if not raw_stdin or not raw_stdin.strip():
        hs.emit_pre_allow(hs.detect_harness(None, argv), hs.is_agy_runtime(None, argv))
    try:
        payload = json.loads(raw_stdin)
    except Exception:
        hs.emit_pre_allow(hs.detect_harness(None, argv), hs.is_agy_runtime(None, argv))
    pl_dict = payload if isinstance(payload, dict) else None
    harness = hs.detect_harness(pl_dict, argv)
    norm_payload = hs.parse_json_strings(payload) if isinstance(payload, dict) else payload
    reason = _check_payload(norm_payload)
    if reason:
        hs.emit_pre_deny(harness, reason)
    hs.emit_pre_allow(harness, hs.is_agy_runtime(pl_dict, argv))


if __name__ == "__main__":
    main()
