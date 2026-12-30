#!/usr/bin/env python3
"""Shared pure-stdlib helpers for 3-harness lifecycle hooks (payload, shell unwrapping, and .harness/state/ ledgers)."""
from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import stat
import tempfile
import time
import unicodedata

LEDGER_TTL_S = 14400.0

_SKIP_TOP_KEYS = frozenset({
    "cwd", "workspacePaths", "workspace_paths", "hookEventName", "hook_event_name",
    "tool_name", "toolName", "tool", "conversationId", "conversation_id",
    "sessionId", "session_id", "transcriptPath",
    "artifactDirectoryPath", "modelName", "lastUserInput", "stepIdx",
    "invocationNum", "initialNumSteps", "executionNum", "terminationReason",
    "fullyIdle", "prompt", "stop_hook_active",
})
_PATH_KEYS = frozenset({
    "Path", "path", "file", "file_path", "filepath", "notebook_path",
    "TargetFile", "AbsolutePath", "targetFile", "filePath", "paths", "files",
    "SearchDirectory", "SearchPath", "DirectoryPath", "filePaths", "file_paths",
    "target_file", "target_path", "dirPath", "directory", "Directory",
})
_SHELL_CMD_KEYS = frozenset({"CommandLine", "command", "cmd"})
_SKIP_TOP_KEYS_LOWER = frozenset(k.lower() for k in _SKIP_TOP_KEYS)
_PATH_KEYS_LOWER = frozenset(k.lower() for k in _PATH_KEYS)
_SHELL_CMD_KEYS_LOWER = frozenset(k.lower() for k in _SHELL_CMD_KEYS)
_JSON_STR_ARG_KEYS_LOWER = frozenset({
    "toolargs", "tool_input", "toolinput", "arguments", "args",
    "toolresult", "input", "parameters", "toolcall",
})
_SAFE_BASE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_MUTATION_TOOLS = frozenset({
    "edit", "write", "multiedit", "notebookedit", "create",
    "edit_file", "write_file", "write_to_file",
    "replace_file_content", "multi_replace_file_content",
    "editfile", "writefile", "create_file", "str_replace_editor",
    "replace_string_in_file", "multi_replace_string_in_file",
    "insert_edit_into_file", "apply_patch",
})
_FILE_TOOLS = _MUTATION_TOOLS | frozenset({
    "read", "view", "grep", "glob", "list_dir",
    "read_file", "view_file", "view_file_outline", "view_code_item",
    "find_by_name", "grep_search", "mcp_context-compressor_compress_context",
})
_SHELL_TOOLS = frozenset({"run_command", "bash", "powershell", "pwsh", "terminal", "shell", "exec"})

_GIT_VAL_FLAGS = frozenset({
    "-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--exec-path",
})
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*")
_SHELL_VAL_FLAGS = {
    "env": frozenset({"-u", "-c", "--unset", "--chdir"}),
    "sudo": frozenset({"-u", "-g", "-h", "-p", "-c", "-r", "-t"}),
    "nice": frozenset({"-n", "--adjustment"}),
}
_MULTI_ARG_SHELLS = frozenset({"cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe"})
_POSIX_SHELLS = frozenset({"bash", "sh", "zsh", "dash"})
_SHELL_UNWRAP_FLAGS = {
    "cmd": frozenset({"/c", "/k"}),
    "cmd.exe": frozenset({"/c", "/k"}),
    "powershell": frozenset({"-c", "-command"}),
    "powershell.exe": frozenset({"-c", "-command"}),
    "pwsh": frozenset({"-c", "-command"}),
    "pwsh.exe": frozenset({"-c", "-command"}),
}
_COPILOT_EVENTS = frozenset({"preToolUse", "postToolUse", "agentStop", "subagentStop", "sessionStart"})
_SKIP_SCAN_DIRS = frozenset({
    ".git", ".harness", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
})


def extract_tool_name(payload: dict) -> str:
    tc = None
    for k, v in payload.items():
        if k.lower() == "toolcall" and isinstance(v, dict):
            tc = v
            break
    tc_name = ""
    if isinstance(tc, dict):
        for k, v in tc.items():
            if k.lower() == "name" and v is not None:
                tc_name = str(v)
                break
    if not tc_name:
        for k, v in payload.items():
            if k.lower() in ("tool_name", "toolname", "tool") and v is not None and str(v).strip():
                tc_name = str(v)
                break
    return tc_name.strip()


def is_agy_runtime(payload: dict | None, argv: list[str], stop_mode: bool = False) -> bool:
    if "--copilot" in argv or "--claude" in argv or os.environ.get("CLAUDE_PROJECT_DIR") or os.environ.get("CLAUDE_CODE"):
        return False
    if "--antigravity" in argv:
        return True
    if not isinstance(payload, dict):
        return False
    if stop_mode:
        return any(k in payload for k in ("executionNum", "fullyIdle", "terminationReason"))
    if any(k in payload for k in ("toolArgs", "toolResult")):
        return False
    if str(payload.get("hookEventName") or "") in _COPILOT_EVENTS:
        return False
    return any(k in payload for k in ("toolCall", "workspacePaths", "workspace_paths", "stepIdx", "artifactDirectoryPath"))


def detect_harness(payload: dict | None, argv: list[str]) -> str:
    if "--copilot" in argv:
        return "copilot"
    if "--claude" in argv or os.environ.get("CLAUDE_PROJECT_DIR") or os.environ.get("CLAUDE_CODE"):
        return "claude"
    if "--antigravity" in argv:
        return "antigravity"
    if isinstance(payload, dict):
        if any(k in payload for k in ("toolArgs", "toolResult")):
            return "copilot"
        if str(payload.get("hookEventName") or "") in _COPILOT_EVENTS:
            return "copilot"
    return "antigravity"


def parse_json_strings(obj, depth: int = 0):
    if depth >= 3:
        return obj
    if isinstance(obj, str):
        s = obj.lstrip()
        if s.startswith(("{", "[")):
            try:
                return parse_json_strings(json.loads(obj), depth + 1)
            except Exception:
                return obj
        return obj
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k.lower() in _JSON_STR_ARG_KEYS_LOWER and isinstance(v, str):
                out[k] = parse_json_strings(v, depth + 1)
            elif isinstance(v, (dict, list)):
                out[k] = parse_json_strings(v, depth + 1)
            else:
                out[k] = v
        return out
    if isinstance(obj, list):
        return [parse_json_strings(it, depth + 1) for it in obj]
    return obj


def resolve_cwd(payload: dict) -> Path:
    raw = payload.get("cwd")
    if not raw:
        for key in ("workspacePaths", "workspace_paths"):
            vals = payload.get(key)
            if isinstance(vals, list) and vals:
                raw = vals[0]
                break
    if raw:
        try:
            return Path(str(raw)).expanduser().resolve()
        except Exception:
            pass
    return Path.cwd().resolve()


def session_id(payload: dict) -> str:
    for key in ("conversationId", "conversation_id", "sessionId", "session_id"):
        val = payload.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return "default"


def root_session_id(payload: dict) -> str:
    for key in ("rootConversationId", "root_conversation_id"):
        val = payload.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return session_id(payload)


def extract_last_user_input(payload: dict) -> str:
    for key in ("lastUserInput", "last_user_input"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def iter_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from iter_strings(v)
    elif isinstance(obj, list):
        for it in obj:
            yield from iter_strings(it)


def extract_path_strings(obj) -> list[str]:
    out: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = k.lower()
            if kl in _PATH_KEYS_LOWER:
                out.extend(s for s in iter_strings(v) if s.strip())
            elif kl not in _SKIP_TOP_KEYS_LOWER and isinstance(v, (dict, list)):
                out.extend(extract_path_strings(v))
    elif isinstance(obj, list):
        for it in obj:
            out.extend(extract_path_strings(it))
    return out


def extract_shell_commands(obj) -> list[str]:
    cmds: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = k.lower()
            if kl in _SHELL_CMD_KEYS_LOWER and isinstance(v, str) and v.strip():
                cmds.append(v)
            elif kl not in _SKIP_TOP_KEYS_LOWER and isinstance(v, (dict, list)):
                cmds.extend(extract_shell_commands(v))
    elif isinstance(obj, list):
        for it in obj:
            cmds.extend(extract_shell_commands(it))
    return cmds


def resolve_target_paths(payload: dict, cwd: Path) -> list[Path]:
    out: list[Path] = []
    seen: set[Path] = set()
    for raw in extract_path_strings(payload):
        try:
            p = Path(raw.strip()).expanduser()
            rp = (cwd / p).resolve() if not p.is_absolute() else p.resolve()
        except Exception:
            continue
        if rp not in seen:
            seen.add(rp)
            out.append(rp)
    return out


def split_shell_segments(cmd: str) -> list[str]:
    is_cmd = bool(re.match(r"^\s*(?:cmd(?:\.exe)?)\b", cmd, re.IGNORECASE))
    segs: list[str] = []
    cur: list[str] = []
    in_sq = False
    in_dq = False
    for i, ch in enumerate(cmd):
        if ch == "'" and not in_dq and not is_cmd:
            if in_sq or i == 0 or cmd[i - 1] in " \t=;|&(\n\"":
                in_sq = not in_sq
            cur.append(ch)
        elif ch == '"' and not in_sq and (i == 0 or cmd[i - 1] != "\\"):
            in_dq = not in_dq
            cur.append(ch)
        elif not in_sq and not in_dq and ch in ";&|\r\n":
            s = "".join(cur).strip()
            if s:
                segs.append(s)
            cur = []
        else:
            cur.append(ch)
    if in_sq and not is_cmd:
        return [s.strip() for s in re.split(r"[;&|\r\n]+", cmd) if s.strip()]
    s = "".join(cur).strip()
    if s:
        segs.append(s)
    return segs


def tok_shell_seg(seg: str) -> list[str]:
    is_cmd = bool(re.match(r"^\s*(?:cmd(?:\.exe)?)\b", seg, re.IGNORECASE))
    if os.name == "nt" or is_cmd:
        lex = shlex.shlex(seg, posix=True)
        lex.whitespace_split = True
        lex.escape = ""
        lex.commenters = ""
        if is_cmd:
            lex.quotes = '"'
        try:
            return list(lex)
        except ValueError:
            return seg.split()
    try:
        return shlex.split(seg, posix=True)
    except ValueError:
        return seg.split()


def unwrap_flag_match(exe: str, arg_l: str) -> bool:
    if exe in _SHELL_UNWRAP_FLAGS:
        return arg_l in _SHELL_UNWRAP_FLAGS[exe]
    if exe in _POSIX_SHELLS:
        return bool(re.match(r"^-[a-z]*c$", arg_l) or arg_l == "--command")
    return False


def skip_cli_flags(tokens: list[str], val_flags: frozenset[str], stop_at_double_dash: bool = False) -> int:
    j = 0
    while j < len(tokens):
        t = tokens[j].strip("\"'")
        if stop_at_double_dash and t == "--":
            return j + 1
        if t in val_flags:
            j += 2
        elif t.startswith("-"):
            j += 1
        else:
            break
    return j


def iter_unwrapped_commands(cmd: str, depth: int = 0) -> list[tuple[str, list[str]]]:
    """Unwrap shell segments (env/sudo/nice/cmd/powershell/bash) into (exe_lower, rest_tokens)."""
    out: list[tuple[str, list[str]]] = []
    if depth > 3:
        return out
    for seg in split_shell_segments(cmd):
        toks = tok_shell_seg(seg)
        idx, env_split = 0, False
        while idx < len(toks):
            t = toks[idx].strip("\"'")
            base = Path(t).name.lower()
            if _ENV_ASSIGN_RE.match(t) or base in ("command", "nohup"):
                idx += 2 if (base == "command" and idx + 1 < len(toks) and toks[idx + 1] in ("-p", "-v", "-V")) else 1
                continue
            if base in _SHELL_VAL_FLAGS:
                idx += 1
                vflags = _SHELL_VAL_FLAGS[base]
                while idx < len(toks):
                    nxt = toks[idx].strip("\"'")
                    nxt_l = nxt.lower()
                    if base == "env" and nxt_l in ("-s", "--split-string") and idx + 1 < len(toks):
                        out.extend(iter_unwrapped_commands(" ".join([toks[idx + 1], *toks[idx + 2 :]]), depth + 1))
                        env_split = True
                        break
                    if base == "env" and nxt_l.startswith("--split-string="):
                        out.extend(iter_unwrapped_commands(" ".join([nxt.split("=", 1)[1], *toks[idx + 1 :]]), depth + 1))
                        env_split = True
                        break
                    if nxt_l in vflags or (base == "env" and _ENV_ASSIGN_RE.match(nxt)):
                        idx += 2 if nxt_l in vflags else 1
                    elif nxt.startswith("-"):
                        idx += 1
                    else:
                        break
                if env_split:
                    break
                continue
            break
        if env_split or idx >= len(toks):
            continue
        exe = Path(toks[idx].strip("\"'")).name.lower()
        rest = toks[idx + 1 :]
        out.append((exe, rest))
        if exe in _SHELL_UNWRAP_FLAGS or exe in _POSIX_SHELLS:
            for j, arg in enumerate(rest):
                if unwrap_flag_match(exe, arg.strip("\"'").lower()) and j + 1 < len(rest):
                    inner = " ".join(rest[j + 1 :] if exe in _MULTI_ARG_SHELLS else [rest[j + 1]])
                    out.extend(iter_unwrapped_commands(inner, depth + 1))
                    break
    return out


def emit_pre_allow(harness: str, agy_runtime: bool) -> None:
    print('{"decision": "allow"}' if (harness == "antigravity" and agy_runtime) else "{}")
    raise SystemExit(0)


def emit_pre_deny(harness: str, reason: str) -> None:
    import sys as _sys
    if harness == "copilot":
        print(json.dumps({"permissionDecision": "deny", "permissionDecisionReason": reason}, ensure_ascii=False))
        raise SystemExit(0)
    if harness == "claude":
        print(reason, file=_sys.stderr)
        raise SystemExit(2)
    print(json.dumps({"decision": "deny", "reason": reason}, ensure_ascii=False))
    raise SystemExit(0)


def is_harness_path(path: Path) -> bool:
    return ".harness" in path.parts


def resolve_state_root(cwd: Path) -> Path:
    """Walk up from cwd.resolve() (up to 8 parents) to nearest repo/harness/docs root, else cwd.resolve()."""
    try:
        start = cwd.expanduser().resolve()
    except Exception:
        start = Path.cwd().resolve()
    if start.is_file():
        start = start.parent
    cur = start
    for _ in range(9):
        if (
            (cur / ".git").exists()
            or (cur / ".harness").is_dir()
            or (cur / "docs" / "index.md").is_file()
            or (cur / "scripts" / "sync_harness_rules.py").is_file()
        ):
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    return start


def ledger_dir(cwd: Path) -> Path:
    root = resolve_state_root(cwd)
    hdir = root / ".harness"
    sdir = hdir / "state"
    if has_symlink_ancestor(sdir, stop_at=root):
        raise RuntimeError(f"Refusing to use symlink/reparse harness path: {sdir}")
    sdir.mkdir(parents=True, exist_ok=True)
    gi = hdir / ".gitignore"
    if is_symlink_or_reparse(gi):
        raise RuntimeError(f"Refusing to write symlink/reparse gitignore: {gi}")
    if not gi.is_file():
        try:
            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(str(gi), flags)
            try:
                os.write(fd, b"*\n")
            finally:
                os.close(fd)
        except FileExistsError:
            pass
    if os.name != "nt":
        try:
            os.chmod(sdir, 0o700)
        except OSError:
            pass
    return sdir


def ledger_key(root: Path, sid: str) -> str:
    return hashlib.sha256(f"{root}|{sid}".encode("utf-8")).hexdigest()[:16]


_ALLOWED_JUDGE_NAMES = frozenset({"blind-mcp-judge", "forensic-audit-skills:blind-mcp-judge"})


def is_exact_judge_name(raw: object) -> bool:
    """Allow strictly bare 'blind-mcp-judge' or 'forensic-audit-skills:blind-mcp-judge'."""
    if not isinstance(raw, str):
        return False
    return raw.strip().lower() in _ALLOWED_JUDGE_NAMES


def is_symlink_or_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & 0x0400)


def has_symlink_ancestor(path: Path, stop_at: Path | None = None) -> bool:
    """Return True if path or any parent up to stop_at (inclusive of path, exclusive of stop_at) is a symlink/junction."""
    cur = Path(os.path.abspath(str(path)))
    stop_norm = os.path.normcase(os.path.abspath(str(stop_at))) if stop_at is not None else None
    for _ in range(16):
        if is_symlink_or_reparse(cur):
            return True
        parent = cur.parent
        if parent == cur:
            break
        if stop_norm is not None and os.path.normcase(str(parent)) == stop_norm:
            break
        cur = parent
    return False


def sanitize_basename(name: str) -> str:
    cleaned = _SAFE_BASE_RE.sub("", "".join(
        ch for ch in str(name)
        if not unicodedata.category(ch).startswith("C")
    )).strip(".")[:48]
    return cleaned or "file"


def sanitize_hint_text(text: str, max_len: int = 200) -> str:
    stripped = "".join(
        " " if ch in ("\r", "\n", "\t") else ch
        for ch in str(text)
        if ch in ("\r", "\n", "\t") or not unicodedata.category(ch).startswith("C")
    )
    collapsed = " ".join(stripped.split())
    return collapsed[:max_len]


def atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_str = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_str)
    try:
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        with os.fdopen(fd, "wb") as fh:
            fd = -1
            fh.write(payload)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError as exc:
                if exc.errno not in (errno.EINVAL, errno.EBADF, errno.EROFS):
                    import sys as _sys
                    print(f"[WARN] atomic_write_json fsync failed for {path}: {exc}", file=_sys.stderr)
        for attempt in range(5):
            try:
                os.replace(tmp_path, path)
                return
            except OSError as exc:
                winerr = getattr(exc, "winerror", None)
                if exc.errno == errno.EACCES or winerr in (5, 32):
                    if attempt < 4:
                        time.sleep(0.01 * (attempt + 1))
                        continue
                raise
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


@contextlib.contextmanager
def file_lock(lock_path: Path):
    import sys as _sys
    if lock_path.parent.name.lower() == "state" and lock_path.parent.parent.name.lower() == ".harness":
        stop_root: Path | None = lock_path.parent.parent.parent
    else:
        stop_root = lock_path.parent
    if has_symlink_ancestor(lock_path, stop_at=stop_root):
        raise RuntimeError(f"Refusing to lock symlink/reparse path: {lock_path}")
    fh = None
    locked_mode = ""
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(lock_path, "a+b")
        if os.name == "nt":
            import msvcrt
            deadline = time.monotonic() + 2.0
            while True:
                try:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    locked_mode = "nt"
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.02)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            locked_mode = "posix"
    except Exception as exc:
        if fh is not None:
            try:
                fh.close()
            except OSError:
                pass
        print(f"[ERROR] file_lock failed for {lock_path}: {exc}", file=_sys.stderr)
        raise
    try:
        yield
    finally:
        if fh is not None:
            try:
                if locked_mode == "nt":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                elif locked_mode == "posix":
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass
            try:
                fh.close()
            except OSError:
                pass


def ledger_path(cwd: Path, sid: str) -> Path:
    root = resolve_state_root(cwd)
    return ledger_dir(cwd) / f"{ledger_key(root, sid)}.json"


def hints_state_file(cwd: Path, sid: str, create_dir: bool = True) -> Path:
    root = resolve_state_root(cwd)
    sdir = ledger_dir(cwd) if create_dir else (root / ".harness" / "state")
    return sdir / f"hints_{ledger_key(cwd.resolve(), sid)}.json"


def _candidate_state_dirs(cwd: Path, extra_roots: list[Path] | None = None) -> list[Path]:
    dirs: list[Path] = []
    seen: set[Path] = set()

    def _add_root(r: Path) -> None:
        sd = r / ".harness" / "state"
        if sd.is_dir():
            rp = sd.resolve()
            if rp not in seen:
                seen.add(rp)
                dirs.append(rp)

    cwd_res = cwd.resolve()
    _add_root(resolve_state_root(cwd_res))
    _add_root(cwd_res)
    for er in extra_roots or []:
        er_res = er.resolve()
        _add_root(resolve_state_root(er_res))
        _add_root(er_res)

    if cwd_res.is_dir():
        base_depth = len(cwd_res.parts)
        for root_str, dirnames, _ in os.walk(cwd_res):
            rp = Path(root_str)
            if (len(rp.parts) - base_depth) >= 6:
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if d not in _SKIP_SCAN_DIRS]
            for d in dirnames:
                _add_root(rp / d)
    return dirs


def find_matching_ledgers(
    cwd: Path, sid: str, extra_roots: list[Path] | None = None
) -> list[tuple[Path, dict]]:
    now = time.time()
    out: list[tuple[Path, dict]] = []
    seen_files: set[Path] = set()
    cwd_res = cwd.resolve()
    roots = [cwd_res]
    for er in extra_roots or []:
        rp = er.resolve()
        if rp not in roots:
            roots.append(rp)

    for sdir in _candidate_state_dirs(cwd_res, extra_roots):
        try:
            files = sorted(sdir.glob("*.json"))
        except OSError:
            continue
        for fp in files:
            if fp.name.startswith(("stop_retry_", "hints_", "research_")):
                continue
            rp_file = fp.resolve()
            if rp_file in seen_files:
                continue
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            updated = float(data.get("updated_at") or 0.0)
            if updated and (now - updated) > LEDGER_TTL_S:
                continue
            if sid != "default" and str(data.get("session_id") or "") != sid:
                continue
            raw_lcwd = str(data.get("cwd") or "").strip()
            if not raw_lcwd:
                continue
            try:
                lcwd = Path(raw_lcwd).resolve()
            except Exception:
                continue
            if any(lcwd == r or r.is_relative_to(lcwd) or lcwd.is_relative_to(r) for r in roots):
                seen_files.add(rp_file)
                out.append((rp_file, data))
    return out
