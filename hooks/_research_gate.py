#!/usr/bin/env python3
"""Pure-stdlib Craft & Medium research gate shared across PreInvocation, PreToolUse, PostToolUse, and Stop hooks."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import time
from typing import Callable

import _hook_shared as hs

_MAX_PROMPT_ENTRIES = 32
_MAX_CONV_ENTRIES = 16
_MAX_FAILED_ATTEMPTS = 2
_MIN_RESULT_CHARS = 60

_SEARCH_TOOL_DIRECT = frozenset({
    "search_website",
    "mcp_web-search_search_website",
    "mcp_web_search_search_website",
})
_BUILTIN_SEARCH_TOOLS = frozenset({"websearch", "web_search", "search_web"})
_WEB_SERVER_NAMES = frozenset({"web-search", "web_search"})
_PLAN_GATE_TOOLS = frozenset({"exit_plan_mode"})
_EXTRA_MUTATION_TOOLS = frozenset({"delete_file", "rename_file", "move_file", "append_file"})
_EXTRA_SHELL_WRITE_EXES = frozenset({"tee-object", "copy-item", "move-item", "rename-item", "new-item", "set-content", "add-content", "out-file", "clear-content"})
_DOWNLOAD_WRITE_EXES = frozenset({"curl", "curl.exe", "wget", "wget.exe", "iwr", "invoke-webrequest", "irm", "invoke-restmethod"})
_PY_EXES = frozenset({"python", "python3", "python.exe", "python3.exe", "py", "py.exe"})
_PY_BOOL_FLAGS = frozenset({"-b", "-u", "-e", "-s", "-i", "-o", "-oo", "-q", "-v", "-d"})
_PY_BAD_PREFIXES = ("-c", "-m", "-w", "-x")
_UV_VAL_FLAGS = frozenset({"--directory", "--project", "--python", "--with", "--with-editable", "--from", "--index", "--extra-index-url", "-p", "-w", "-C"})
_ENC_PS_RE = re.compile(
    r"(?:^|\s)-(?:ec|e|en|enc|enco|encod|encode|encoded|encodedc|encodedco|"
    r"encodedcom|encodedcomm|encodedcomma|encodedcomman|encodedcommand)\b",
    re.IGNORECASE,
)
_HEREDOC_EXE_RE = re.compile(r"\b(?:python3?|py|node|powershell|pwsh)(?:\.exe)?\b", re.IGNORECASE)
_NULL_SINK_RE = re.compile(r"^(?:\$null|/dev/null|nul)(?:$|[\s;|&)])", re.IGNORECASE)

_SCRIPT_WRITE_API_RE = re.compile(
    r"(?is)(?:\.write_text\s*\(|\.write_bytes\s*\(|\bwriteFile(?:Sync)?\s*\(|"
    r"\bos\.write\s*\(|\bshutil\.(?:copy\w*|move|rmtree)\s*\(|"
    r"\burllib\.request\.urlretrieve\s*\(|"
    r"\[(?:System\.)?IO\.File\]::(?:WriteAll|AppendAll|Create|Copy|Move))"
)
_OPEN_CALL_RE = re.compile(r"(?i)(?:(?P<prefix>\bos\.|\.)?open\s*\()")
_WRITE_MODE_LIT_RE = re.compile(r"""^\s*['"]([wax+rbtU]*[wax+][wax+rbtU]*)['"]""", re.IGNORECASE)
_WRITE_MODE_KW_RE = re.compile(r"""\bmode\s*=\s*['"]([wax+rbtU]*[wax+][wax+rbtU]*)['"]""", re.IGNORECASE)
_OS_WRITE_FLAG_RE = re.compile(r"\bO_(?:WRONLY|CREAT|TRUNC|RDWR)\b")
_SHELL_WRAPPER_EXES = frozenset({"bash", "sh", "zsh", "dash", "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe"})

_OPT_OUT_CORE = (
    r"(?:zonder\s+web\s*-?\s*search|geen\s+web\s*-?\s*search|"
    r"skip\s+(?:web\s*-?\s*)?search|no\s+web\s*-?\s*search|"
    r"without\s+web\s*-?\s*search|offline\s+only)"
)
_OPT_OUT_RE = re.compile(
    rf"(?i)(?:^\s*{_OPT_OUT_CORE}\s*[.!?,;:]*\s*$"
    rf"|^\s*{_OPT_OUT_CORE}\s*[,;:—–-]"
    rf"|[,;:—–-]\s*{_OPT_OUT_CORE}\s*[.!?]*\s*$"
    rf"|[\(\[]\s*{_OPT_OUT_CORE}\s*[\)\]])"
)
_SLASH_ONLY_RE = re.compile(r"^/[a-zA-Z][a-zA-Z0-9_-]*$")
_ACK_PHRASES = frozenset({
    "ja", "nee", "ok", "okay", "oke", "top", "fijn", "mooi", "prima",
    "akkoord", "akk", "go", "gaan", "start", "doe maar", "ga door", "ga verder",
    "volgende", "verder", "bedankt", "dank", "dankje", "thanks", "thx",
    "super", "nice", "yes", "no", "sure", "proceed", "continue",
    "approved", "lgtm", "ship it", "done", "klaar", "check", "klopt",
    "goed", "is goed", "ja graag", "ok top", "top dank", "prima dank",
    "ja doe maar", "ok doe maar", "ja ga door", "akkoord ga door", "prima doe maar",
})
_URL_RE = re.compile(r"https?://", re.IGNORECASE)
_SEARCH_OK_HDR_RE = re.compile(
    r"^(?:#\s*(?:Source:|DuckDuckGo Search Results)|Known verified evidence\b)",
    re.IGNORECASE,
)
_NO_RESULT_RE = re.compile(
    r"(?:no results found|http\s*202\b|rate[\s_-]*limit|captcha|anomaly-modal|bot[\s_-]*check|"
    r"disabled\s+mcp|access\s+denied)",
    re.IGNORECASE,
)
_HTTP_ERR_RE = re.compile(
    r"(?:\bHTTP(?:/\d(?:\.\d)?)?\s*[45]\d\d\b|"
    r"\b(?:400\s+Bad\s+Request|401\s+Unauthorized|403\s+Forbidden|404\s+Not\s+Found|"
    r"429\s+Too\s+Many|500\s+Internal\s+Server|502\s+Bad\s+Gateway|503\s+Service\s+Unavailable|"
    r"504\s+Gateway\s+Timeout)\b|"
    r"Traceback\s*\(most recent call last\):|"
    r"\b(?:TimeoutError|ConnectionError|ConnectTimeout|ReadTimeout|SSLError|URLError|socket\.timeout)\b|"
    r"\bconnection\s+(?:timeout|timed\s+out|refused|reset)\b)",
    re.IGNORECASE,
)

_VISUAL_OUT_EXTS = frozenset({".html", ".htm", ".svg"})
_VISUAL_IMG_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
_MAX_VISUAL_READS = 4
_MAX_SEARCH_CALLS = 4
_CLARIFY_MAX_CHARS = 1200
_CLARIFY_MAX_CTX_CHARS = 360
_IMAGE_READ_TOOLS = frozenset({"read_file", "view_file", "read"})
_META_MAX_CHARS = 140
_CLARIFY_OPT_OUT_CORE = (
    r"(?:beslis\s+jij|kies\s+jij|"
    r"skip\s+vragen|zonder\s+vragen|geen\s+vragen|sla\s+vragen\s+over|"
    r"skip\s+questions|no\s+questions|without\s+questions|"
    r"ga\s+direct\s+door|direct\s+uitvoeren|just\s+build\s+it|decide\s+for\s+me)"
)
_CLARIFY_OPT_OUT_RE = re.compile(
    rf"(?i)(?:^\s*{_CLARIFY_OPT_OUT_CORE}\s*[.!?,;:]*\s*$"
    rf"|^\s*{_CLARIFY_OPT_OUT_CORE}\s*[,;:—–-]"
    rf"|[,;:—–-]\s*{_CLARIFY_OPT_OUT_CORE}\s*[.!?]*\s*$"
    rf"|[\(\[]\s*{_CLARIFY_OPT_OUT_CORE}\s*[\)\]])"
)
_CLARIFY_SPEC_RE = re.compile(r"(?i)(?:\boutput\s+path\s*:|\bconstraints\s*:|```)")
_PLANNER_CMD_RE = re.compile(r"^/(?:forensic-audit-skills:)?docs-first-planner\b", re.IGNORECASE)
_CLARIFY_INTENT_RE = re.compile(
    r"(?i)\b(?:bouw(?:en)?|maak|maken|cre[eë](?:er|ren)|ontwerp(?:en)?|plan(?:nen)?|"
    r"schrijf|schrijven|implemente(?:er|ren)|refactor\w*|verbouw(?:en)?|"
    r"renove(?:er|ren)|leer|leren|verdien(?:en)?|optimalise(?:er|ren)|"
    r"build|create|design|make|write|implement|renovate|learn|earn|optimi[sz]e|"
    r"develop|generate|scaffold)\b"
)
_CTX_MARKER_FILES = (
    "package.json", "pyproject.toml", "requirements.txt", "project.godot",
    "Cargo.toml", "go.mod", "index.html", "GEMINI.md", "CLAUDE.md", "AGENTS.md",
)
_CTX_SKIP_DIRS = frozenset({
    ".git", ".harness", ".venv", "venv", "node_modules", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "archive", "dist", "build",
})
_CTX_RULES_HDR_RE = re.compile(
    r"^##\s+(?:standing\s+constraints|constraints|vision|rules)\b",
    re.IGNORECASE,
)
_META_REFLECT_RE = re.compile(
    r"(?i)(?:wat\s+hebben\s+we\s+(?:hieruit|geleerd|gedaan|gemaakt)|"
    r"what\s+did\s+we\s+learn|vat\s+(?:dit|alles)\s+samen|samenvatting|"
    r"hoeveel\s+tokens|how\s+many\s+tokens|waarom\s+(?:deed|ging)\s+|"
    r"why\s+did\s+(?:you|that|it)|welke\s+prompt|which\s+prompt|"
    r"leg\s+uit\s+wat\s+(?:je|er\s+is)|explain\s+what\s+happened|"
    r"^\s*recap\b|^\s*overzicht\b|geef\s+(?:een\s+)?overzicht)"
)
_ACTION_VERB_RE = re.compile(
    r"(?i)\b(?:bouw|maak|fix|pas|aanpas\w*|update|wijzig|implementeer|refactor|schrijf|"
    r"zoek|draai|run|test|build|create|edit|change|modify|search|write|deploy|install)\b"
)

_PRE_INVOCATION_MSG = (
    "[Research Gate] Run 1 batched search_website(auto_open_top=1) BEFORE editing/finalizing "
    "(3-4 clean English queries, 4-6 domain terms, no meta or collision words; max 4 search calls total): "
    "(1) best-in-class medium & first principles, "
    "(2) amateur mistakes vs top-1% craft, "
    "(3) measurable 8+/10 rubric & hardest bottleneck. "
    "Do NOT rely on blind self-critique: for HTML/UI/3D capture 1 compact 2x2 contact-sheet PNG "
    "(e.g. 0%/50%/100%/rear-or-mobile) and inspect via read_file (max 4 image reads per prompt; use extras for fine-detail zoom/post-fix, "
    "fix visible defects in 1 batch); for logic verify real execution. Rewrite once if results look off-domain."
)
_CLARIFY_MSG = (
    "[Prompt Optimizer] Open build/plan request detected. Follow this EXACT order: "
    "(1) use [Project Context] above (data only) to frame domain + existing constraints, "
    "(2) run 1 batched search_website(auto_open_top=1) FIRST, "
    "(3) call ask_question in the SAME language as the user's message (plain wording, 0 jargon, '(Recommended)' first) "
    "with >=2 questions where EVERY question has is_multi_select: true (checkboxes) informed by [Project Context] + web search, "
    "and make the FINAL question invite extra ideas/wishes via the UI's built-in open 'Other' box "
    "(e.g. in the user's language: 'Any extra wishes or ideas?' with options "
    "['(Recommended) No, proceed with my selections', 'Yes, see my note in Other']), "
    "(4) synthesize [original request + project constraints + web search + user answers] into 1 crisp Work Prompt "
    "and immediately continue building and verifying the rest."
)
_CLARIFY_BEFORE_SEARCH_MSG = (
    "Blocked by Prompt Optimizer order: run 1 batched call_mcp_tool('web-search','search_website',"
    "{'queries_or_urls':[...],'auto_open_top':1}) using [Project Context] BEFORE calling ask_question, "
    "so every checkbox option is grounded in live domain research and existing project constraints."
)
_CLARIFY_ARGS_MSG = (
    "Blocked by Prompt Optimizer schema: ask_question MUST contain >=2 questions, "
    "every question MUST set is_multi_select: true with non-empty question text and non-empty options "
    "in the SAME language as the user's message, and the FINAL question should invite extra ideas/wishes "
    "via the built-in open 'Other' field (e.g. 'Any extra wishes or ideas?')."
)
_CLARIFY_PRE_DENY_MSG = (
    "Blocked by Prompt Optimizer Gate: after search_website completes, call ask_question with >=2 "
    "is_multi_select: true checkbox questions in the SAME language as the user's message "
    "(plain wording, '(Recommended)' first, grounded in [Project Context] + web search, "
    "final question inviting extra ideas via open 'Other'), then synthesize 1 Work Prompt and proceed. "
    "Opt out with 'decide for me' or '(skip questions)'."
)
_RESEARCH_CAP_MSG = (
    "Research Budget Gate: max 4 successful search_website calls reached for this prompt. "
    "Stop researching, synthesize the verified findings you already have (flag remaining gaps honestly), "
    "and write the final deliverable now."
)
_PRE_DENY_MSG = (
    "Blocked by Research Gate: run 1 batched call_mcp_tool('web-search','search_website',"
    "{'queries_or_urls':[...],'auto_open_top':1}) first (3-4 clean English queries: "
    "best-in-class medium/first principles, amateur mistakes vs top-1% craft, 8+/10 rubric & bottleneck). "
    "Opt out explicitly with '(skip search)' or '(zonder websearch)'."
)
_STOP_NUDGE_MSG = (
    "Research Gate: run 1 batched search_website(auto_open_top=1) call "
    "(3-4 clean English queries: medium/first principles, amateur mistakes vs top-1% craft, "
    "8+/10 rubric & bottleneck) before finalizing."
)
_VISUAL_STOP_MSG = (
    "Visual Gate: HTML/UI/SVG was written without inspecting a rendered screenshot. "
    "Capture 1 compact 2x2 contact-sheet PNG (headless Chrome CDP) showing key states, inspect via read_file "
    "(max 4 image reads; optional close-up zoom for fine text/aliasing), and fix visible defects in 1 batch before finishing."
)
_VISUAL_CAP_MSG = (
    "Visual Budget Gate: max 4 image reads reached for this build prompt. "
    "Combine remaining views into 1 compact 2x2 contact-sheet PNG (or finish after your current fix) to save tokens without losing acuity."
)


def _safe_int(val: object) -> int:
    if isinstance(val, bool) or val is None:
        return 0
    if isinstance(val, int):
        return max(0, val)
    if isinstance(val, float) and math.isfinite(val):
        return max(0, int(val))
    if isinstance(val, str) and val.strip().isdigit():
        return max(0, int(val.strip()))
    return 0


def _safe_float(val: object) -> float:
    if isinstance(val, bool) or val is None:
        return 0.0
    if isinstance(val, (int, float)) and math.isfinite(float(val)):
        return max(0.0, float(val))
    return 0.0


def prompt_hash(text: str) -> str:
    norm = " ".join(text.strip().lower().split())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def is_meta_reflection_prompt(text: str) -> bool:
    """True for short conversational recap/meta questions about the current chat (never skips PreToolUse mutations)."""
    s = text.strip()
    if not s or len(s) > _META_MAX_CHARS:
        return False
    if _ACTION_VERB_RE.search(s):
        return False
    return bool(_META_REFLECT_RE.search(s))


def is_skip_prompt(text: str) -> bool:
    s = text.strip()
    if not s:
        return True
    if _OPT_OUT_RE.search(s):
        return True
    if _SLASH_ONLY_RE.match(s):
        return True
    norm = " ".join(re.sub(r"[!?.,:;]+", " ", s.lower()).split())
    return norm in _ACK_PHRASES


def needs_clarify_prompt(text: str) -> bool:
    """True for open build/create/plan requests (<= 1200 chars, incl. /docs-first-planner) lacking formal specs or opt-out."""
    s = text.strip()
    if is_skip_prompt(s) or is_meta_reflection_prompt(s):
        return False
    if _CLARIFY_OPT_OUT_RE.search(s):
        return False
    if len(s) > _CLARIFY_MAX_CHARS or _CLARIFY_SPEC_RE.search(s):
        return False
    if _PLANNER_CMD_RE.match(s) and _PLANNER_CMD_RE.sub("", s, count=1).strip():
        return True
    return bool(_CLARIFY_INTENT_RE.search(s))


def _read_git_branch(root: Path) -> str:
    head = root / ".git" / "HEAD"
    try:
        if not head.is_file() or hs.is_symlink_or_reparse(head):
            return ""
        raw = head.read_text(encoding="utf-8", errors="ignore").strip()
        if raw.startswith("ref: refs/heads/"):
            return hs.sanitize_hint_text(raw[len("ref: refs/heads/"):], max_len=48)
        if re.match(r"^[0-9a-fA-F]{7,40}$", raw):
            return raw[:7]
    except OSError:
        return ""
    return ""


def _read_docs_index_note(root: Path) -> str:
    idx = root / "docs" / "index.md"
    try:
        if not idx.is_file() or hs.is_symlink_or_reparse(idx):
            return ""
        with idx.open("r", encoding="utf-8", errors="ignore") as fh:
            text = fh.read(16384)
    except OSError:
        return ""
    in_section = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            if _CTX_RULES_HDR_RE.match(line):
                in_section = True
                continue
            if in_section:
                break
        elif in_section and line and not line.startswith(("<!--", "|", "```", "---")):
            cleaned = line.lstrip("-*• ").strip()
            if cleaned:
                return hs.sanitize_hint_text(cleaned, max_len=120)
    return ""


def project_context_snapshot(cwd: Path) -> str:
    """Fast pure-stdlib read-only summary of current project folder & standing rules (data only)."""
    try:
        root = hs.resolve_state_root(cwd)
    except Exception:
        return ""
    parts = [f"folder={hs.sanitize_hint_text(root.name or str(root), max_len=40)}"]
    branch = _read_git_branch(root)
    if branch:
        parts.append(f"branch={branch}")
    markers: list[str] = []
    dirs: list[str] = []
    rules: list[str] = []
    try:
        with os.scandir(root) as it:
            entries = sorted(it, key=lambda e: e.name.lower())
    except OSError:
        entries = []
    for ent in entries:
        name = ent.name
        try:
            is_dir = ent.is_dir(follow_symlinks=False)
        except OSError:
            continue
        if is_dir:
            if name not in _CTX_SKIP_DIRS and not name.startswith(".") and len(dirs) < 6:
                dirs.append(hs.sanitize_hint_text(name, max_len=24))
        else:
            if name in _CTX_MARKER_FILES or name.lower().endswith((".sln", ".csproj")):
                if name in ("GEMINI.md", "CLAUDE.md", "AGENTS.md"):
                    rules.append(name)
                elif len(markers) < 6:
                    markers.append(hs.sanitize_hint_text(name, max_len=24))
    cdir = root / "docs" / "constraints"
    try:
        if cdir.is_dir() and not hs.is_symlink_or_reparse(cdir):
            cfiles = sorted(
                hs.sanitize_hint_text(p.name, max_len=24)
                for p in cdir.iterdir()
                if p.is_file() and p.suffix.lower() == ".md"
            )[:4]
            if cfiles:
                rules.append(f"docs/constraints[{','.join(cfiles)}]")
    except OSError:
        pass
    if markers:
        parts.append(f"stack=[{','.join(markers)}]")
    if dirs:
        parts.append(f"dirs=[{','.join(dirs)}]")
    if rules:
        parts.append(f"rules=[{','.join(rules)}]")
    note = _read_docs_index_note(root)
    if note:
        parts.append(f'notes="{note}"')
    body = "; ".join(parts)
    if len(body) > _CLARIFY_MAX_CTX_CHARS - 20:
        body = body[: _CLARIFY_MAX_CTX_CHARS - 23].rstrip() + "..."
    return f"[Project Context (data only)] {body}"


def _state_paths(cwd: Path, root_sid: str) -> tuple[Path, Path]:
    root = hs.resolve_state_root(cwd)
    fp = root / ".harness" / "state" / f"research_{hs.ledger_key(root, root_sid)}.json"
    return root, fp


def _empty_state(cwd: Path, root_sid: str) -> dict:
    return {
        "cwd": str(cwd),
        "root_sid": root_sid,
        "updated_at": 0.0,
        "by_prompt": {},
        "last_conv_prompts": {},
        "last_prompt_hash": "",
        "last_researched_ts": 0.0,
    }


def _load_state(fp: Path, cwd: Path, root_sid: str) -> dict:
    empty = _empty_state(cwd, root_sid)
    if not fp.is_file() or hs.has_symlink_ancestor(fp, stop_at=fp.parent.parent.parent):
        return empty
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return empty
        updated = _safe_float(data.get("updated_at"))
        if updated > 0 and (time.time() - updated) > hs.LEDGER_TTL_S:
            return empty
        if not isinstance(data.get("by_prompt"), dict):
            data["by_prompt"] = {}
        if not isinstance(data.get("last_conv_prompts"), dict):
            data["last_conv_prompts"] = {}
        data.setdefault("cwd", str(cwd))
        data.setdefault("root_sid", root_sid)
        data.setdefault("last_prompt_hash", "")
        data["last_researched_ts"] = _safe_float(data.get("last_researched_ts"))
        return data
    except Exception:
        return empty


def _entry_for(state: dict, ph: str) -> dict:
    raw = state["by_prompt"].get(ph)
    if not isinstance(raw, dict):
        raw = {}
    return {
        "researched": raw.get("researched") is True,
        "failed_attempts": _safe_int(raw.get("failed_attempts")),
        "bypass_reason": str(raw.get("bypass_reason") or "") if isinstance(raw.get("bypass_reason"), str) else "",
        "injected": raw.get("injected") is True,
        "stop_nudged": raw.get("stop_nudged") is True,
        "search_calls": _safe_int(raw.get("search_calls")),
        "asked_user": raw.get("asked_user") is True,
        "visual_dirty": raw.get("visual_dirty") is True,
        "visual_checked": raw.get("visual_checked") is True,
        "visual_nudged": raw.get("visual_nudged") is True,
        "visual_reads": _safe_int(raw.get("visual_reads")),
        "ts": _safe_float(raw.get("ts")),
    }


def _save_state_unlocked(fp: Path, state: dict, cwd: Path, root_sid: str) -> None:
    bp = state["by_prompt"]
    if len(bp) > _MAX_PROMPT_ENTRIES:
        keep = sorted(
            bp.items(),
            key=lambda kv: _safe_float(kv[1].get("ts")) if isinstance(kv[1], dict) else 0.0,
        )[-_MAX_PROMPT_ENTRIES:]
        state["by_prompt"] = dict(keep)
    lc = state["last_conv_prompts"]
    if len(lc) > _MAX_CONV_ENTRIES:
        keys = list(lc.keys())[-_MAX_CONV_ENTRIES:]
        state["last_conv_prompts"] = {k: lc[k] for k in keys}
    state["cwd"] = str(cwd)
    state["root_sid"] = root_sid
    state["updated_at"] = time.time()
    hs.atomic_write_json(fp, state)


def _is_unlocked(entry: dict) -> bool:
    return bool(entry["researched"] or entry["bypass_reason"])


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


def _has_write_open_call(text: str) -> bool:
    for m in _OPEN_CALL_RE.finditer(text):
        prefix = (m.group("prefix") or "").lower()
        start = m.end()
        depth = 1
        in_q = ""
        args: list[str] = []
        buf_start = start
        i = start
        n = len(text)
        while i < n and depth > 0:
            ch = text[i]
            if in_q:
                if ch == in_q:
                    bs = 0
                    k = i - 1
                    while k >= 0 and text[k] == "\\":
                        bs += 1
                        k -= 1
                    if bs % 2 == 0:
                        in_q = ""
            elif ch in ("'", '"'):
                in_q = ch
            elif ch in "([":
                depth += 1
            elif ch in ")]":
                depth -= 1
                if depth == 0:
                    args.append(text[buf_start:i])
                    break
            elif ch == "," and depth == 1:
                args.append(text[buf_start:i])
                buf_start = i + 1
            i += 1
        inner = text[start:i]
        if prefix == "os.":
            if _OS_WRITE_FLAG_RE.search(inner):
                return True
            continue
        if any(_WRITE_MODE_KW_RE.search(a) for a in args):
            return True
        if prefix == ".":
            if args and _WRITE_MODE_LIT_RE.match(args[0]):
                return True
        elif len(args) >= 2 and _WRITE_MODE_LIT_RE.match(args[1]):
            return True
    return False


def _has_script_write(text: str) -> bool:
    return bool(_SCRIPT_WRITE_API_RE.search(text) or _has_write_open_call(text))


def _is_docs_tool_invocation(exe: str, rest: list[str]) -> bool:
    if exe not in _PY_EXES:
        return False
    idx = 0
    while idx < len(rest):
        tok = rest[idx].strip("\"'")
        low = tok.lower()
        if low in _PY_BOOL_FLAGS:
            idx += 1
            continue
        if any(low.startswith(p) for p in _PY_BAD_PREFIXES):
            return False
        if tok.startswith("-"):
            return False
        return Path(tok).name.lower() == "docs_tool.py"
    return False


def _has_file_redirection(cmd: str) -> bool:
    in_sq = False
    in_dq = False
    n = len(cmd)
    i = 0
    while i < n:
        ch = cmd[i]
        if ch == "'" and not in_dq:
            if in_sq or i == 0 or cmd[i - 1] in " \t=;|&(\n\"":
                in_sq = not in_sq
            i += 1
            continue
        if ch == '"' and not in_sq:
            bs = 0
            k = i - 1
            while k >= 0 and cmd[k] == "\\":
                bs += 1
                k -= 1
            if bs % 2 == 0:
                in_dq = not in_dq
            i += 1
            continue
        if not in_sq and not in_dq and ch == ">":
            if i > 0 and cmd[i - 1] in ("=", "-", "<"):
                i += 1
                continue
            j = i + 1
            if j < n and cmd[j] == ">":
                j += 1
            while j < n and cmd[j] in " \t":
                j += 1
            if j >= n:
                i = j
                continue
            if cmd[j] == "&":
                if j + 1 < n and (cmd[j + 1].isdigit() or cmd[j + 1] == "-"):
                    i = j + 2
                    continue
                return True
            rem = cmd[j:].lstrip("'\"")
            if not _NULL_SINK_RE.match(rem):
                return True
        i += 1
    return False


def _is_download_file_write(exe: str, rest: list[str]) -> bool:
    low_args = [t.strip("\"'").lower() for t in rest]
    if exe in ("wget", "wget.exe"):
        for idx, tok in enumerate(low_args):
            if tok == "--spider" or tok in ("-o-", "--output-document=-"):
                return False
            if tok in ("-o", "--output-document") and idx + 1 < len(low_args) and low_args[idx + 1] == "-":
                return False
        return True
    if exe in ("curl", "curl.exe"):
        for idx, tok in enumerate(low_args):
            if tok in ("-o", "-O", "--output", "--remote-name") or tok.startswith(("-o", "--output=")):
                if tok not in ("-o-", "--output=-"):
                    return True
            if tok.startswith("-") and not tok.startswith("--") and len(tok) > 1 and tok[1:].isalpha():
                raw_tok = rest[idx].strip("\"'")
                if tok[-1] == "o" or "O" in raw_tok:
                    return True
        return False
    # PowerShell iwr / invoke-webrequest / irm / invoke-restmethod
    return any(tok.startswith("-outf") for tok in low_args)


def _unwrap_uv_run(exe: str, rest: list[str]) -> tuple[str, list[str]] | None:
    if exe not in ("uv", "uv.exe"):
        return None
    if not rest or rest[0].strip("\"'").lower() != "run":
        return None
    idx = 1
    while idx < len(rest):
        tok = rest[idx].strip("\"'")
        low = tok.lower()
        if low in _UV_VAL_FLAGS:
            idx += 2
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        return Path(tok).name.lower(), rest[idx + 1 :]
    return None


def _has_shell_file_write(cmds: list[str]) -> bool:
    import pre_tool_guard_hook as ptg

    queue: list[tuple[str, int]] = [(c, 0) for c in cmds]
    seen_cmds: set[str] = set()
    while queue:
        cmd, depth = queue.pop(0)
        if depth > 4 or cmd in seen_cmds:
            continue
        seen_cmds.add(cmd)
        if _has_file_redirection(cmd):
            return True
        if _ENC_PS_RE.search(cmd):
            return True
        if _HEREDOC_EXE_RE.search(cmd) and ("<<" in cmd or "@'" in cmd or '@"' in cmd):
            if _has_script_write(cmd):
                return True
        for exe, rest in hs.iter_unwrapped_commands(cmd):
            uv_inner = _unwrap_uv_run(exe, rest)
            if uv_inner is not None:
                exe, rest = uv_inner
                queue.append((" ".join([exe, *rest]), depth + 1))
            if ptg._is_pytest_invocation(exe, rest) or _is_docs_tool_invocation(exe, rest):
                continue
            if exe in ptg._MUT_EXES or exe in _EXTRA_SHELL_WRITE_EXES:
                return True
            if exe in _DOWNLOAD_WRITE_EXES and _is_download_file_write(exe, rest):
                return True
            if exe in _SHELL_WRAPPER_EXES:
                for j, arg in enumerate(rest):
                    if hs.unwrap_flag_match(exe, arg.strip("\"'").lower()) and j + 1 < len(rest):
                        inner = " ".join(rest[j + 1 :] if exe in hs._MULTI_ARG_SHELLS else [rest[j + 1]]).strip()
                        if len(inner) >= 2 and inner[0] == inner[-1] and inner[0] in ("'", '"'):
                            inner = inner[1:-1]
                        queue.append((inner, depth + 1))
                        break
            if exe in ptg._SCRIPT_EXES or exe in ("powershell", "powershell.exe", "pwsh", "pwsh.exe"):
                if _has_script_write(" ".join(rest)):
                    return True
    return False


def _is_mcp_search_call(payload: dict, tool_low: str) -> bool:
    if tool_low in _SEARCH_TOOL_DIRECT:
        return True
    if tool_low == "call_mcp_tool":
        args = _extract_tool_args(payload)
        srv = str(_arg_ci(args, "ServerName", "server_name", "server") or "").strip().lower()
        tname = str(_arg_ci(args, "ToolName", "tool_name", "tool") or "").strip().lower()
        return srv in _WEB_SERVER_NAMES and tname == "search_website"
    return False


def is_research_tool_call(
    payload: dict,
    tool_low: str,
    has_web_mcp_fn: Callable[[Path], bool],
) -> bool:
    if _is_mcp_search_call(payload, tool_low):
        return True
    if tool_low in _BUILTIN_SEARCH_TOOLS:
        return not has_web_mcp_fn(hs.resolve_cwd(payload))
    return False


def maybe_pre_invocation_message(payload: dict, cwd: Path) -> str | None:
    prompt = hs.extract_last_user_input(payload)
    root_sid = hs.root_session_id(payload)
    conv_id = hs.session_id(payload)
    root, fp = _state_paths(cwd, root_sid)
    if hs.has_symlink_ancestor(fp, stop_at=root):
        return None
    if is_skip_prompt(prompt) or is_meta_reflection_prompt(prompt):
        # Clear any prior conv binding without creating .harness/ on fresh dirs.
        if fp.is_file():
            with hs.file_lock(fp.with_suffix(".lock")):
                if hs.has_symlink_ancestor(fp, stop_at=root):
                    return None
                state = _load_state(fp, cwd, root_sid)
                if conv_id in state["last_conv_prompts"]:
                    state["last_conv_prompts"].pop(conv_id, None)
                    _save_state_unlocked(fp, state, cwd, root_sid)
        return None

    ph = prompt_hash(prompt)
    hs.ledger_dir(cwd)
    with hs.file_lock(fp.with_suffix(".lock")):
        if hs.has_symlink_ancestor(fp, stop_at=root):
            return None
        state = _load_state(fp, cwd, root_sid)
        entry = _entry_for(state, ph)
        dirty = state["last_conv_prompts"].get(conv_id) != ph
        state["last_conv_prompts"][conv_id] = ph
        if _is_unlocked(entry) or entry["injected"]:
            if dirty:
                _save_state_unlocked(fp, state, cwd, root_sid)
            return None
        entry["injected"] = True
        entry["ts"] = time.time()
        state["by_prompt"][ph] = entry
        _save_state_unlocked(fp, state, cwd, root_sid)
        ctx = project_context_snapshot(cwd)
        chunks = [c for c in (ctx, _PRE_INVOCATION_MSG) if c]
        if needs_clarify_prompt(prompt):
            chunks.append(_CLARIFY_MSG)
        return "\n".join(chunks)


def _bind_conv_prompt(cwd: Path, root: Path, fp: Path, root_sid: str, conv_id: str, ph: str) -> None:
    hs.ledger_dir(cwd)
    with hs.file_lock(fp.with_suffix(".lock")):
        if hs.has_symlink_ancestor(fp, stop_at=root):
            return
        state = _load_state(fp, cwd, root_sid)
        if state["last_conv_prompts"].get(conv_id) != ph:
            state["last_conv_prompts"][conv_id] = ph
            if ph not in state["by_prompt"]:
                entry = _entry_for(state, ph)
                entry["ts"] = time.time()
                state["by_prompt"][ph] = entry
            _save_state_unlocked(fp, state, cwd, root_sid)


def _validate_clarify_questions(payload: dict) -> bool:
    args = _extract_tool_args(payload)
    questions = _arg_ci(args, "questions")
    if not isinstance(questions, list) or len(questions) < 2:
        return False
    for q in questions:
        if not isinstance(q, dict):
            return False
        if q.get("is_multi_select") is not True:
            return False
        qtxt = q.get("question")
        opts = q.get("options")
        if not isinstance(qtxt, str) or not qtxt.strip():
            return False
        if not isinstance(opts, list) or not opts:
            return False
        if not all(isinstance(o, str) and o.strip() for o in opts):
            return False
    return True


def check_pre_tool_use(payload: dict, cwd: Path, tool_low: str, cmds: list[str]) -> str | None:
    prompt = hs.extract_last_user_input(payload)
    if is_skip_prompt(prompt):
        return None

    root_sid = hs.root_session_id(payload)
    conv_id = hs.session_id(payload)
    ph = prompt_hash(prompt)
    root, fp = _state_paths(cwd, root_sid)
    if hs.has_symlink_ancestor(fp, stop_at=root):
        return None

    # Bind conv_id -> ph on first search_website call too, so PostToolUse omitting lastUserInput still credits it.
    if _is_mcp_search_call(payload, tool_low) or tool_low in _BUILTIN_SEARCH_TOOLS:
        st_srch = _load_state(fp, cwd, root_sid)
        if _entry_for(st_srch, ph)["search_calls"] >= _MAX_SEARCH_CALLS:
            return _RESEARCH_CAP_MSG
        _bind_conv_prompt(cwd, root, fp, root_sid, conv_id, ph)
        return None

    # Enforce Step 2 (web search) -> Step 3 (multi-select ask_question >=2 Qs) on short/open build prompts.
    if tool_low == "ask_question" and needs_clarify_prompt(prompt):
        st_ask = _load_state(fp, cwd, root_sid)
        en_ask = _entry_for(st_ask, ph)
        if not _is_unlocked(en_ask):
            _bind_conv_prompt(cwd, root, fp, root_sid, conv_id, ph)
            return _CLARIFY_BEFORE_SEARCH_MSG
        if not _validate_clarify_questions(payload):
            return _CLARIFY_ARGS_MSG
        _bind_conv_prompt(cwd, root, fp, root_sid, conv_id, ph)
        return None

    # Adaptive visual budget: only cap image reads when this prompt actually wrote HTML/UI/SVG.
    if tool_low in _IMAGE_READ_TOOLS:
        img_paths = hs.extract_path_strings(payload)
        if any(Path(p).suffix.lower() in _VISUAL_IMG_EXTS for p in img_paths):
            st_img = _load_state(fp, cwd, root_sid)
            en_img = _entry_for(st_img, ph)
            if en_img["visual_dirty"] and en_img["visual_reads"] >= _MAX_VISUAL_READS:
                return _VISUAL_CAP_MSG
        return None

    is_view_editor = tool_low == "str_replace_editor" and any(
        c.strip().lower() in ("view", "view_range") for c in cmds
    )
    is_gated = (
        ((tool_low in hs._MUTATION_TOOLS or tool_low in _EXTRA_MUTATION_TOOLS) and not is_view_editor)
        or (tool_low in _PLAN_GATE_TOOLS)
        or (tool_low in hs._SHELL_TOOLS and _has_shell_file_write(cmds))
    )
    if not is_gated:
        return None

    state = _load_state(fp, cwd, root_sid)
    entry = _entry_for(state, ph)
    if not _is_unlocked(entry):
        if state["last_conv_prompts"].get(conv_id) != ph:
            _bind_conv_prompt(cwd, root, fp, root_sid, conv_id, ph)
            # Re-check under fresh state in case a concurrent search just unlocked it.
            state = _load_state(fp, cwd, root_sid)
            entry = _entry_for(state, ph)
        if not _is_unlocked(entry):
            return _PRE_DENY_MSG
    if needs_clarify_prompt(prompt) and not entry["asked_user"]:
        return _CLARIFY_PRE_DENY_MSG
    return None


def _extract_result_text(payload: dict) -> tuple[bool, bool, str]:
    """Return (has_result_key, is_error_dict, text)."""
    for key in ("result", "toolResult", "output"):
        if key in payload:
            val = payload[key]
            if isinstance(val, dict):
                err_dict = bool(val.get("isError") is True or val.get("error"))
                if str(val.get("status") or "").strip().lower() in ("error", "failed"):
                    err_dict = True
                return True, err_dict, "\n".join(hs.iter_strings(val))
            if isinstance(val, str):
                return True, False, val
            if val is None:
                return True, True, ""
            return True, False, "\n".join(hs.iter_strings(val))
    return False, False, ""


def _is_failed_search(payload: dict) -> bool:
    if payload.get("error") or payload.get("isError") is True:
        return True
    if str(payload.get("status") or "").strip().upper() in ("ERROR", "FAILED"):
        return True
    has_result_key, err_dict, res_txt = _extract_result_text(payload)
    if not has_result_key or err_dict:
        return True
    stripped = res_txt.strip()
    if not stripped or len(stripped) < _MIN_RESULT_CHARS:
        return True
    if (
        re.match(r"^(?:error|failed)\b", stripped, re.IGNORECASE)
        or stripped.startswith("Traceback (most recent call last):")
    ):
        return True
    if not _URL_RE.search(stripped):
        return True
    head = stripped[:250]
    has_valid_hdr = bool(_SEARCH_OK_HDR_RE.match(stripped))
    if has_valid_hdr:
        if _NO_RESULT_RE.search(head) or _HTTP_ERR_RE.search(head):
            return True
        return False
    if _NO_RESULT_RE.search(stripped) or _HTTP_ERR_RE.search(stripped):
        return True
    return False


def record_post_tool_use(payload: dict, cwd: Path) -> None:
    root_sid = hs.root_session_id(payload)
    conv_id = hs.session_id(payload)
    prompt = hs.extract_last_user_input(payload)
    if prompt and is_skip_prompt(prompt):
        return
    root, fp = _state_paths(cwd, root_sid)
    if hs.has_symlink_ancestor(fp, stop_at=root):
        return
    hs.ledger_dir(cwd)
    with hs.file_lock(fp.with_suffix(".lock")):
        if hs.has_symlink_ancestor(fp, stop_at=root):
            return
        state = _load_state(fp, cwd, root_sid)
        ph = prompt_hash(prompt) if prompt else str(state["last_conv_prompts"].get(conv_id) or "")
        if not ph:
            return
        entry = _entry_for(state, ph)
        now = time.time()
        entry["ts"] = now
        state["last_conv_prompts"][conv_id] = ph
        if _is_failed_search(payload):
            entry["failed_attempts"] += 1
            if not entry["researched"] and entry["failed_attempts"] >= _MAX_FAILED_ATTEMPTS:
                entry["bypass_reason"] = "search_unavailable"
        else:
            entry["researched"] = True
            entry["search_calls"] += 1
            state["last_prompt_hash"] = ph
            state["last_researched_ts"] = now
        state["by_prompt"][ph] = entry
        _save_state_unlocked(fp, state, cwd, root_sid)


def peek_stop_gate(payload: dict, cwd: Path) -> tuple[str | None, str]:
    prompt = hs.extract_last_user_input(payload)
    if is_skip_prompt(prompt) or is_meta_reflection_prompt(prompt):
        return None, ""
    root_sid = hs.root_session_id(payload)
    ph = prompt_hash(prompt)
    root, fp = _state_paths(cwd, root_sid)
    if hs.has_symlink_ancestor(fp, stop_at=root):
        return None, ""
    state = _load_state(fp, cwd, root_sid)
    entry = _entry_for(state, ph)
    if _is_unlocked(entry) or entry["stop_nudged"]:
        return None, ""
    return _STOP_NUDGE_MSG, ph


def mark_stop_nudged(payload: dict, cwd: Path, ph: str) -> None:
    if not ph:
        return
    root_sid = hs.root_session_id(payload)
    root, fp = _state_paths(cwd, root_sid)
    if hs.has_symlink_ancestor(fp, stop_at=root):
        return
    hs.ledger_dir(cwd)
    with hs.file_lock(fp.with_suffix(".lock")):
        if hs.has_symlink_ancestor(fp, stop_at=root):
            return
        state = _load_state(fp, cwd, root_sid)
        entry = _entry_for(state, ph)
        entry["stop_nudged"] = True
        entry["ts"] = time.time()
        state["by_prompt"][ph] = entry
        _save_state_unlocked(fp, state, cwd, root_sid)


def record_visual_event(payload: dict, cwd: Path, kind: str) -> None:
    """Track HTML/SVG writes ('dirty') and PNG/JPEG/WEBP inspections ('checked') per (root_sid, prompt_hash)."""
    root_sid = hs.root_session_id(payload)
    conv_id = hs.session_id(payload)
    prompt = hs.extract_last_user_input(payload)
    root, fp = _state_paths(cwd, root_sid)
    if hs.has_symlink_ancestor(fp, stop_at=root):
        return
    hs.ledger_dir(cwd)
    with hs.file_lock(fp.with_suffix(".lock")):
        if hs.has_symlink_ancestor(fp, stop_at=root):
            return
        state = _load_state(fp, cwd, root_sid)
        ph = prompt_hash(prompt) if prompt else str(state["last_conv_prompts"].get(conv_id) or "")
        if not ph:
            return
        entry = _entry_for(state, ph)
        entry["ts"] = time.time()
        state["last_conv_prompts"][conv_id] = ph
        if kind == "dirty":
            entry["visual_dirty"] = True
            entry["visual_checked"] = False
        elif kind == "checked":
            entry["visual_checked"] = True
            entry["visual_reads"] += 1
        state["by_prompt"][ph] = entry
        _save_state_unlocked(fp, state, cwd, root_sid)


def peek_visual_gate(payload: dict, cwd: Path) -> tuple[str | None, str]:
    prompt = hs.extract_last_user_input(payload)
    if not prompt:
        return None, ""
    root_sid = hs.root_session_id(payload)
    ph = prompt_hash(prompt)
    root, fp = _state_paths(cwd, root_sid)
    if hs.has_symlink_ancestor(fp, stop_at=root) or not fp.is_file():
        return None, ""
    state = _load_state(fp, cwd, root_sid)
    entry = _entry_for(state, ph)
    if entry["visual_dirty"] and not entry["visual_checked"] and not entry["visual_nudged"]:
        return _VISUAL_STOP_MSG, ph
    return None, ""


def record_ask_question(payload: dict, cwd: Path) -> None:
    """Record that multi-select clarifying questions succeeded for this prompt."""
    root_sid = hs.root_session_id(payload)
    conv_id = hs.session_id(payload)
    prompt = hs.extract_last_user_input(payload)
    if prompt and is_skip_prompt(prompt):
        return
    if payload.get("error") or payload.get("isError") is True:
        return
    if str(payload.get("status") or "").strip().upper() in ("ERROR", "FAILED"):
        return
    for rkey in ("result", "toolResult", "output"):
        rval = payload.get(rkey)
        if isinstance(rval, dict) and (
            rval.get("isError") is True
            or rval.get("error")
            or str(rval.get("status") or "").strip().lower() in ("error", "failed")
        ):
            return
    root, fp = _state_paths(cwd, root_sid)
    if hs.has_symlink_ancestor(fp, stop_at=root):
        return
    hs.ledger_dir(cwd)
    with hs.file_lock(fp.with_suffix(".lock")):
        if hs.has_symlink_ancestor(fp, stop_at=root):
            return
        state = _load_state(fp, cwd, root_sid)
        ph = prompt_hash(prompt) if prompt else str(state["last_conv_prompts"].get(conv_id) or "")
        if not ph:
            return
        entry = _entry_for(state, ph)
        entry["asked_user"] = True
        entry["ts"] = time.time()
        state["last_conv_prompts"][conv_id] = ph
        state["by_prompt"][ph] = entry
        _save_state_unlocked(fp, state, cwd, root_sid)


def mark_visual_nudged(payload: dict, cwd: Path, ph: str) -> None:
    if not ph:
        return
    root_sid = hs.root_session_id(payload)
    root, fp = _state_paths(cwd, root_sid)
    if hs.has_symlink_ancestor(fp, stop_at=root):
        return
    hs.ledger_dir(cwd)
    with hs.file_lock(fp.with_suffix(".lock")):
        if hs.has_symlink_ancestor(fp, stop_at=root):
            return
        state = _load_state(fp, cwd, root_sid)
        entry = _entry_for(state, ph)
        entry["visual_nudged"] = True
        entry["ts"] = time.time()
        state["by_prompt"][ph] = entry
        _save_state_unlocked(fp, state, cwd, root_sid)
