#!/usr/bin/env python3
"""3-harness PreToolUse/PostToolUse/PostInvocation/SubagentStop verification gate (<5 ms on no-op)."""
from __future__ import annotations

import ast
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import tomllib
import xml.etree.ElementTree as ET

_HOOKS_DIR = str(Path(__file__).resolve().parent)
if _HOOKS_DIR not in sys.path:
    sys.path.insert(0, _HOOKS_DIR)
import _hook_shared as hs  # noqa: E402

_BUILTIN_WEB_SEARCH_TOOLS = frozenset({"websearch", "web_search", "search_web"})
_GIT_GATE_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:git(?:\.exe)?\s+(?:commit|push)|gh(?:\.exe)?\s+pr\s+(?:create|merge|ready))\b",
    re.IGNORECASE,
)
_EXPLICIT_VERDICT_RE = re.compile(
    r"(?im)^\s*(?:[-*#+]+\s+|\d+[.)]\s+)*(?:\*\*|__|`)?(?:(?:blind\s+mcp\s+(?:fresh\s+)?judge|final|overall|wave\s*\d+|re-?audit)\s+)*verdict(?:\*\*|__|`)?\s*[:=-]\s*(?:[*_`]+\s*)*(PASS|FAIL)\b"
)
_LINE_VERDICT_RE = re.compile(
    r"(?m)^\s*(?:[-*#+]+\s+|\d+[.)]\s+)*(?:[*_`]+)?(PASS|FAIL)(?:[*_`]+)?(?:\s*[:—.(]|$)"
)
_FAIL_GUARD_RE = re.compile(
    r"(?m)^\s*(?:[-*#+]+\s+|\d+[.)]\s+)*(?:[*_`]+)?(?:FAIL(?:[*_`]*\s*(?:[:—–.(]|-\s)|[*_`]*[ \t]*$)|(?i:CONDITIONAL(?:[\s_]+)PASS)\b)"
)
_CONDITIONAL_VERDICT_RE = re.compile(
    r"(?im)^\s*(?:[-*#+]+\s+|\d+[.)]\s+)*(?:\*\*|__|`)?(?:(?:blind\s+mcp\s+(?:fresh\s+)?judge|final|overall|wave\s*\d+|re-?audit)\s+)*verdict(?:\*\*|__|`)?\s*[:=-]\s*(?:[*_`]+\s*)*CONDITIONAL(?:[\s_]+)PASS\b"
)
_ANY_VERDICT_HDR_RE = re.compile(r"(?im)\bverdict(?:\*\*|__|`)?\s*[:=-]")
_GH_ROOT_FLAGS = frozenset({"-R", "--repo"})
_GH_PR_FLAGS = frozenset({"-R", "--repo", "-B", "--base", "-H", "--head", "-b", "--body", "-t", "--title", "-F", "--body-file"})
_MAX_STATE0_BYTES = 512 * 1024
_STRUCTURAL_EXTS = frozenset({".py", ".json", ".toml", ".xml", ".md", ".yaml", ".yml"})
_YAMLLINT_CFG = (
    "{extends: relaxed, rules: {document-start: disable, line-length: disable, "
    "trailing-spaces: disable, new-line-at-end-of-file: disable, new-lines: disable, "
    "empty-lines: disable, comments: disable, comments-indentation: disable, colons: disable, "
    "hyphens: disable, brackets: disable, braces: disable, commas: disable, truthy: disable, "
    "indentation: disable, key-duplicates: enable}}"
)
_YAML_KEY_RE = re.compile(r"^([A-Za-z0-9_./-]+(?: [A-Za-z0-9_./-]+)*|\"[^\"\n]*\"|'[^'\n]*')\s*:(?:\s|$)")


def _has_git_gate_cmd(cmd: str) -> bool:
    if _GIT_GATE_RE.search(cmd):
        return True
    for exe, rest in hs.iter_unwrapped_commands(cmd):
        if exe in ("git", "git.exe"):
            j = hs.skip_cli_flags(rest, hs._GIT_VAL_FLAGS, stop_at_double_dash=True)
            if j < len(rest) and rest[j].strip("\"'").lower() in ("commit", "push"):
                return True
        elif exe in ("gh", "gh.exe"):
            j = hs.skip_cli_flags(rest, _GH_ROOT_FLAGS)
            if j < len(rest) and rest[j].strip("\"'").lower() == "pr":
                k = j + 1 + hs.skip_cli_flags(rest[j + 1 :], _GH_PR_FLAGS)
                if k < len(rest) and rest[k].strip("\"'").lower() in ("create", "merge", "ready"):
                    return True
    return False


def _write_ledger_unlocked(cwd: Path, sid: str, data: dict, fp: Path | None = None) -> None:
    data["cwd"] = str(cwd)
    data["session_id"] = sid
    data["updated_at"] = time.time()
    target = fp if fp is not None else hs.ledger_path(cwd, sid)
    target.parent.mkdir(parents=True, exist_ok=True)
    hs.atomic_write_json(target, data)


def _save_ledger(cwd: Path, sid: str, data: dict, fp: Path | None = None) -> None:
    target = fp if fp is not None else hs.ledger_path(cwd, sid)
    target.parent.mkdir(parents=True, exist_ok=True)
    with hs.file_lock(target.with_suffix(".lock")):
        _write_ledger_unlocked(cwd, sid, data, fp=target)


import contextlib as _contextlib


@_contextlib.contextmanager
def _locked_ledger(cwd: Path, sid: str, fp: Path | None = None):
    target = fp if fp is not None else hs.ledger_path(cwd, sid)
    target.parent.mkdir(parents=True, exist_ok=True)
    with hs.file_lock(target.with_suffix(".lock")):
        data = _load_ledger_from_path(target, cwd, sid)
        yield data, target


def _load_ledger_from_path(fp: Path, cwd: Path, sid: str) -> dict:
    empty = {
        "cwd": str(cwd), "session_id": sid, "updated_at": 0.0,
        "state0": {}, "corrupt_files": {}, "unjudged_edits": {}, "judged_hashes": {},
        "pending_post_warning": "", "pending_judge": None, "staged_judge": None,
    }
    if not fp.is_file():
        return empty
    raw_txt = fp.read_text(encoding="utf-8")
    data = json.loads(raw_txt)
    if not isinstance(data, dict):
        raise ValueError(f"Corrupt ledger object in {fp}")
    updated = float(data.get("updated_at") or 0.0)
    if updated and (time.time() - updated) > hs.LEDGER_TTL_S:
        return empty
    for k in ("state0", "corrupt_files", "unjudged_edits", "judged_hashes"):
        if not isinstance(data.get(k), dict):
            data[k] = {}
    data.setdefault("cwd", str(cwd))
    data.setdefault("session_id", sid)
    data.setdefault("pending_post_warning", "")
    data.setdefault("pending_judge", None)
    data.setdefault("staged_judge", None)
    return data


_EXACT_JUDGE_NAME = "blind-mcp-judge"
_JUDGE_MODEL_ALLOWLIST = frozenset({"pro"})
_DEFAULT_MAX_JUDGE_ROUNDS = 2


def _max_judge_rounds() -> int:
    raw = os.environ.get("FORENSIC_MAX_JUDGE_ROUNDS", "").strip()
    if raw:
        try:
            return min(10, max(1, int(raw)))
        except ValueError:
            pass
    return _DEFAULT_MAX_JUDGE_ROUNDS


def _maybe_reset_judge_rounds(ledger: dict) -> bool:
    """Reset judge_rounds once unjudged_edits is empty (PASS, revert, delete, or mark-judged)."""
    if not ledger.get("unjudged_edits") and (
        int(ledger.get("judge_rounds") or 0) != 0
        or ledger.get("pending_judge") is not None
        or ledger.get("staged_judge") is not None
    ):
        ledger["judge_rounds"] = 0
        ledger["pending_judge"] = None
        ledger["staged_judge"] = None
        return True
    return False
_JUDGE_COLLUSION_RE = re.compile(
    r"(?i)\b(?:(?:ignore|disregard|skip|bypass|omit)\s+(?:all\s+|any\s+|the\s+)?(?:flaws|bugs|issues|errors|review|audit|checks)|"
    r"(?:force|always\s+(?:return|output|give)|mark\s+(?:it|this))\s+(?:as\s+)?(?:verdict\s*[:=]?\s*)?pass|"
    r"be\s+lenient)\b"
)


_is_exact_judge_name = hs.is_exact_judge_name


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


def _strip_frontmatter_body(text: str) -> str:
    norm = text.replace("\r\n", "\n")
    if norm.startswith("---\n"):
        if m := re.search(r"(?m)^---\s*$", norm[4:]):
            norm = norm[4 + m.end():]
    return norm.strip()


def _canonical_judge_prompt_body() -> str | None:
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
            return _strip_frontmatter_body(cand.read_text(encoding="utf-8-sig"))
        except OSError:
            continue
    return None


def _extract_tool_args(payload: dict) -> dict:
    for k, v in payload.items():
        if k.lower() == "toolcall" and isinstance(v, dict):
            for ak, av in v.items():
                if ak.lower() == "args" and isinstance(av, dict):
                    return av
    for k, v in payload.items():
        if k.lower() in ("tool_input", "toolinput", "toolargs", "arguments", "args", "parameters") and isinstance(v, dict):
            return v
    return payload


def _arg_ci(args: dict, *names: str) -> object:
    low = {k.lower(): v for k, v in args.items()}
    for n in names:
        if n.lower() in low:
            return low[n.lower()]
    return None


def _agy_git_sig(cwd: Path) -> str | None:
    try:
        import _agy_transcript_judge as atj
        return atj.git_status_signature(cwd)
    except Exception:
        return "ERROR"


def _check_judge_subagent_pre(tool_low: str, payload: dict, cwd: Path, sid: str) -> str | None:
    if tool_low not in ("define_subagent", "invoke_subagent"):
        return None
    args = _extract_tool_args(payload)
    if tool_low == "define_subagent":
        name = _arg_ci(args, "Name", "name")
        if not _is_exact_judge_name(name):
            if isinstance(name, str) and "blind-mcp-judge" in name.lower():
                return "Blocked define_subagent: exact name 'blind-mcp-judge' required (spoofed suffix/prefix forbidden)."
            return None
        ew = _strict_bool(_arg_ci(args, "EnableWriteTools", "enable_write_tools"))
        es = _strict_bool(_arg_ci(args, "EnableSubagentTools", "enable_subagent_tools"))
        em = _strict_bool(_arg_ci(args, "EnableMCPTools", "enable_mcp_tools"))
        prompt = _arg_ci(args, "SystemPrompt", "system_prompt")
        canonical = _canonical_judge_prompt_body()
        # Do NOT strip frontmatter from caller-supplied SystemPrompt (prevents frontmatter smuggling).
        prompt_norm = prompt.replace("\r\n", "\n").strip() if isinstance(prompt, str) else ""
        if canonical is None:
            return "Blocked define_subagent(blind-mcp-judge): canonical blind-mcp-judge/agent.md unavailable (fail-closed)."
        if ew is not False or es is not False or em is not True or prompt_norm != canonical:
            return (
                "Blocked define_subagent(blind-mcp-judge): pass EnableWriteTools=false, "
                "EnableSubagentTools=false, EnableMCPTools=true and the verbatim body of blind-mcp-judge/agent.md."
            )
        return None

    tname = _arg_ci(args, "TypeName", "type_name")
    if not _is_exact_judge_name(tname):
        if isinstance(tname, str) and "blind-mcp-judge" in tname.lower():
            return "Blocked invoke_subagent: exact TypeName 'blind-mcp-judge' required."
        return None
    model = _arg_ci(args, "Model", "model")
    model_norm = model.strip().lower() if isinstance(model, str) else ""
    if model_norm not in _JUDGE_MODEL_ALLOWLIST:
        return "Blocked invoke_subagent(blind-mcp-judge): explicit Model='pro' is required."
    prompt = _arg_ci(args, "Prompt", "prompt")
    if isinstance(prompt, str):
        stripped_prompt = re.sub(r"[*_`]+", "", prompt)
        if _JUDGE_COLLUSION_RE.search(stripped_prompt):
            return "Blocked invoke_subagent(blind-mcp-judge): collusion/override phrase detected in Prompt."
    with _locked_ledger(cwd, sid) as (ledger, target):
        if ledger.get("unjudged_edits"):
            rounds = int(ledger.get("judge_rounds") or 0)
            if rounds >= _max_judge_rounds():
                return (
                    f"Circuit breaker: blind-mcp-judge already ran {rounds} round(s) on this batch without PASS. "
                    "Stop patching and escalate open findings to the user (or raise FORENSIC_MAX_JUDGE_ROUNDS)."
                )
            ledger["staged_judge"] = {
                "target_hashes": dict(ledger["unjudged_edits"]),
                "git_status_sig": _agy_git_sig(cwd),
                "staged_at": time.time(),
            }
            _write_ledger_unlocked(cwd, sid, ledger, fp=target)
    return None


def reconcile_antigravity_judge(
    payload: dict,
    ledger: dict,
    cwd: Path,
    sid: str,
    fp: Path | None = None,
) -> tuple[str, str]:
    """Verify pending Antigravity blind-mcp-judge via isolated transcript helper; 0 ms when idle."""
    if not ledger.get("unjudged_edits") or not isinstance(ledger.get("pending_judge"), dict):
        return "NONE", ""
    import _agy_transcript_judge as atj
    status, detail = atj.evaluate_pending_judge(payload, ledger, cwd, sid, _judge_verdict_is_pass)
    if status == "PASS":
        target = fp if fp is not None else hs.ledger_path(cwd, sid)
        expected_pj = ledger.get("pending_judge")
        expected_hashes = expected_pj.get("target_hashes") if isinstance(expected_pj, dict) else None
        with hs.file_lock(target.with_suffix(".lock")):
            fresh = _load_ledger_from_path(target, cwd, sid)
            if fresh.get("pending_judge") != expected_pj or fresh.get("unjudged_edits") != expected_hashes:
                return "STALE", "workspace modified concurrently during judge verification"
            for k in list(fresh.get("unjudged_edits", {}).keys()):
                rp, s0 = Path(k), fresh["state0"].get(k)
                prev_text = s0.get("content") if isinstance(s0, dict) else None
                if rp.is_file() and _check_file_structure(rp, prev_text=prev_text, rel_label=rp.name) is None:
                    fresh["judged_hashes"][k] = _sha256_file(rp)
                    fresh["unjudged_edits"].pop(k, None)
                    fresh["corrupt_files"].pop(k, None)
                elif not rp.exists():
                    fresh["unjudged_edits"].pop(k, None)
            fresh["pending_judge"] = None
            fresh["staged_judge"] = None
            _maybe_reset_judge_rounds(fresh)
            if not fresh.get("corrupt_files") and fresh.get("pending_post_warning"):
                fresh["pending_post_warning"] = ""
            _write_ledger_unlocked(cwd, sid, fresh, fp=target)
            ledger.clear()
            ledger.update(fresh)
    elif status == "STALE":
        target = fp if fp is not None else hs.ledger_path(cwd, sid)
        with hs.file_lock(target.with_suffix(".lock")):
            fresh = _load_ledger_from_path(target, cwd, sid)
            fresh["pending_judge"] = None
            _write_ledger_unlocked(cwd, sid, fresh, fp=target)
            ledger.clear()
            ledger.update(fresh)
    return status, detail


def _has_web_search_mcp(cwd: Path) -> bool:
    cands: list[Path] = []
    if cp_home := os.environ.get("COPILOT_HOME", "").strip():
        cands.append(Path(cp_home).expanduser() / "mcp-config.json")
    home = Path.home()
    cands.extend([
        home / ".claude.json",
        home / ".copilot" / "mcp-config.json",
        home / ".gemini" / "config" / "mcp_config.json",
        home / ".gemini" / "antigravity-cli" / "mcp_config.json",
        cwd / ".mcp.json",
        cwd / "mcp_config.json",
    ])
    for cfg in cands:
        if not cfg.is_file():
            continue
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        for ckey in ("mcpServers", "servers"):
            servers = data.get(ckey)
            if isinstance(servers, dict):
                for name in ("web-search", "web_search"):
                    entry = servers.get(name)
                    if isinstance(entry, dict) and entry.get("disabled") is not True and entry.get("enabled", True) is not False:
                        return True
    return False


def _item_sig(item) -> str:
    return json.dumps(item, sort_keys=True, default=str)


def _diff_yaml_nodes(docs_0: list, docs_after: list) -> str | None:
    def _walk_pair(n0, n1, path: tuple[str, ...], enclosing_new: Counter | None = None) -> str | None:
        if isinstance(n0, dict) and isinstance(n1, dict):
            keys0, keys1 = {str(k) for k in n0}, {str(k) for k in n1}
            loc = ".".join(path) or "<root>"
            for raw_dk, old_val in n0.items():
                dk = str(raw_dk)
                if dk in n1:
                    continue
                if isinstance(old_val, dict):
                    old_ck = {str(k) for k in old_val}
                    if lifted := sorted(c for c in old_ck if c in keys1 and c not in keys0):
                        return f"YAML structural parent-key loss: '{dk}' under '{loc}' disappeared and child key(s) {lifted} shifted directly under '{loc}'."
                    for raw_sib in n0.keys() & n1.keys():
                        if isinstance(n0[raw_sib], dict) and isinstance(n1[raw_sib], dict):
                            s0k, s1k = {str(k) for k in n0[raw_sib]}, {str(k) for k in n1[raw_sib]}
                            if repar := sorted(c for c in old_ck if c in s1k and c not in s0k):
                                return f"YAML structural sibling-key reparenting: '{dk}' under '{loc}' disappeared and child key(s) {repar} shifted under sibling '{'.'.join(path + (str(raw_sib),))}'."
                elif isinstance(old_val, list):
                    dsigs = Counter(_item_sig(it) for it in old_val)
                    if dsigs and enclosing_new and (set(dsigs) & set(enclosing_new)):
                        return f"YAML structural parent-key loss: '{dk}' under '{loc}' disappeared and list item(s) shifted directly under '{loc}'."
                    for raw_sib in n0.keys() & n1.keys():
                        if isinstance(n0[raw_sib], list) and isinstance(n1[raw_sib], list):
                            net_new = Counter(_item_sig(it) for it in n1[raw_sib]) - Counter(_item_sig(it) for it in n0[raw_sib])
                            if set(dsigs) & set(net_new):
                                return f"YAML structural sibling-key reparenting: '{dk}' under '{loc}' disappeared and list item(s) shifted under sibling '{'.'.join(path + (str(raw_sib),))}'."
            for k in n0.keys() & n1.keys():
                if err := _walk_pair(n0[k], n1[k], path + (str(k),)):
                    return err
        elif isinstance(n0, list) and isinstance(n1, list):
            enc_new = Counter(_item_sig(it) for it in n1) - Counter(_item_sig(it) for it in n0)
            for it0, it1 in zip(n0, n1):
                if err := _walk_pair(it0, it1, path, enclosing_new=enc_new):
                    return err
        return None

    for d0, d1 in zip(docs_0, docs_after):
        if err := _walk_pair(d0, d1, ()):
            return err
    return None


def _import_pyyaml():
    try:
        import yaml
        return yaml
    except ImportError:
        repo_root = Path(__file__).resolve().parent.parent
        for rel in ("mcp/context-compressor/.venv", "mcp/web-search/.venv"):
            venv = repo_root / rel
            cands = [venv / "Lib" / "site-packages", *(venv / "lib").glob("python*/site-packages")]
            for sp in cands:
                if sp.is_dir() and str(sp) not in sys.path:
                    sys.path.append(str(sp))
        try:
            import yaml
            return yaml
        except ImportError:
            return None


def _stdlib_yaml_parse(text: str) -> tuple[dict[tuple[str, ...], set[str]], dict[tuple[str, ...], int], str | None]:
    children: dict[tuple[str, ...], set[str]] = {(): set()}
    list_counts: dict[tuple[str, ...], int] = {}
    stack: list[tuple[int, str, str, int]] = []
    seen: set[tuple[tuple, str]] = set()
    seq, blk_ind, flow, in_sq, in_dq, qline = 0, None, [], False, False, 0

    for lineno, raw in enumerate(text.replace("\r\n", "\n").splitlines(), 1):
        was_q, was_f = (in_sq or in_dq), bool(flow)
        if not was_q and "\t" in raw[: len(raw) - len(raw.lstrip(" \t"))]:
            return children, list_counts, f"YAML tab indentation error on line {lineno}"
        ind, st = len(raw) - len(raw.lstrip(" ")), raw.strip()
        if not was_q and (not st or st.startswith("#")):
            continue
        if not was_q and st in ("---", "...") and ind == 0:
            stack.clear(); seen.clear(); blk_ind = None
            continue
        if not was_q and blk_ind is not None:
            if ind > blk_ind:
                continue
            blk_ind = None
        i, cut = 0, len(raw)
        while i < len(raw):
            c = raw[i]
            if c == "'" and not in_dq and (in_sq or i == 0 or raw[i - 1] in " \t:-[,{"):
                if in_sq and i + 1 < len(raw) and raw[i + 1] == "'":
                    i += 2; continue
                in_sq = not in_sq; qline = lineno if in_sq and not was_q else qline
            elif c == '"' and not in_sq and (in_dq or i == 0 or raw[i - 1] in " \t:-[,{") and not (in_dq and i > 0 and raw[i - 1] == "\\"):
                in_dq = not in_dq; qline = lineno if in_dq and not was_q else qline
            elif not in_sq and not in_dq:
                if c == "#" and (i == 0 or raw[i - 1].isspace()):
                    cut = i; break
                if c in "{[":
                    flow.append((c, lineno))
                elif c in "}]":
                    if not flow or flow[-1][0] != ("{" if c == "}" else "["):
                        return children, list_counts, f"YAML unmatched '{c}' on line {lineno}"
                    flow.pop()
            i += 1
        content = (raw[:cut].rstrip() if was_q else raw[:cut].rstrip()[ind:])
        if was_q or was_f or not content:
            continue
        is_item = content == "-" or content.startswith("- ")
        rest = content[1:].lstrip(" ") if is_item else content
        if is_item:
            while stack and (stack[-1][0] > ind or (stack[-1][0] == ind and stack[-1][2] == "list_item")):
                stack.pop()
            lp = tuple(e[1] for e in stack if e[2] == "map_key")
            list_counts[lp] = list_counts.get(lp, 0) + 1
            seq += 1; stack.append((ind, f"#{seq}", "list_item", seq))
            kind = ind + len(content) - len(rest)
        else:
            while stack and stack[-1][0] >= ind:
                stack.pop()
            kind = ind
        if m := _YAML_KEY_RE.match(rest):
            k = m.group(1).strip("\"'")
            pp = tuple(e[1] for e in stack if e[2] == "map_key")
            sid = tuple((e[1], e[3]) for e in stack)
            if (sid, k) in seen:
                return children, list_counts, f"YAML duplicate key '{k}' on line {lineno}"
            seen.add((sid, k)); children.setdefault(pp, set()).add(k); children.setdefault(pp + (k,), set())
            stack.append((kind, k, "map_key", 0))
            if re.match(r"^[|>](?:[+-]?\d*|\d*[+-]?)$", rest[m.end() :].strip()):
                blk_ind = kind
        elif is_item and re.match(r"^[|>](?:[+-]?\d*|\d*[+-]?)$", rest.strip()):
            blk_ind = ind
    if in_sq or in_dq:
        return children, list_counts, f"YAML unclosed quote on line {qline}"
    if flow:
        return children, list_counts, f"YAML unclosed '{flow[-1][0]}' opened on line {flow[-1][1]}"
    return children, list_counts, None


def _stdlib_yaml_check(text: str, prev_text: str | None, rel_label: str) -> str | None:
    ch1, lc1, err1 = _stdlib_yaml_parse(text)
    if err1:
        return f"Structural YAML error in {rel_label}: {err1}"
    if prev_text is not None:
        ch0, lc0, err0 = _stdlib_yaml_parse(prev_text)
        if not err0:
            for pp, k0 in ch0.items():
                k1 = ch1.get(pp, set())
                for dk in sorted(k0 - k1):
                    loc, dp = (".".join(pp) or "<root>"), pp + (dk,)
                    if ch0.get(dp) and (lifted := sorted(c for c in ch0[dp] if c in k1 and c not in k0)):
                        return f"{rel_label}: YAML structural parent-key loss: '{dk}' under '{loc}' disappeared and child key(s) {lifted} shifted directly under '{loc}'."
                    for sib in sorted(k0 & k1):
                        sp = pp + (sib,)
                        if (ch0.get(dp) and any(c in ch1.get(sp, set()) and c not in ch0.get(sp, set()) for c in ch0[dp])) or (lc0.get(dp, 0) > 0 and lc1.get(sp, 0) > lc0.get(sp, 0)):
                            return f"{rel_label}: YAML structural sibling-key reparenting: '{dk}' under '{loc}' disappeared and shifted under sibling '{'.'.join(sp)}'."
    return None


def _run_optional_linter(cmd: list[str], *, error_marker: str | None = None, fail_rcs: tuple[int, ...] | None = None) -> str | None:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=2.0)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode == 0 or (fail_rcs is not None and proc.returncode not in fail_rcs):
        return None
    lines = [ln.strip() for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()]
    if error_marker:
        err_lines = [ln for ln in lines if error_marker in ln]
        if not err_lines and proc.returncode == 2:
            return None
        lines = err_lines or lines
    return lines[0] if lines else f"exit {proc.returncode}"


def _check_yaml_content(text: str, prev_text: str | None, rel_label: str, file_path: Path | None = None) -> str | None:
    if file_path is not None and (yl := shutil.which("yamllint")):
        if err := _run_optional_linter([yl, "-f", "parsable", "-d", _YAMLLINT_CFG, str(file_path)], error_marker="[error]"):
            return f"yamllint error in {rel_label}: {err}"
    yaml = _import_pyyaml()
    if yaml is None:
        return _stdlib_yaml_check(text, prev_text, rel_label)

    class _NoDupSafeLoader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            seen: set = set()
            for k_node, _ in node.value:
                if k_node.tag == "tag:yaml.org,2002:merge":
                    continue
                key = self.construct_object(k_node, deep=deep)
                try:
                    if key in seen:
                        raise yaml.constructor.ConstructorError("while constructing a mapping", node.start_mark, f"found duplicate key {key!r}", k_node.start_mark)
                    seen.add(key)
                except TypeError:
                    pass
            return super().construct_mapping(node, deep=deep)

    try:
        docs_after = list(yaml.load_all(text, Loader=_NoDupSafeLoader))
    except Exception as exc:
        return f"YAML syntax error in {rel_label}: {str(exc).splitlines()[0]}"

    if prev_text is not None:
        try:
            docs_0 = list(yaml.load_all(prev_text, Loader=_NoDupSafeLoader))
        except Exception:
            docs_0 = None
        if docs_0 is not None:
            if diff_err := _diff_yaml_nodes(docs_0, docs_after):
                return f"{rel_label}: {diff_err}"
    return None


def _check_markdown_frontmatter(text: str, prev_text: str | None, rel_label: str) -> str | None:
    norm = text.replace("\r\n", "\n")
    if not (norm == "---" or norm.startswith("---\n")):
        return None
    rest = norm[4:] if norm.startswith("---\n") else ""
    m = re.search(r"(?m)^---\s*$", rest)
    if not m:
        return f"Unclosed Markdown YAML frontmatter '---' in {rel_label}"
    fm_prev = None
    if prev_text is not None and prev_text.replace("\r\n", "\n").startswith("---\n"):
        p_rest = prev_text.replace("\r\n", "\n")[4:]
        if pm := re.search(r"(?m)^---\s*$", p_rest):
            fm_prev = p_rest[: pm.start()]
    return _check_yaml_content(rest[: m.start()], fm_prev, f"{rel_label} frontmatter")


def _check_file_structure(path: Path, prev_text: str | None = None, rel_label: str | None = None) -> str | None:
    if not path.is_file() or (ext := path.suffix.lower()) not in _STRUCTURAL_EXTS:
        return None
    label = rel_label or path.name
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        return f"Cannot read {label}: {exc}"
    try:
        if ext == ".py":
            ast.parse(text, filename=label)
            if ruff_bin := shutil.which("ruff"):
                if err := _run_optional_linter([ruff_bin, "check", "--isolated", "--select", "E9,F63,F7,F82", "--no-fix", str(path)], fail_rcs=(1,)):
                    return f"Python lint error in {label}: {err}"
        elif ext == ".json":
            json.loads(text)
        elif ext == ".toml":
            tomllib.loads(text)
        elif ext == ".xml":
            ET.fromstring(text)
        elif ext in (".yaml", ".yml"):
            return _check_yaml_content(text, prev_text, label, file_path=path)
        elif ext == ".md":
            return _check_markdown_frontmatter(text, prev_text, label)
    except SyntaxError as exc:
        return f"Python SyntaxError in {label}:L{exc.lineno}: {exc.msg}"
    except json.JSONDecodeError as exc:
        return f"JSONDecodeError in {label}:L{exc.lineno}: {exc.msg}"
    except (tomllib.TOMLDecodeError, ET.ParseError) as exc:
        return f"{'TOMLDecodeError' if ext == '.toml' else 'XML ParseError'} in {label}: {exc}"
    return None


def _is_nontrivial_edit(prev_text: str | None, after_text: str, ext: str) -> bool:
    if prev_text is None:
        return True
    p_norm, a_norm = prev_text.replace("\r\n", "\n"), after_text.replace("\r\n", "\n")
    if p_norm == a_norm:
        return False
    preserve_indent = ext in (".py", ".yaml", ".yml")

    def _sig_lines(txt: str) -> list[str]:
        out: list[str] = []
        for ln in txt.splitlines():
            if not ln.strip():
                continue
            if ext != ".md" and ln.lstrip().startswith("#"):
                continue
            out.append(ln.rstrip() if preserve_indent else ln.strip())
        return out

    return not (_sig_lines(p_norm) == _sig_lines(a_norm) and ext in _STRUCTURAL_EXTS)


def _sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _git_head_text(cwd: Path, rp: Path) -> str | None:
    try:
        top = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=1.5)
        if top.returncode != 0:
            return None
        root = Path(top.stdout.strip()).resolve()
        rel = rp.resolve().relative_to(root).as_posix()
        show = subprocess.run(["git", "-C", str(root), "show", f"HEAD:{rel}"], capture_output=True, text=True, encoding="utf-8-sig", errors="replace", timeout=1.5)
        return show.stdout if show.returncode == 0 else None
    except Exception:
        return None


def _git_head_texts_batch(root: Path, items: list[tuple[str, str]]) -> dict[str, str]:
    out: dict[str, str] = {}
    safe_items = [(k, ref) for k, ref in items if "\n" not in ref and "\r" not in ref]
    if not safe_items:
        return out
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "cat-file", "--batch"],
            input=("\n".join(f"HEAD:{ref}" for _, ref in safe_items) + "\n").encode("utf-8"),
            capture_output=True, timeout=2.5,
        )
        if proc.returncode != 0:
            return out
        raw, pos = proc.stdout, 0
        for key_rel, _ in safe_items:
            if (nl := raw.find(b"\n", pos)) < 0:
                break
            hdr = raw[pos:nl].decode("utf-8", errors="replace").strip("\r\n")
            pos = nl + 1
            parts = hdr.split()
            if hdr.endswith((" missing", " ambiguous", " submodule")) or (len(parts) == 2 and parts[1] in ("missing", "ambiguous", "submodule")):
                continue
            if len(parts) != 3 or not parts[2].isdigit() or pos + int(parts[2]) > len(raw):
                break
            sz = int(parts[2])
            if parts[1] == "blob":
                out[key_rel] = raw[pos : pos + sz].decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
            pos += sz + 1
    except Exception:
        return out
    return out


def _check_git_repo_dirty_structure(cwd: Path) -> str | None:
    try:
        top = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=1.5)
        if top.returncode != 0:
            return None
        root = Path(top.stdout.strip()).resolve()
        st = subprocess.run(
            ["git", "-C", str(root), "-c", "core.quotePath=false", "status", "--porcelain", "-z", "-uall"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=2.0,
        )
        if st.returncode != 0:
            return None
        candidates, head_items, tokens, idx = [], [], st.stdout.split("\0"), 0
        while idx < len(tokens):
            raw = tokens[idx]
            idx += 1
            if len(raw) < 4:
                continue
            xy, rel = raw[:2], raw[3:]
            orig_rel = tokens[idx] if ("R" in xy or "C" in xy) and idx < len(tokens) else rel
            if "R" in xy or "C" in xy:
                idx += 1
            if "D" in xy or not rel or hs.is_harness_path(Path(rel)):
                continue
            fp = root / rel
            if fp.suffix.lower() not in _STRUCTURAL_EXTS or not fp.is_file():
                continue
            is_untracked = xy == "??"
            candidates.append((rel, fp, is_untracked))
            if not is_untracked:
                head_items.append((rel, orig_rel))
        head_map = _git_head_texts_batch(root, head_items)
        for rel, fp, is_untracked in candidates:
            if err := _check_file_structure(fp, prev_text=None if is_untracked else head_map.get(rel), rel_label=rel):
                return err
    except Exception:
        return None
    return None


def reconcile_ledger(ledger: dict) -> bool:
    changed = False
    state0, corrupt, unjudged = ledger.get("state0") or {}, ledger.get("corrupt_files") or {}, ledger.get("unjudged_edits") or {}
    for k in list(corrupt.keys()):
        rp, s0 = Path(k), state0.get(k)
        if not rp.exists():
            corrupt.pop(k, None)
            if not (isinstance(s0, dict) and s0.get("exists")):
                unjudged.pop(k, None)
            changed = True
        elif isinstance(s0, dict) and s0.get("exists") and rp.is_file() and _sha256_file(rp) == s0.get("sha256"):
            corrupt.pop(k, None)
            unjudged.pop(k, None)
            changed = True
        else:
            err = _check_file_structure(rp, prev_text=s0.get("content") if isinstance(s0, dict) else None, rel_label=rp.name)
            if err is None:
                corrupt.pop(k, None)
                changed = True
            elif err != corrupt.get(k):
                corrupt[k] = err
                changed = True
    for k in list(unjudged.keys()):
        rp, s0 = Path(k), state0.get(k)
        if (not rp.exists() and not (isinstance(s0, dict) and s0.get("exists"))) or (
            isinstance(s0, dict) and s0.get("exists") and rp.is_file() and _sha256_file(rp) == s0.get("sha256")
        ):
            unjudged.pop(k, None)
            changed = True
    if not corrupt and ledger.get("pending_post_warning"):
        ledger["pending_post_warning"] = ""
        changed = True
    if _maybe_reset_judge_rounds(ledger):
        changed = True
    return changed


def check_pre_tool_use(payload: dict, harness: str = "antigravity", agy_runtime: bool = False) -> str | None:
    tool_name = hs.extract_tool_name(payload)
    tool_low, cwd, sid = tool_name.lower(), hs.resolve_cwd(payload), hs.session_id(payload)

    if tool_low in _BUILTIN_WEB_SEARCH_TOOLS:
        if _has_web_search_mcp(cwd):
            return f"Blocked built-in '{tool_name}': 'web-search' MCP is configured. Use search_website(auto_open_top=1) instead."
        return None

    if judge_err := _check_judge_subagent_pre(tool_low, payload, cwd, sid):
        return judge_err

    cmds = hs.extract_shell_commands(payload)
    if hs.extract_last_user_input(payload):
        try:
            import _research_gate as rg
            if rg_err := rg.check_pre_tool_use(payload, cwd, tool_low, cmds):
                return rg_err
        except Exception as exc:
            print(f"[WARN] research_gate PreToolUse failed open: {type(exc).__name__}: {exc}", file=sys.stderr)

    is_view_editor = tool_low == "str_replace_editor" and any(c.strip().lower() in ("view", "view_range") for c in cmds)
    if (tool_low in hs._MUTATION_TOOLS and not is_view_editor) or (not tool_low and hs.extract_path_strings(payload)):
        paths = [rp for rp in hs.resolve_target_paths(payload, cwd) if not hs.is_harness_path(rp)]
        if paths:
            with _locked_ledger(cwd, sid) as (ledger, target):
                changed = False
                for rp in paths:
                    k = str(rp)
                    if k not in ledger["state0"]:
                        if rp.is_file():
                            content = rp.read_text(encoding="utf-8-sig", errors="replace") if rp.stat().st_size <= _MAX_STATE0_BYTES else None
                            ledger["state0"][k] = {"exists": True, "sha256": _sha256_file(rp), "content": content}
                        else:
                            ledger["state0"][k] = {"exists": False, "sha256": "", "content": ""}
                        changed = True
                if changed:
                    _write_ledger_unlocked(cwd, sid, ledger, fp=target)

    for cmd in (cmds if (tool_low in hs._SHELL_TOOLS or not tool_low or cmds) else []):
        if _has_git_gate_cmd(cmd):
            for fp, ledger in hs.find_matching_ledgers(cwd, sid):
                l_cwd = Path(str(ledger.get("cwd") or cwd))
                l_sid = str(ledger.get("session_id") or sid)
                with hs.file_lock(fp.with_suffix(".lock")):
                    ledger = _load_ledger_from_path(fp, l_cwd, l_sid)
                    if reconcile_ledger(ledger):
                        _write_ledger_unlocked(l_cwd, l_sid, ledger, fp=fp)
                if corrupt := (ledger.get("corrupt_files") or {}):
                    return f"Blocked commit/push/PR: unresolved structural error ({next(iter(corrupt.values()))})."
                if unjudged := (ledger.get("unjudged_edits") or {}):
                    j_status, j_detail = reconcile_antigravity_judge(payload, ledger, l_cwd, l_sid, fp=fp)
                    unjudged = ledger.get("unjudged_edits") or {}
                    if unjudged:
                        names = ", ".join(Path(p).name for p in list(unjudged.keys())[:3])
                        if j_status in ("FAIL", "PENDING", "STALE"):
                            return f"Blocked commit/push/PR: unjudged edit(s) [{names}]: {j_detail}."
                        return f"Blocked commit/push/PR: unjudged edit(s) [{names}] require blind-mcp-judge PASS before commit/push/PR."
            if dirty_err := _check_git_repo_dirty_structure(cwd):
                return f"Blocked commit/push/PR: {dirty_err}"

    return None


def _handle_pre_tool_use(payload: dict, harness: str, agy_runtime: bool) -> None:
    if reason := check_pre_tool_use(payload, harness, agy_runtime):
        hs.emit_pre_deny(harness, reason)
    hs.emit_pre_allow(harness, agy_runtime)


def _handle_post_tool_use(payload: dict, harness: str) -> None:
    tool_low = hs.extract_tool_name(payload).lower()
    _maybe_rg = tool_low in (
        "search_website", "mcp_web-search_search_website", "mcp_web_search_search_website",
        "websearch", "web_search", "search_web",
    )
    if tool_low == "call_mcp_tool":
        _mc_args = _extract_tool_args(payload)
        _srv = str(_arg_ci(_mc_args, "ServerName", "server_name", "server") or "").strip().lower()
        _tn = str(_arg_ci(_mc_args, "ToolName", "tool_name", "tool") or "").strip().lower()
        _maybe_rg = _srv in ("web-search", "web_search") and _tn == "search_website"
    if _maybe_rg:
        try:
            import _research_gate as rg
            if rg.is_research_tool_call(payload, tool_low, _has_web_search_mcp):
                rg.record_post_tool_use(payload, hs.resolve_cwd(payload))
                print("{}")
                sys.exit(0)
        except Exception as exc:
            print(f"[WARN] research_gate PostToolUse skipped: {type(exc).__name__}: {exc}", file=sys.stderr)

    if tool_low == "invoke_subagent":
        args = _extract_tool_args(payload)
        tname = _arg_ci(args, "TypeName", "type_name")
        if _is_exact_judge_name(tname):
            cwd, sid = hs.resolve_cwd(payload), hs.session_id(payload)
            with _locked_ledger(cwd, sid) as (ledger, target):
                failed_spawn = bool(
                    payload.get("error")
                    or payload.get("isError")
                    or str(payload.get("status") or "").upper() == "ERROR"
                )
                if failed_spawn:
                    if ledger.get("staged_judge") is not None:
                        ledger["staged_judge"] = None
                        _write_ledger_unlocked(cwd, sid, ledger, fp=target)
                else:
                    staged = ledger.get("staged_judge") if isinstance(ledger.get("staged_judge"), dict) else None
                    target_hashes = (
                        dict(staged["target_hashes"])
                        if (staged is not None and isinstance(staged.get("target_hashes"), dict))
                        else dict(ledger["unjudged_edits"])
                    )
                    if target_hashes or ledger.get("unjudged_edits"):
                        git_sig = staged.get("git_status_sig") if staged is not None else _agy_git_sig(cwd)
                        raw_sidx = payload.get("stepIdx")
                        step_idx = raw_sidx if (isinstance(raw_sidx, int) and not isinstance(raw_sidx, bool)) else None
                        ledger["pending_judge"] = {
                            "step_idx": step_idx,
                            "invoked_at": time.time(),
                            "transcript_path": str(payload.get("transcriptPath") or payload.get("transcript_path") or ""),
                            "target_hashes": target_hashes,
                            "git_status_sig": git_sig,
                        }
                        ledger["judge_rounds"] = int(ledger.get("judge_rounds") or 0) + 1
                        ledger["staged_judge"] = None
                        _write_ledger_unlocked(cwd, sid, ledger, fp=target)
        print("{}")
        sys.exit(0)

    if (tool_low == "str_replace_editor" and any(c.strip().lower() in ("view", "view_range") for c in hs.extract_shell_commands(payload))) or (
        tool_low and tool_low not in hs._MUTATION_TOOLS
    ):
        if tool_low == "ask_question" and not payload.get("error") and not payload.get("isError"):
            if str(payload.get("status") or "").strip().upper() not in ("ERROR", "FAILED"):
                try:
                    import _research_gate as rg
                    rg.record_ask_question(payload, hs.resolve_cwd(payload))
                except Exception as exc:
                    print(f"[WARN] clarify_gate PostToolUse skipped: {type(exc).__name__}: {exc}", file=sys.stderr)
        elif tool_low in ("read_file", "view_file", "read") and not payload.get("error"):
            _img_paths = hs.extract_path_strings(payload)
            if any(Path(p).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") for p in _img_paths):
                try:
                    import _research_gate as rg
                    rg.record_visual_event(payload, hs.resolve_cwd(payload), "checked")
                except Exception as exc:
                    print(f"[WARN] visual_gate read skipped: {type(exc).__name__}: {exc}", file=sys.stderr)
        print("{}")
        sys.exit(0)

    cwd, sid = hs.resolve_cwd(payload), hs.session_id(payload)
    paths = [rp for rp in hs.resolve_target_paths(payload, cwd) if not hs.is_harness_path(rp)]
    if not paths:
        print("{}")
        sys.exit(0)
    if not payload.get("error") and any(rp.suffix.lower() in (".html", ".htm", ".svg") for rp in paths):
        try:
            import _research_gate as rg
            rg.record_visual_event(payload, cwd, "dirty")
        except Exception as exc:
            print(f"[WARN] visual_gate write skipped: {type(exc).__name__}: {exc}", file=sys.stderr)

    art_root: Path | None = None
    if isinstance(raw_art := payload.get("artifactDirectoryPath"), str) and raw_art.strip():
        try:
            art_root = Path(raw_art.strip()).expanduser().resolve()
        except Exception:
            art_root = None

    errors: list[str] = []
    with _locked_ledger(cwd, sid) as (ledger, target):
        ledger_dirty = False
        for rp in paths:
            k = str(rp)
            s0 = ledger["state0"].get(k)
            prev_text = s0["content"] if (isinstance(s0, dict) and s0.get("exists") and isinstance(s0.get("content"), str)) else (_git_head_text(cwd, rp) if s0 is None else None)
            err = _check_file_structure(rp, prev_text=prev_text, rel_label=rp.name)
            sha_after = _sha256_file(rp) if rp.is_file() else ""
            is_ext_art = bool(art_root is not None and rp.is_relative_to(art_root) and not rp.is_relative_to(cwd))
            if err:
                ledger["corrupt_files"][k] = err
                if sha_after and not is_ext_art:
                    ledger["unjudged_edits"][k] = sha_after
                    ledger["judged_hashes"].pop(k, None)
                    ledger["pending_judge"] = None
                    ledger["staged_judge"] = None
                errors.append(err)
                ledger_dirty = True
            else:
                if ledger["corrupt_files"].pop(k, None) is not None:
                    ledger_dirty = True
                if not is_ext_art and rp.is_file() and rp.suffix.lower() in _STRUCTURAL_EXTS:
                    reverted = bool(isinstance(s0, dict) and s0.get("exists") and sha_after == s0.get("sha256"))
                    after_text = rp.read_text(encoding="utf-8-sig", errors="replace")
                    if reverted or not _is_nontrivial_edit(prev_text, after_text, rp.suffix.lower()):
                        if ledger["unjudged_edits"].pop(k, None) is not None:
                            ledger_dirty = True
                        if _maybe_reset_judge_rounds(ledger):
                            ledger_dirty = True
                    elif ledger["judged_hashes"].get(k) != sha_after or not sha_after:
                        ledger["judged_hashes"].pop(k, None)
                        ledger["unjudged_edits"][k] = sha_after
                        ledger["pending_judge"] = None
                        ledger["staged_judge"] = None
                        ledger_dirty = True
                elif not is_ext_art and not rp.exists() and isinstance(s0, dict) and not s0.get("exists"):
                    if ledger["unjudged_edits"].pop(k, None) is not None:
                        ledger_dirty = True
                    if _maybe_reset_judge_rounds(ledger):
                        ledger_dirty = True

        if errors:
            detail = " | ".join(errors)[:500]
            if harness == "antigravity":
                ledger["pending_post_warning"] = detail
            _write_ledger_unlocked(cwd, sid, ledger, fp=target)
        else:
            if not ledger["corrupt_files"] and ledger.get("pending_post_warning"):
                ledger["pending_post_warning"] = ""
                ledger_dirty = True
            if ledger_dirty:
                _write_ledger_unlocked(cwd, sid, ledger, fp=target)

    if errors:
        detail = " | ".join(errors)[:500]
        if harness == "copilot":
            print(json.dumps({"additionalContext": detail}, ensure_ascii=False))
        elif harness == "claude":
            print(json.dumps({"decision": "block", "reason": detail}, ensure_ascii=False))
        else:
            print("{}")
        sys.exit(0)
    print("{}")
    sys.exit(0)


def _pop_pending_hints(cwd: Path, sid: str) -> list[str]:
    hints: list[str] = []
    now = time.time()
    try:
        cwd_key = hs.ledger_key(cwd.resolve(), sid)
    except OSError:
        cwd_key = hs.ledger_key(cwd, sid)
    fname = f"hints_{cwd_key}.json"
    for sdir in hs._candidate_state_dirs(cwd):
        if hs.is_symlink_or_reparse(sdir):
            continue
        hfp = sdir / fname
        if not hfp.is_file() or hs.is_symlink_or_reparse(hfp):
            continue
        with hs.file_lock(hfp.with_suffix(".lock")):
            if not hfp.is_file() or hs.is_symlink_or_reparse(hfp):
                continue
            try:
                data = json.loads(hfp.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            updated = data.get("updated_at")
            if isinstance(updated, bool) or not isinstance(updated, (int, float)) or not math.isfinite(updated):
                continue
            if updated > 0 and (now - float(updated)) > hs.LEDGER_TTL_S:
                continue
            raw_hints = data.get("pending_hints")
            if not isinstance(raw_hints, list) or not raw_hints:
                continue
            popped: list[str] = []
            for item in raw_hints:
                s = hs.sanitize_hint_text(str(item))
                if s and s not in popped and s not in hints:
                    popped.append(s)
            data["pending_hints"] = []
            data["updated_at"] = time.time()
            try:
                hs.atomic_write_json(hfp, data)
            except Exception as exc:
                print(f"[WARN] failed to clear pending_hints: {exc}", file=sys.stderr)
                continue
            hints.extend(popped)
    return hints


def _handle_post_invocation(payload: dict) -> None:
    cwd, sid, warnings = hs.resolve_cwd(payload), hs.session_id(payload), []
    for fp, ledger in hs.find_matching_ledgers(cwd, sid):
        l_cwd = Path(str(ledger.get("cwd") or cwd))
        l_sid = str(ledger.get("session_id") or sid)
        with hs.file_lock(fp.with_suffix(".lock")):
            fresh = _load_ledger_from_path(fp, l_cwd, l_sid)
            if w := str(fresh.get("pending_post_warning") or "").strip():
                warnings.append(w)
                fresh["pending_post_warning"] = ""
                _write_ledger_unlocked(l_cwd, l_sid, fresh, fp=fp)
    hints = _pop_pending_hints(cwd, sid)
    if warnings:
        steps: list[dict] = [{"userMessage": " | ".join(warnings)[:500]}]
        if hints:
            steps.append({"systemMessage": {"systemMessage": " | ".join(hints)[:500]}})
        print(json.dumps({"injectSteps": steps, "terminationBehavior": "force_continue"}, ensure_ascii=False))
    elif hints:
        print(json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": " | ".join(hints)[:500]}}]}, ensure_ascii=False))
    else:
        print("{}")
    sys.exit(0)


def _judge_verdict_is_pass(payload: dict, force_mark: bool, argv: list[str] | None = None) -> bool:
    ev_low = str(payload.get("hookEventName") or payload.get("hook_event_name") or "").lower()
    if (force_mark or "--subagent-stop" in (argv or []) or ev_low == "subagentstop") and hs.session_id(payload) == "default" and "--force" not in (argv or []):
        return False
    if force_mark:
        return True
    agent_name = str(
        payload.get("agentName") or payload.get("agent_name")
        or payload.get("subagentName") or payload.get("subagent_name")
        or payload.get("subagentType") or payload.get("agentType")
        or payload.get("agent_type") or payload.get("name") or ""
    ).lower()
    if not _is_exact_judge_name(agent_name):
        return False

    chunks = [c for k in ("verdict", "last_assistant_message", "response", "lastMessage", "output", "result", "summary", "toolResult") if payload.get(k) is not None for c in hs.iter_strings(payload.get(k))]
    source_txt = "\n".join(c for c in chunks if str(c).strip())
    if not source_txt:
        tp = payload.get("agent_transcript_path") or payload.get("agentTranscriptPath") or payload.get("transcriptPath") or payload.get("transcript_path")
        if isinstance(tp, str) and tp.strip() and not tp.strip().startswith(("\\\\", "//")):
            try:
                tp_path = Path(tp.strip())
                if not hs.is_symlink_or_reparse(tp_path) and not hs.is_symlink_or_reparse(tp_path.parent):
                    import stat as _stat
                    if tp_path.exists() and _stat.S_ISREG(os.lstat(tp_path).st_mode):
                        source_txt = tp_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                source_txt = ""
    if not source_txt.strip():
        return False

    if isinstance(raw_v := payload.get("verdict"), str) and raw_v.strip():
        v_up = raw_v.strip().strip("`*_").upper()
        if v_up != "PASS":
            return False

    cleaned_lines, fence_char, fence_len = [], "", 0
    for ln in source_txt.replace("\r\n", "\n").splitlines():
        s = ln.lstrip()
        if m_f := re.match(r"^(`{3,}|~{3,})", s):
            marker = m_f.group(1)
            if not fence_char:
                fence_char, fence_len = marker[0], len(marker)
                continue
            if marker[0] == fence_char and len(marker) >= fence_len and not s[len(marker):].strip():
                fence_char, fence_len = "", 0
                continue
        if not fence_char and not s.startswith(">"):
            cleaned_lines.append(ln)
    cleaned_txt = "\n".join(cleaned_lines)

    if _FAIL_GUARD_RE.search(cleaned_txt) or _CONDITIONAL_VERDICT_RE.search(cleaned_txt):
        return False
    explicit, line_matches = list(_EXPLICIT_VERDICT_RE.finditer(cleaned_txt)), list(_LINE_VERDICT_RE.finditer(cleaned_txt))
    if any(m.group(1).upper() == "FAIL" for m in explicit + line_matches):
        return False
    if explicit:
        return explicit[-1].group(1).upper() == "PASS"
    if _ANY_VERDICT_HDR_RE.search(cleaned_txt):
        return False
    return bool(line_matches and line_matches[-1].group(1).upper() == "PASS")


def _handle_subagent_stop_or_mark(payload: dict, force_mark: bool, argv: list[str] | None = None) -> None:
    if not _judge_verdict_is_pass(payload, force_mark, argv):
        print("{}")
        sys.exit(0)
    cwd, sid = hs.resolve_cwd(payload), hs.session_id(payload)
    for fp, ledger in hs.find_matching_ledgers(cwd, sid):
        l_cwd = Path(str(ledger.get("cwd") or cwd))
        l_sid = str(ledger.get("session_id") or sid)
        with hs.file_lock(fp.with_suffix(".lock")):
            fresh = _load_ledger_from_path(fp, l_cwd, l_sid)
            changed = False
            for k in list(fresh.get("unjudged_edits", {}).keys()):
                rp, s0 = Path(k), fresh["state0"].get(k)
                prev_text = s0.get("content") if isinstance(s0, dict) else None
                if rp.is_file() and _check_file_structure(rp, prev_text=prev_text, rel_label=rp.name) is None:
                    fresh["judged_hashes"][k] = _sha256_file(rp)
                    fresh["unjudged_edits"].pop(k, None)
                    fresh["corrupt_files"].pop(k, None)
                    changed = True
                elif not rp.exists():
                    fresh["unjudged_edits"].pop(k, None)
                    changed = True
            if not fresh.get("corrupt_files") and fresh.get("pending_post_warning"):
                fresh["pending_post_warning"] = ""
                changed = True
            if changed:
                fresh["pending_judge"] = None
                fresh["staged_judge"] = None
            if _maybe_reset_judge_rounds(fresh):
                changed = True
            if changed:
                _write_ledger_unlocked(l_cwd, l_sid, fresh, fp=fp)
    print("{}")
    sys.exit(0)


def main() -> None:
    argv = sys.argv[1:]
    is_pre = "--pre-tool-use" in argv or not any(f in argv for f in ("--post-tool-use", "--post-invocation", "--subagent-stop", "--mark-judged"))
    def _allow_early() -> None:
        hs.emit_pre_allow(hs.detect_harness(None, argv), hs.is_agy_runtime(None, argv)) if is_pre else (print("{}"), sys.exit(0))

    try:
        raw_stdin = sys.stdin.read()
    except Exception:
        _allow_early()
    if not raw_stdin or not raw_stdin.strip():
        if "--mark-judged" not in argv:
            _allow_early()
        payload: dict = {}
    else:
        try:
            payload = json.loads(raw_stdin)
        except Exception:
            _allow_early()
        if not isinstance(payload, dict):
            _allow_early()

    payload = hs.parse_json_strings(payload)
    harness, agy_runtime = hs.detect_harness(payload, argv), hs.is_agy_runtime(payload, argv)
    ev = str(payload.get("hookEventName") or payload.get("hook_event_name") or "").lower()

    try:
        if "--mark-judged" in argv:
            _handle_subagent_stop_or_mark(payload, force_mark=True, argv=argv)
        elif "--subagent-stop" in argv or ev == "subagentstop":
            _handle_subagent_stop_or_mark(payload, force_mark=False, argv=argv)
        elif "--post-invocation" in argv or ev == "postinvocation":
            _handle_post_invocation(payload)
        elif "--post-tool-use" in argv or ev == "posttooluse":
            _handle_post_tool_use(payload, harness)
        else:
            _handle_pre_tool_use(payload, harness, agy_runtime)
    except SystemExit:
        raise
    except Exception as exc:
        mode = "pre" if is_pre else (ev or "post")
        print(f"[ERROR] verification_gate_hook ({mode}): {type(exc).__name__}: {exc}", file=sys.stderr)
        if is_pre:
            hs.emit_pre_deny(harness, f"Blocked by verification_gate_hook: internal error ({type(exc).__name__}).")
        print("{}")
        sys.exit(0)


if __name__ == "__main__":
    main()
