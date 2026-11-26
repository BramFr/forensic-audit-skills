#!/usr/bin/env python3
"""Cross-platform lifecycle hook wrapper for 3-harness hooks (Antigravity, Copilot, and Claude Code)."""
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import sys


def _resolve_docs_tool() -> Path | None:
    cands = [
        Path(__file__).resolve().parent.parent / "skills" / "docs-first-planner" / "scripts" / "docs_tool.py",
        Path.home() / ".gemini" / "config" / "skills" / "docs-first-planner" / "scripts" / "docs_tool.py",
    ]
    return next((p for p in cands if p.is_file()), None)


def _is_copilot_session(raw_stdin: str, argv: list[str]) -> bool:
    if "--copilot" in argv:
        return True
    if "--antigravity" in argv or "--claude" in argv:
        return False
    try:
        data = json.loads(raw_stdin)
    except Exception:
        return False
    return isinstance(data, dict) and str(data.get("hookEventName") or "") == "sessionStart"


def _is_claude_session(argv: list[str]) -> bool:
    if "--antigravity" in argv or "--copilot" in argv:
        return False
    return "--claude" in argv or bool(os.environ.get("CLAUDE_PROJECT_DIR") or os.environ.get("CLAUDE_CODE"))


def main() -> None:
    try:
        raw_stdin = sys.stdin.read()
    except Exception:
        raw_stdin = ""
    tool = _resolve_docs_tool()
    if tool is None:
        print("{}")
        return
    argv = sys.argv[1:]
    is_copilot = _is_copilot_session(raw_stdin, argv)
    is_claude = not is_copilot and _is_claude_session(argv)
    forwarded_stdin = raw_stdin
    try:
        parsed_in = json.loads(raw_stdin) if raw_stdin.strip() else None
    except Exception:
        parsed_in = None
    if isinstance(parsed_in, dict) and (is_copilot or is_claude or any(k in parsed_in for k in ("sessionId", "session_id", "initialPrompt", "initial_prompt"))):
        norm = dict(parsed_in)
        sid = norm.get("sessionId") or norm.get("session_id")
        if "conversationId" not in norm and sid:
            norm["conversationId"] = sid
        init_p = norm.get("initialPrompt") if norm.get("initialPrompt") is not None else norm.get("initial_prompt")
        if "lastUserInput" not in norm and init_p is not None:
            norm["lastUserInput"] = init_p
        forwarded_stdin = json.dumps(norm, ensure_ascii=False)
    orig_stdin, orig_argv = sys.stdin, sys.argv
    buf = io.StringIO()
    try:
        sys.stdin = io.StringIO(forwarded_stdin)
        sys.argv = [str(tool), "brief", "--hook"]
        with contextlib.redirect_stdout(buf):
            runpy.run_path(str(tool), run_name="__main__")
    except Exception as exc:
        print(f"[WARN] hook wrapper error: {exc}", file=sys.stderr)
        print("{}")
        return
    finally:
        sys.stdin, sys.argv = orig_stdin, orig_argv

    out_txt = buf.getvalue().strip()
    if not out_txt:
        print("{}")
        return
    if not is_copilot and not is_claude:
        print(out_txt)
        return
    try:
        parsed = json.loads(out_txt)
    except Exception:
        print("{}")
        return
    steps = parsed.get("injectSteps") if isinstance(parsed, dict) else None
    if not isinstance(steps, list) or not steps:
        print("{}")
        return
    msgs: list[str] = []
    for st in steps:
        if not isinstance(st, dict):
            continue
        sm = st.get("systemMessage")
        if isinstance(sm, dict) and sm.get("systemMessage"):
            msgs.append(str(sm["systemMessage"]))
        elif isinstance(sm, str) and sm:
            msgs.append(sm)
        elif st.get("userMessage"):
            msgs.append(str(st["userMessage"]))
    if not msgs:
        print("{}")
        return
    context = "\n".join(msgs)
    if is_claude:
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": context,
            }
        }, ensure_ascii=False))
        return
    print(json.dumps({"additionalContext": context}, ensure_ascii=False))


if __name__ == "__main__":
    main()
