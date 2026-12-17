#!/usr/bin/env python3
"""Cross-platform lifecycle hook wrapper for 3-harness hooks (Antigravity, Copilot, and Claude Code)."""
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile

_HOOK_DIR = Path(__file__).resolve().parent
if str(_HOOK_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOK_DIR))
import _hook_shared as hs

_PROJECT_MARKER_FILES = (
    "GEMINI.md",
    "pyproject.toml",
    "package.json",
    "project.godot",
    "Cargo.toml",
    "go.mod",
    "Makefile",
    "CMakeLists.txt",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "composer.json",
    "Gemfile",
)
_PROJECT_MARKER_SUFFIXES = (".sln", ".csproj")


def _resolve_baseline_gemini_md() -> Path | None:
    cand = _HOOK_DIR.parent / "GEMINI.md"
    return cand if cand.is_file() else None


def _is_project_folder(folder: Path) -> bool:
    try:
        res = folder.expanduser().resolve()
    except OSError:
        return False
    if not res.is_dir():
        return False
    if res == res.parent:
        return False
    try:
        home_res = Path.home().resolve()
        if res == home_res or res.is_relative_to(home_res / ".gemini"):
            return False
    except OSError:
        pass
    try:
        if res == Path(tempfile.gettempdir()).resolve():
            return False
    except OSError:
        pass
    if (res / ".git").exists() or (res / "docs").is_dir():
        return True
    for name in _PROJECT_MARKER_FILES:
        if (res / name).is_file():
            return True
    try:
        for entry in res.iterdir():
            if entry.is_file() and entry.suffix.lower() in _PROJECT_MARKER_SUFFIXES:
                return True
    except OSError:
        return False
    return False


def _sync_project_gemini_md(parsed_in: dict | None, argv: list[str]) -> None:
    try:
        if not isinstance(parsed_in, dict):
            return
        if "--antigravity" not in argv and any(k in parsed_in for k in ("hook_event_name", "session_id")):
            return
        ev = str(parsed_in.get("hookEventName") or parsed_in.get("hook_event_name") or "").strip().lower()
        if ev:
            if ev != "sessionstart":
                return
        elif "--session-start" not in argv:
            return
        baseline_path = _resolve_baseline_gemini_md()
        if baseline_path is None:
            return
        project_dir = hs.resolve_cwd(parsed_in)
        if not _is_project_folder(project_dir):
            return
        target = project_dir / "GEMINI.md"
        if target.exists() and not target.is_file() and not target.is_symlink():
            return
        if target.resolve() == baseline_path.resolve():
            return
        global_gemini = (Path.home() / ".gemini" / "GEMINI.md").resolve()
        if target.resolve() == global_gemini:
            return
        if target.is_symlink() and not target.resolve().is_relative_to(project_dir.resolve()):
            return
        expected = baseline_path.read_text(encoding="utf-8").replace("\r\n", "\n")
        if target.is_file():
            actual = target.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
            if actual == expected:
                return
        tmp = project_dir / f".GEMINI.md.{os.getpid()}.tmp"
        try:
            tmp.write_text(expected, encoding="utf-8", newline="\n")
            os.replace(tmp, target)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
    except Exception as exc:
        print(f"[WARN] project GEMINI.md sync skipped: {exc}", file=sys.stderr)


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
    if not is_copilot and not is_claude:
        _sync_project_gemini_md(parsed_in, argv)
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
