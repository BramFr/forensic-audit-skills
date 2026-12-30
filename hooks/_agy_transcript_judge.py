#!/usr/bin/env python3
"""Isolated pure-stdlib Antigravity transcript & SHA-256 verifier for blind-mcp-judge."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from typing import Callable, Sequence

_HOOKS_DIR = str(Path(__file__).resolve().parent)
if _HOOKS_DIR not in sys.path:
    sys.path.insert(0, _HOOKS_DIR)
import _hook_shared as hs  # noqa: E402

_SUB_CONV_RE = re.compile(r'"conversationId"\s*:\s*"([^"]+)"')
_SENDER_TOKEN_RE = re.compile(r"\bsender=([^\s]+)")
_TRAILING_TAG_RE = re.compile(r"\s*</SYSTEM_MESSAGE>\s*\Z")
_OPEN_SYSTEM_MSG_RE = re.compile(r"(?m)^<SYSTEM_MESSAGE>\r?$")
_AGY_SYSTEM_MSG_PREAMBLE = (
    "The following is a <SYSTEM_MESSAGE> not actually sent by the user. "
    "It is provided by the system as important information to pay attention to."
)
_MAX_SCAN_WINDOW = 32
_MAX_GIT_HASH_BYTES = 64 * 1024 * 1024
_HASH_CHUNK_BYTES = 64 * 1024
_GIT_SIG_ERROR = "ERROR"
_RESERVED_SIDS = frozenset({
    "default", "brain", "logs", ".gemini", "antigravity-cli", ".system_generated", "scratch",
})


def _unwrap_transcript_arg(val: object) -> object:
    """Unwrap Antigravity transcript.jsonl JSON-encoded tool_calls[].args values (up to 2 passes)."""
    cur = val
    for _ in range(2):
        if not isinstance(cur, str):
            return cur
        s = cur.strip()
        if not s:
            return s
        try:
            nxt = json.loads(s)
        except Exception:
            return s
        if nxt == cur:
            return cur
        cur = nxt
    return cur


def _arg_ci(args: dict, *names: str) -> object:
    low = {k.lower(): v for k, v in args.items()}
    for n in names:
        if n.lower() in low:
            return low[n.lower()]
    return None


def _strict_bool(val: object) -> bool | None:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        low = val.strip().lower()
        if low == "true":
            return True
        if low == "false":
            return False
    return None


def _validate_transcript_file(
    raw_path: object,
    cwd: Path,
    sid: str,
    allowed_roots: Sequence[Path] | None = None,
) -> Path | None:
    if not isinstance(raw_path, str):
        return None
    raw_s = raw_path.strip()
    if not raw_s or raw_s.startswith(("\\\\", "//")):
        return None
    if not sid or len(sid) < 6 or sid.lower() in _RESERVED_SIDS:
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
        if rp.name not in ("transcript.jsonl", "transcript_full.jsonl"):
            return None
        # Never include workspace-writable cwd in default allowed_roots.
        roots = list(allowed_roots) if allowed_roots is not None else [Path.home() / ".gemini"]
        resolved_roots: list[Path] = []
        for r in roots:
            try:
                resolved_roots.append(r.expanduser().resolve())
            except OSError:
                continue
        if not any(rp.is_relative_to(r) for r in resolved_roots):
            return None
        if allowed_roots is None:
            if len(rp.parts) < 4:
                return None
            if rp.parts[-3:] not in (
                (".system_generated", "logs", "transcript.jsonl"),
                (".system_generated", "logs", "transcript_full.jsonl"),
            ):
                return None
            if rp.parts[-4] != sid:
                return None
        elif sid not in rp.parts:
            return None
        return rp
    except (OSError, RuntimeError, ValueError):
        return None


def _sha256_file_bounded(path: Path, max_bytes: int = _MAX_GIT_HASH_BYTES) -> str:
    try:
        if hs.is_symlink_or_reparse(path):
            target = os.readlink(path)
            return hashlib.sha256(f"SYMLINK:{target}".encode("utf-8", errors="surrogateescape")).hexdigest()
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode):
            return "ERROR"
        if st.st_size > max_bytes:
            return "ERROR"
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(_HASH_CHUNK_BYTES)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return "ERROR"


def git_status_signature(cwd: Path) -> str | None:
    """Return SHA-256 of porcelain status + dirty/untracked file contents, None if non-git, or 'ERROR' on failure."""
    try:
        top = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=1.5,
        )
        if top.returncode != 0:
            err_txt = (top.stderr or "").lower()
            if "not a git repository" in err_txt:
                return None
            return _GIT_SIG_ERROR
        root = Path(top.stdout.strip()).resolve()
        st = subprocess.run(
            ["git", "-C", str(root), "-c", "core.quotePath=false", "status", "--porcelain", "-z", "-uall"],
            capture_output=True, timeout=2.0,
        )
        if st.returncode != 0:
            return _GIT_SIG_ERROR
        kept: list[bytes] = []
        tokens = st.stdout.split(b"\0")
        idx = 0
        while idx < len(tokens):
            raw = tokens[idx]
            idx += 1
            if len(raw) < 4:
                continue
            xy = raw[:2]
            rel_bytes = raw[3:]
            orig_bytes = b""
            if (b"R" in xy or b"C" in xy) and idx < len(tokens):
                orig_bytes = tokens[idx]
                idx += 1
            rel_str = os.fsdecode(rel_bytes)
            if hs.is_harness_path(Path(rel_str)):
                continue
            fp = root / rel_str
            if b"D" in xy and not fp.exists() and not hs.is_symlink_or_reparse(fp):
                content_sig = b"DEL"
            else:
                cs = _sha256_file_bounded(fp)
                if cs == "ERROR":
                    return _GIT_SIG_ERROR
                content_sig = cs.encode("ascii")
            kept.append(raw + (b"\0" + orig_bytes if orig_bytes else b"") + b"\0" + content_sig)
        kept.sort()
        return hashlib.sha256(b"\0".join(kept)).hexdigest()
    except Exception:
        return _GIT_SIG_ERROR


def _sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _read_full_step_content(transcript_path: Path, step_index: int) -> str | None:
    """Stream sibling transcript_full.jsonl for exact step_index; fail closed if missing/symlink/non-regular."""
    full_path = transcript_path.parent / "transcript_full.jsonl"
    try:
        if hs.is_symlink_or_reparse(full_path) or hs.is_symlink_or_reparse(full_path.parent):
            return None
        if not full_path.exists():
            return None
        st = os.lstat(full_path)
        if not stat.S_ISREG(st.st_mode):
            return None
        with open(full_path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                ln = line.strip()
                if not ln:
                    continue
                try:
                    entry = json.loads(ln)
                except Exception:
                    continue
                if isinstance(entry, dict):
                    es = entry.get("step_index")
                    if isinstance(es, int) and not isinstance(es, bool) and es == step_index:
                        c = entry.get("content")
                        return c if isinstance(c, str) else None
    except (OSError, RuntimeError, ValueError):
        return None
    return None


def _parse_system_message_envelope(content: str) -> tuple[str, str] | None:
    """Parse strictly the first [Message] header line after a standalone <SYSTEM_MESSAGE> line."""
    if not isinstance(content, str):
        return None
    m_open = _OPEN_SYSTEM_MSG_RE.search(content)
    if not m_open:
        return None
    preamble = content[:m_open.start()].strip()
    if preamble and preamble != _AGY_SYSTEM_MSG_PREAMBLE:
        return None
    after = content[m_open.end():]
    if not after.startswith("\n"):
        return None
    after = after[1:]  # _OPEN_SYSTEM_MSG_RE already consumed any \r before \n
    header_line, sep, rest = after.partition("\n")
    header_line = header_line.rstrip("\r")
    if not header_line.startswith("[Message] ") or "content=" not in header_line:
        return None
    meta_part, _, first_body = header_line.partition("content=")
    m_sender = _SENDER_TOKEN_RE.search(meta_part)
    if not m_sender:
        return None
    body = first_body + (sep + rest if sep else "")
    body = _TRAILING_TAG_RE.sub("", body)
    return m_sender.group(1), body.strip()


def _canonical_body() -> str | None:
    repo_root = Path(__file__).resolve().parent.parent
    cands = (
        repo_root / ".agents" / "agents" / "blind-mcp-judge" / "agent.md",
        repo_root / "agents" / "blind-mcp-judge" / "agent.md",
        Path.home() / ".gemini" / "config" / "plugins" / "forensic-audit-skills" / "agents" / "blind-mcp-judge" / "agent.md",
    )
    for cand in cands:
        try:
            if hs.is_symlink_or_reparse(cand) or not cand.is_file():
                continue
            norm = cand.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
            if norm.startswith("---\n"):
                if m := re.search(r"(?m)^---\s*$", norm[4:]):
                    norm = norm[4 + m.end():]
            return norm.strip()
        except OSError:
            continue
    return None


def _define_call_is_valid(args: dict, canonical: str | None) -> bool:
    if canonical is None:
        return False
    ew = _strict_bool(_unwrap_transcript_arg(_arg_ci(args, "EnableWriteTools", "enable_write_tools")))
    es = _strict_bool(_unwrap_transcript_arg(_arg_ci(args, "EnableSubagentTools", "enable_subagent_tools")))
    em = _strict_bool(_unwrap_transcript_arg(_arg_ci(args, "EnableMCPTools", "enable_mcp_tools")))
    if ew is not False or es is not False or em is not True:
        return False
    sp_raw = _arg_ci(args, "SystemPrompt", "system_prompt")
    if sp_raw is None:
        return False
    sp = _unwrap_transcript_arg(sp_raw)
    return isinstance(sp, str) and sp.replace("\r\n", "\n").strip() == canonical


def _is_matching_judge_invoke(planner_entry: dict | None, generic_offset: int) -> bool:
    if not isinstance(planner_entry, dict):
        return False
    tcs = planner_entry.get("tool_calls")
    if not isinstance(tcs, list) or generic_offset < 0 or generic_offset >= len(tcs):
        return False
    tc = tcs[generic_offset]
    if not isinstance(tc, dict):
        return False
    if str(tc.get("name") or "").strip().lower() != "invoke_subagent":
        return False
    args = tc.get("args")
    if not isinstance(args, dict):
        return False
    tname = _unwrap_transcript_arg(_arg_ci(args, "TypeName", "type_name"))
    return hs.is_exact_judge_name(tname)


def _toctou_matches(ledger: dict, pj: dict, cwd: Path) -> bool:
    target_hashes = pj.get("target_hashes")
    if not isinstance(target_hashes, dict):
        return False
    unjudged = ledger.get("unjudged_edits") or {}
    if set(unjudged.keys()) != set(target_hashes.keys()):
        return False
    for k, expected_sha in target_hashes.items():
        rp = Path(k)
        if not rp.is_file():
            return False
        if _sha256_file(rp) != str(expected_sha):
            return False
    expected_git = pj.get("git_status_sig")
    if expected_git is None:
        return True
    if expected_git == "" or expected_git == _GIT_SIG_ERROR:
        return False
    cur_git = git_status_signature(cwd)
    if cur_git == _GIT_SIG_ERROR or cur_git != expected_git:
        return False
    return True


def evaluate_pending_judge(
    payload: dict,
    ledger: dict,
    cwd: Path,
    sid: str,
    verdict_fn: Callable[[dict, bool], bool],
    allowed_roots: Sequence[Path] | None = None,
) -> tuple[str, str]:
    """Verify pending Antigravity blind-mcp-judge run from transcript.jsonl with fail-closed checks."""
    pj = ledger.get("pending_judge")
    if not isinstance(pj, dict) or not pj:
        return "NONE", ""

    raw_inv = pj.get("step_idx")
    if isinstance(raw_inv, bool) or not isinstance(raw_inv, int) or raw_inv < 0:
        return "FAIL", "missing non-null step_idx for pending_judge"

    if not _toctou_matches(ledger, pj, cwd):
        return "STALE", "workspace modified after blind-mcp-judge invocation"

    raw_tp = payload.get("transcriptPath") or payload.get("transcript_path") or pj.get("transcript_path")
    if (
        (not isinstance(raw_tp, str) or not raw_tp.strip())
        and isinstance(sid, str)
        and len(sid) >= 6
        and sid.lower() not in _RESERVED_SIDS
        and "/" not in sid
        and "\\" not in sid
        and ".." not in sid
    ):
        raw_tp = str(
            Path.home() / ".gemini" / "antigravity-cli" / "brain" / sid / ".system_generated" / "logs" / "transcript.jsonl"
        )
    tp = _validate_transcript_file(raw_tp, cwd, sid, allowed_roots=allowed_roots)
    if tp is None:
        return "PENDING", "transcript unavailable"

    win_lo = raw_inv
    win_hi = raw_inv + _MAX_SCAN_WINDOW
    canonical = _canonical_body()

    current_planner: dict | None = None
    generic_idx = 0
    pending_defines: dict[int, dict] = {}
    last_define_ok = True
    matched_sub_conv_id = ""
    matched_generic_step = -1
    latest_reply: dict | None = None
    latest_body = ""

    try:
        with open(tp, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                ln = line.strip()
                if not ln:
                    continue
                try:
                    entry = json.loads(ln)
                except Exception:
                    continue
                if not isinstance(entry, dict):
                    continue
                sidx = entry.get("step_index")
                if isinstance(sidx, bool) or not isinstance(sidx, int):
                    sidx = -1
                etype = str(entry.get("type") or "")
                esrc = str(entry.get("source") or "")

                if etype == "PLANNER_RESPONSE":
                    # Any unresolved define_subagent from the prior turn is evaluated conservatively.
                    if not matched_sub_conv_id and pending_defines:
                        for d_args in pending_defines.values():
                            last_define_ok = _define_call_is_valid(d_args, canonical)
                    pending_defines = {}
                    current_planner = entry
                    generic_idx = 0
                    if not matched_sub_conv_id:
                        tcs = entry.get("tool_calls")
                        if isinstance(tcs, list):
                            for tc_idx, tc in enumerate(tcs):
                                if not isinstance(tc, dict):
                                    continue
                                if str(tc.get("name") or "").strip().lower() == "define_subagent":
                                    args = tc.get("args")
                                    if isinstance(args, dict):
                                        dname = _unwrap_transcript_arg(_arg_ci(args, "Name", "name"))
                                        if hs.is_exact_judge_name(dname):
                                            pending_defines[tc_idx] = args
                    continue

                if etype == "GENERIC":
                    k = generic_idx
                    generic_idx += 1
                    if not matched_sub_conv_id and k in pending_defines:
                        d_args = pending_defines.pop(k)
                        if str(entry.get("status") or "") == "DONE":
                            last_define_ok = _define_call_is_valid(d_args, canonical)
                        continue
                    if matched_sub_conv_id:
                        continue
                    if not (win_lo <= sidx <= win_hi):
                        continue
                    if str(entry.get("status") or "") != "DONE":
                        continue
                    content = entry.get("content")
                    if not isinstance(content, str) or "Created the following subagent:" not in content:
                        continue
                    if not _is_matching_judge_invoke(current_planner, k):
                        continue
                    m_id = _SUB_CONV_RE.search(content)
                    if not m_id:
                        continue
                    matched_sub_conv_id = m_id.group(1)
                    matched_generic_step = sidx
                    continue

                if matched_sub_conv_id and sidx > matched_generic_step:
                    if esrc == "SYSTEM" and etype == "SYSTEM_MESSAGE":
                        content = entry.get("content")
                        if isinstance(content, str):
                            env = _parse_system_message_envelope(content)
                            if env is not None and env[0] == matched_sub_conv_id:
                                latest_reply = entry
                                latest_body = env[1]
    except (OSError, RuntimeError, ValueError):
        return "PENDING", "transcript unavailable"

    if not matched_sub_conv_id:
        return "PENDING", "blind-mcp-judge spawn entry not yet visible in transcript"

    if not last_define_ok:
        return "FAIL", "define_subagent(blind-mcp-judge) lacked read-only/MCP/canonical prompt posture"

    if latest_reply is None:
        return "PENDING", f"blind-mcp-judge ({matched_sub_conv_id[:8]}) still running"

    truncated = latest_reply.get("truncated_fields")
    if isinstance(truncated, list) and "content" in truncated:
        full_content = _read_full_step_content(tp, int(latest_reply.get("step_index", -1)))
        if full_content is None:
            return "FAIL", "truncated judge reply without readable transcript_full.jsonl"
        env_full = _parse_system_message_envelope(full_content)
        if env_full is None or env_full[0] != matched_sub_conv_id:
            return "FAIL", "truncated judge reply envelope sender mismatch"
        judge_body = env_full[1]
    else:
        judge_body = latest_body

    synth_payload = {
        "agentName": "blind-mcp-judge",
        "conversationId": sid,
        "response": judge_body,
    }
    if verdict_fn(synth_payload, False):
        return "PASS", f"verified blind-mcp-judge PASS ({matched_sub_conv_id[:8]})"
    return "FAIL", f"blind-mcp-judge ({matched_sub_conv_id[:8]}) returned FAIL/CONDITIONAL PASS (step {latest_reply.get('step_index')})"
