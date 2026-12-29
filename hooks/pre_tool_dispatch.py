#!/usr/bin/env python3
"""3-harness single PreToolUse dispatcher combining archive, guard, verification gate, and one-time hints."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import stat
import sys
import time
from typing import Sequence

_HOOKS_DIR = str(Path(__file__).resolve().parent)
if _HOOKS_DIR not in sys.path:
    sys.path.insert(0, _HOOKS_DIR)

import _hook_shared as hs  # noqa: E402
import archive_block_hook as abh  # noqa: E402
import pre_tool_guard_hook as ptg  # noqa: E402
import verification_gate_hook as vgh  # noqa: E402

_HINT_EDIT_TOOLS = frozenset({"edit_file", "edit", "str_replace_editor"})
_CONTEXT_TOKEN_THRESHOLD = 200_000
_TAIL_CHUNK_BYTES = 128 * 1024
_MAX_TAIL_BYTES = 256 * 1024
_ARG_CONTAINER_KEYS = frozenset({
    "toolcall", "tool_input", "toolinput", "toolargs", "arguments", "args", "input", "parameters",
})


def _extract_action(payload: dict) -> str:
    # Prefer explicit tool arg containers over root keys; never descend into unrelated metadata.
    containers: list[dict] = []
    for k, v in payload.items():
        if k.lower() in _ARG_CONTAINER_KEYS and isinstance(v, dict):
            containers.append(v)
    stack = list(containers)
    while stack:
        cur = stack.pop()
        for k, v in cur.items():
            kl = k.lower()
            if kl == "action" and isinstance(v, str) and v.strip():
                return v.strip()
            if kl in _ARG_CONTAINER_KEYS and isinstance(v, dict):
                stack.append(v)
    if not containers:
        for k, v in payload.items():
            if k.lower() == "action" and isinstance(v, str) and v.strip():
                return v.strip()
    return ""


def _parse_int(val: object) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val) if math.isfinite(val) else None
    if isinstance(val, str) and val.strip().isdigit():
        return int(val.strip())
    return None


def _tokens_from_dict(obj: dict) -> int | None:
    in_tok = _parse_int(obj.get("input_tokens"))
    cr_tok = _parse_int(obj.get("cache_read_tokens"))
    if in_tok is None and cr_tok is None:
        return None
    return max(0, in_tok or 0) + max(0, cr_tok or 0)


def _validate_transcript_path(raw: object, cwd: Path, allowed_roots: Sequence[Path] | None = None) -> Path | None:
    if not isinstance(raw, str):
        return None
    raw_s = raw.strip()
    if not raw_s or raw_s.startswith(("\\\\", "//")):
        return None
    if ptg._is_secret_path(raw_s):
        return None
    try:
        p = Path(raw_s).expanduser()
        if not p.is_absolute():
            p = cwd / p
        if hs.is_symlink_or_reparse(p) or hs.is_symlink_or_reparse(p.parent):
            return None
        st = os.lstat(p)
        if not stat.S_ISREG(st.st_mode):
            return None
        rp = p.resolve()
        if ptg._is_secret_path(str(rp)):
            return None
        roots = list(allowed_roots) if allowed_roots is not None else [Path.home() / ".gemini", cwd]
        resolved_roots: list[Path] = []
        for r in roots:
            try:
                resolved_roots.append(r.expanduser().resolve())
            except OSError:
                continue
        if not any(rp.is_relative_to(r) for r in resolved_roots):
            return None
        return p
    except (OSError, RuntimeError, ValueError):
        return None


def _read_tail_chunk(path: Path, start: int, length: int) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(path), flags)
    try:
        os.lseek(fd, start, os.SEEK_SET)
        chunks: list[bytes] = []
        remaining = length
        while remaining > 0:
            buf = os.read(fd, remaining)
            if not buf:
                break
            chunks.append(buf)
            remaining -= len(buf)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _extract_context_tokens(
    payload: dict,
    cwd: Path | None = None,
    allowed_roots: Sequence[Path] | None = None,
) -> int:
    direct = _tokens_from_dict(payload)
    if direct is not None:
        return direct
    tp_raw = payload.get("transcriptPath") or payload.get("transcript_path")
    if not tp_raw:
        return 0
    base_cwd = cwd if cwd is not None else hs.resolve_cwd(payload)
    tp = _validate_transcript_path(tp_raw, base_cwd, allowed_roots=allowed_roots)
    if tp is None:
        return 0
    try:
        size = os.lstat(tp).st_size
        if size <= 0:
            return 0
        for window in (_TAIL_CHUNK_BYTES, _MAX_TAIL_BYTES):
            read_len = min(size, window)
            start = size - read_len
            raw = _read_tail_chunk(tp, start, read_len)
            lines = raw.decode("utf-8", errors="replace").splitlines()
            if start > 0 and lines:
                lines = lines[1:]
            for ln in reversed(lines):
                ln_s = ln.strip()
                if not ln_s or "PLANNER_RESPONSE" not in ln_s:
                    continue
                try:
                    entry = json.loads(ln_s)
                except Exception:
                    continue
                if isinstance(entry, dict) and entry.get("type") == "PLANNER_RESPONSE":
                    tok = _tokens_from_dict(entry)
                    if tok is not None:
                        return tok
            if size <= window:
                break
    except Exception:
        return 0
    return 0


def _empty_hint_state(cwd: Path, sid: str) -> dict:
    return {
        "cwd": str(cwd),
        "session_id": sid,
        "updated_at": 0.0,
        "last_edit_path": "",
        "consecutive_edits": 0,
        "edit_hinted_paths": [],
        "manage_task_status_count": 0,
        "manage_task_hinted": False,
        "context_hinted": False,
        "pending_hints": [],
    }


def _load_hint_state(hfp: Path, cwd: Path, sid: str) -> tuple[dict, bool]:
    empty = _empty_hint_state(cwd, sid)
    if not hfp.is_file() or hs.is_symlink_or_reparse(hfp):
        return empty, False
    try:
        data = json.loads(hfp.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return empty, False
        updated = data.get("updated_at")
        if isinstance(updated, bool) or not isinstance(updated, (int, float)) or not math.isfinite(updated):
            return empty, False
        if updated > 0 and (time.time() - float(updated)) > hs.LEDGER_TTL_S:
            return empty, False
        for k, default_v in empty.items():
            if k not in data or not isinstance(data[k], type(default_v)):
                data[k] = list(default_v) if isinstance(default_v, list) else default_v
        return data, True
    except Exception:
        return empty, False


def _track_hints(payload: dict) -> None:
    cwd = hs.resolve_cwd(payload)
    sid = hs.session_id(payload)
    hfp = hs.hints_state_file(cwd, sid, create_dir=False)
    if hs.is_symlink_or_reparse(hfp) or hs.is_symlink_or_reparse(hfp.parent):
        return

    tool_low = hs.extract_tool_name(payload).lower()
    cmds = hs.extract_shell_commands(payload)
    is_view_editor = tool_low == "str_replace_editor" and any(c.strip().lower() in ("view", "view_range") for c in cmds)
    edit_paths = (
        [rp for rp in hs.resolve_target_paths(payload, cwd) if not hs.is_harness_path(rp)]
        if (tool_low in _HINT_EDIT_TOOLS and not is_view_editor)
        else []
    )
    is_status_call = tool_low == "manage_task" and _extract_action(payload).lower() == "status"
    ctx_tokens = _extract_context_tokens(payload, cwd=cwd)
    existed = hfp.is_file()

    # Lazy .harness/ creation: skip disk I/O completely on benign read-only calls with no existing state.
    if not existed and not edit_paths and not is_status_call and ctx_tokens <= _CONTEXT_TOKEN_THRESHOLD:
        return

    hs.ledger_dir(cwd)
    with hs.file_lock(hfp.with_suffix(".lock")):
        if hs.is_symlink_or_reparse(hfp) or hs.is_symlink_or_reparse(hfp.parent):
            return
        state, existed_locked = _load_hint_state(hfp, cwd, sid)
        dirty = False

        if edit_paths:
            rp = edit_paths[0]
            norm_p = os.path.normcase(str(rp))
            if norm_p == state["last_edit_path"]:
                state["consecutive_edits"] += 1
            else:
                state["last_edit_path"] = norm_p
                state["consecutive_edits"] = 1
            dirty = True
            if state["consecutive_edits"] >= 3 and norm_p not in state["edit_hinted_paths"]:
                state["edit_hinted_paths"].append(norm_p)
                safe_name = hs.sanitize_basename(rp.name)
                state["pending_hints"].append(
                    f"Tip: >=3 sequential edit_file calls on {safe_name}; prefer 1 atomic 'python -B -' batch script."
                )
        elif existed_locked and (state["consecutive_edits"] or state["last_edit_path"]):
            state["last_edit_path"] = ""
            state["consecutive_edits"] = 0
            dirty = True

        if is_status_call:
            state["manage_task_status_count"] += 1
            dirty = True
            if state["manage_task_status_count"] >= 3 and not state["manage_task_hinted"]:
                state["manage_task_hinted"] = True
                state["pending_hints"].append(
                    "Tip: avoid manage_task(status) polling; end turn and wait for reactive wakeup."
                )

        if not state["context_hinted"] and ctx_tokens > _CONTEXT_TOKEN_THRESHOLD:
            state["context_hinted"] = True
            state["pending_hints"].append(
                "Tip: context >200k tokens (rot/cache-miss zone); finish current batch and continue in a fresh session via handoff doc."
            )
            dirty = True

        if dirty:
            state["cwd"] = str(cwd)
            state["session_id"] = sid
            state["updated_at"] = time.time()
            hs.atomic_write_json(hfp, state)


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
    agy_runtime = hs.is_agy_runtime(pl_dict, argv)
    try:
        norm_payload = hs.parse_json_strings(payload) if isinstance(payload, (dict, list)) else payload
        if abh._targets_archive(norm_payload):
            hs.emit_pre_deny(harness, abh._REASON)
        if isinstance(norm_payload, dict):
            if guard_err := ptg._check_payload(norm_payload, harness=harness):
                hs.emit_pre_deny(harness, guard_err)
            if gate_err := vgh.check_pre_tool_use(norm_payload, harness, agy_runtime):
                hs.emit_pre_deny(harness, gate_err)
    except SystemExit:
        raise
    except Exception as exc:
        print(f"[ERROR] pre_tool_dispatch security gate failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        hs.emit_pre_deny(harness, f"Blocked by pre_tool_dispatch: security gate error ({type(exc).__name__}).")

    if isinstance(norm_payload, dict):
        try:
            _track_hints(norm_payload)
        except Exception as exc:
            print(f"[WARN] pre_tool_dispatch hint tracking failed: {type(exc).__name__}: {exc}", file=sys.stderr)

    hs.emit_pre_allow(harness, agy_runtime)


if __name__ == "__main__":
    main()
