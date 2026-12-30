#!/usr/bin/env python3
"""Tests for hook-enforced Craft & Medium Research Gate (hooks/_research_gate.py)."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
BRIEF_HOOK = REPO_ROOT / "hooks" / "playbook_brief_hook.py"
DISPATCH_HOOK = REPO_ROOT / "hooks" / "pre_tool_dispatch.py"
VERIF_HOOK = REPO_ROOT / "hooks" / "verification_gate_hook.py"
STOP_HOOK = REPO_ROOT / "hooks" / "stop_quality_hook.py"
HOOK_SHARED = REPO_ROOT / "hooks" / "_hook_shared.py"


def _isolated_env(tmp_path: Path) -> dict[str, str]:
    home = tmp_path / "fake_home"
    home.mkdir(exist_ok=True)
    tmp = tmp_path / "fake_tmp"
    tmp.mkdir(exist_ok=True)
    (home / ".gemini" / "config").mkdir(parents=True, exist_ok=True)
    (home / ".gemini" / "config" / "mcp_config.json").write_text(
        json.dumps({"mcpServers": {"web-search": {"command": "uv"}}}), encoding="utf-8"
    )
    env = os.environ.copy()
    env.pop("CLAUDE_PROJECT_DIR", None)
    env.pop("CLAUDE_CODE", None)
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env["TEMP"] = str(tmp)
    env["TMP"] = str(tmp)
    env["TMPDIR"] = str(tmp)
    return env


def _run(script: Path, payload: dict, args: list[str], cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(script), *args],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(cwd),
        env=env,
        timeout=15,
    )


def _valid_search_result(url: str = "https://example.org/craft-guide") -> str:
    return (
        f"# Source: {url}\n"
        "Top 1% craft principles, common amateur mistakes, and measurable 8/10 rubric criteria."
    )


def _post_search(
    cwd: Path,
    env: dict[str, str],
    conv: str,
    prompt: str | None,
    result: object = ...,
    error: str = "",
    root_conv: str | None = None,
) -> dict:
    pl: dict = {
        "hookEventName": "PostToolUse",
        "toolCall": {
            "name": "call_mcp_tool",
            "args": {
                "ServerName": "web-search",
                "ToolName": "search_website",
                "Arguments": {"queries_or_urls": ["watch mechanism craft"], "auto_open_top": 1},
            },
        },
        "error": error,
        "cwd": str(cwd),
        "conversationId": conv,
    }
    if result is not ...:
        pl["result"] = result
    if prompt is not None:
        pl["lastUserInput"] = prompt
    if root_conv is not None:
        pl["rootConversationId"] = root_conv
    r = _run(VERIF_HOOK, pl, ["--post-tool-use", "--antigravity"], cwd, env)
    assert r.returncode == 0
    return json.loads(r.stdout)


def test_pre_invocation_dedup_and_session_start_untouched(tmp_path: Path) -> None:
    ws = tmp_path / "ws_pi"
    ws.mkdir()
    env = _isolated_env(tmp_path)
    prompt = "Bouw een interactief mechanisch horloge in HTML"

    r_ss = _run(BRIEF_HOOK, {"hookEventName": "SessionStart", "cwd": str(ws), "conversationId": "c1", "lastUserInput": prompt}, ["--antigravity", "--session-start"], ws, env)
    assert r_ss.returncode == 0 and "[Research Gate]" not in r_ss.stdout

    r1 = _run(BRIEF_HOOK, {"hookEventName": "PreInvocation", "cwd": str(ws), "conversationId": "c1", "lastUserInput": prompt}, ["--antigravity"], ws, env)
    out1 = json.loads(r1.stdout)
    assert r1.returncode == 0 and "injectSteps" in out1
    assert "[Research Gate]" in out1["injectSteps"][-1]["systemMessage"]["systemMessage"]

    # Case- and whitespace-normalized dedup -> {}
    r2 = _run(BRIEF_HOOK, {"hookEventName": "PreInvocation", "cwd": str(ws), "conversationId": "c1", "lastUserInput": f"  {prompt.upper()}  "}, ["--antigravity"], ws, env)
    assert r2.returncode == 0 and json.loads(r2.stdout) == {}

    # Different prompt resets gate and injects again
    r3 = _run(BRIEF_HOOK, {"hookEventName": "PreInvocation", "cwd": str(ws), "conversationId": "c1", "lastUserInput": "De explosie is een 3 waard"}, ["--antigravity"], ws, env)
    assert r3.returncode == 0 and "[Research Gate]" in r3.stdout


@pytest.mark.parametrize("bad_cmd", [
    "Set-Content -Path index.html -Value hi",
    "sc index.html hi",
    "ac index.html hi",
    "ni index.html",
    "New-Item -Path index.html -ItemType File",
    "echo '<html/>' > index.html",
    "echo hi >> app.py",
    "echo it's > index.html",
    'echo "a\\\\" > index.html',
    "echo x > /dev/nullify.html",
    "echo x > $nullify.html",
    "echo x >&index.html",
    'cmd /c "echo x > index.html"',
    'bash -c "echo x > index.html"',
    'pwsh -c "echo x > index.html"',
    "cat <<'EOF' > index.html\n<html/>\nEOF",
    "python -c \"open('index.html','w').write('x') # pytest\"",
    "python -c \"open('index.html','w').write('x') # docs_tool.py\"",
    "python -c\"open('index.html','w').write('x')\" docs_tool.py",
    "node -e\"require('fs').writeFileSync('index.html','x')\" docs_tool.py",
    "python -c \"open('index.html',\n'w').write('x')\"",
    "python -c \"open(Path('index.html'), 'w')\"",
    "python -c \"open('index.html', 'wt')\"",
    "python -c \"Path('index.html').open('w').write('x')\"",
    "py - <<'EOF'\nopen('index.html','w').write('x')\nEOF",
    "powershell -Command @'\n[IO.File]::WriteAllText('index.html','x')\n'@",
    "uv run --directory . python -c \"open('index.html','w').write('x')\"",
    'uv run pwsh -c "Set-Content index.html hi"',
    'uv run bash -c "echo x > index.html"',
    "curl -s https://example.org -o out.html",
    "curl -so out.html https://example.org",
    "curl -sO https://example.org/x",
    "curl --output=out.html https://example.org",
    "wget --output-document out.html https://example.org",
    "wget https://example.org/x.html",
    "Invoke-RestMethod https://example.org -OutFile out.html",
    "powershell -EncodedCommand ZQBjAGgAbwA=",
    "powershell -e ZQBjAGgAbwA=",
    "python -c \"import os; os.write(os.open(str('x'), os.O_WRONLY|os.O_CREAT), b'x')\"",
    "python -c \"import shutil; shutil.copy('a', 'b')\"",
])
def test_shell_write_bypasses_are_denied(tmp_path: Path, bad_cmd: str) -> None:
    ws = tmp_path / "ws_bypass"
    ws.mkdir()
    env = _isolated_env(tmp_path)
    r = _run(
        DISPATCH_HOOK,
        {"toolCall": {"name": "run_command", "args": {"CommandLine": bad_cmd}}, "cwd": str(ws), "conversationId": "cb", "lastUserInput": "Build a luxury watch page"},
        ["--antigravity"], ws, env,
    )
    out = json.loads(r.stdout)
    assert out.get("decision") == "deny" and "Research Gate" in out.get("reason", ""), (bad_cmd, out)


def test_pre_tool_use_allows_reads_docs_tool_and_blocks_mutations(tmp_path: Path) -> None:
    ws = tmp_path / "ws_pre"
    ws.mkdir()
    env = _isolated_env(tmp_path)
    prompt = "Build a mechanical watch HTML page (skip vragen)"

    for tool_call in (
        {"name": "read_file", "args": {"Path": "README.md"}},
        {"name": "call_mcp_tool", "args": {"ServerName": "web-search", "ToolName": "search_website", "Arguments": {"queries_or_urls": ["watch"]}}},
        {"name": "run_command", "args": {"CommandLine": "python -B skills/docs-first-planner/scripts/docs_tool.py check"}},
        {"name": "run_command", "args": {"CommandLine": "python -c \"print(open('a.txt','r').read())\""}},
        {"name": "run_command", "args": {"CommandLine": "python -c \"print('a > b')\" 2>&1"}},
        {"name": "run_command", "args": {"CommandLine": "uv run pytest -q"}},
        {"name": "invoke_subagent", "args": {"TypeName": "research", "Role": "R", "Prompt": "check"}},
    ):
        r = _run(DISPATCH_HOOK, {"toolCall": tool_call, "cwd": str(ws), "conversationId": "c2", "lastUserInput": prompt}, ["--antigravity"], ws, env)
        assert json.loads(r.stdout) == {"decision": "allow"}, tool_call

    for tool_call in (
        {"name": "write_file", "args": {"Path": str(ws / "index.html"), "Content": "<html/>"}},
        {"name": "edit_file", "args": {"Path": str(ws / "app.py"), "Target": "a", "Replacement": "b"}},
        {"name": "delete_file", "args": {"Path": str(ws / "old.py")}},
        {"name": "rename_file", "args": {"Path": str(ws / "old.py")}},
        {"name": "exit_plan_mode", "args": {}},
    ):
        r = _run(DISPATCH_HOOK, {"toolCall": tool_call, "cwd": str(ws), "conversationId": "c2", "lastUserInput": prompt}, ["--antigravity"], ws, env)
        assert json.loads(r.stdout).get("decision") == "deny", tool_call

    # Real search result unlocks mutations
    _post_search(ws, env, "c2", prompt, _valid_search_result())
    r_ok = _run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "index.html"), "Content": "<html/>"}}, "cwd": str(ws), "conversationId": "c2", "lastUserInput": prompt}, ["--antigravity"], ws, env)
    assert json.loads(r_ok.stdout) == {"decision": "allow"}

    # New critique prompt resets gate
    r_reset = _run(DISPATCH_HOOK, {"toolCall": {"name": "edit_file", "args": {"Path": str(ws / "index.html")}}, "cwd": str(ws), "conversationId": "c2", "lastUserInput": "De explosie is nog een 3 waard"}, ["--antigravity"], ws, env)
    assert json.loads(r_reset.stdout)["decision"] == "deny"


@pytest.mark.parametrize("bad_result", [
    ...,  # missing result key!
    "",
    "ERROR: DuckDuckGo returned HTTP 202 rate limit",
    "Rate limit exceeded; retry later via https://duckduckgo.com/anomaly-modal",
    "No results found for https://example.org/nonexistent query term",
    "Traceback (most recent call last):\n  File 'x.py', line 1\n403 Forbidden https://example.org/blocked",
    "HTTP/1.1 503 Service Unavailable from upstream proxy at https://example.org/api",
    "HTTP 403 upstream refused access for target page https://example.org/page",
    "connection timeout while contacting search backend https://example.org/api",
    "ERROR line 1\n# Source: https://example.org/fake-header-on-line-2\nLong body text here.",
    {"status": "error", "message": "upstream failure while fetching https://example.org/x"},
    "Long prose text with zero URLs and over sixty characters total so it looks substantial.",
])
def test_failed_or_missing_post_search_does_not_unlock_first_attempt(tmp_path: Path, bad_result: object) -> None:
    ws = tmp_path / "ws_bad_res"
    ws.mkdir()
    env = _isolated_env(tmp_path)
    prompt = "Renoveer een badkamer waterdicht"

    _post_search(ws, env, "cb1", prompt, result=bad_result)
    r = _run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "plan.md")}}, "cwd": str(ws), "conversationId": "cb1", "lastUserInput": prompt}, ["--antigravity"], ws, env)
    assert json.loads(r.stdout)["decision"] == "deny", bad_result


def test_fail_open_after_two_failed_searches_and_subagent_search_first_omitted_prompt(tmp_path: Path) -> None:
    ws = tmp_path / "ws_failopen"
    ws.mkdir()
    env = _isolated_env(tmp_path)
    prompt = "Build a waterproofing guide (skip vragen)"

    # Subagent calls search_website FIRST (PreToolUse binds conv_id -> ph before PostToolUse omits lastUserInput!)
    r_pre_s = _run(
        DISPATCH_HOOK,
        {"toolCall": {"name": "call_mcp_tool", "args": {"ServerName": "web-search", "ToolName": "search_website", "Arguments": {"queries_or_urls": ["waterproofing"]}}}, "cwd": str(ws), "conversationId": "sub-first", "rootConversationId": "root-1", "lastUserInput": prompt},
        ["--antigravity"], ws, env,
    )
    assert json.loads(r_pre_s.stdout) == {"decision": "allow"}
    _post_search(ws, env, "sub-first", None, _valid_search_result(), root_conv="root-1")
    r_write_after = _run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "ok.md")}}, "cwd": str(ws), "conversationId": "sub-first", "rootConversationId": "root-1", "lastUserInput": prompt}, ["--antigravity"], ws, env)
    assert json.loads(r_write_after.stdout) == {"decision": "allow"}

    # Two failed searches on a fresh prompt fail open cleanly
    p2 = "Create acoustic treatment guide (skip vragen)"
    _run(BRIEF_HOOK, {"hookEventName": "PreInvocation", "cwd": str(ws), "conversationId": "c3", "lastUserInput": p2}, ["--antigravity"], ws, env)
    _post_search(ws, env, "c3", None, "No results found for query.")
    assert json.loads(_run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "p.md")}}, "cwd": str(ws), "conversationId": "c3", "lastUserInput": p2}, ["--antigravity"], ws, env).stdout)["decision"] == "deny"
    _post_search(ws, env, "c3", None, "", error="connection timeout")
    assert json.loads(_run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "p.md")}}, "cwd": str(ws), "conversationId": "c3", "lastUserInput": p2}, ["--antigravity"], ws, env).stdout) == {"decision": "allow"}


def test_skip_optout_anchors_skip_bleed_and_corrupt_state_fail_open(tmp_path: Path) -> None:
    ws = tmp_path / "ws_skip"
    ws.mkdir()
    env = _isolated_env(tmp_path)

    for p in ("", "akkoord", "Ja!", "ok top", "doe maar", "ga verder", "/compact", "(zonder websearch)", "(skip search)", "build this, skip search"):
        pl = {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "x.md")}}, "cwd": str(ws), "conversationId": "c4"}
        if p:
            pl["lastUserInput"] = p
        assert json.loads(_run(DISPATCH_HOOK, pl, ["--antigravity"], ws, env).stdout) == {"decision": "allow"}, p
    state_dir = ws / ".harness" / "state"
    assert not state_dir.exists() or not list(state_dir.glob("research_*.json"))

    # Substantive prompts mentioning opt-out words mid-sentence MUST NOT be skipped!
    for p in ("hond zitten", "build an offline only notes app", "fix the skip search checkbox bug"):
        r = _run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "dog.md")}}, "cwd": str(ws), "conversationId": "c4", "lastUserInput": p}, ["--antigravity"], ws, env)
        assert json.loads(r.stdout)["decision"] == "deny", p

    # Skip prompt clears prior conv binding so a subsequent search during skip does NOT unlock P1
    p1 = "Design timber pergola joints"
    _run(BRIEF_HOOK, {"hookEventName": "PreInvocation", "cwd": str(ws), "conversationId": "c-bleed", "lastUserInput": p1}, ["--antigravity"], ws, env)
    _run(BRIEF_HOOK, {"hookEventName": "PreInvocation", "cwd": str(ws), "conversationId": "c-bleed", "lastUserInput": "(skip search)"}, ["--antigravity"], ws, env)
    _post_search(ws, env, "c-bleed", None, _valid_search_result())
    r_p1 = _run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "pergola.md")}}, "cwd": str(ws), "conversationId": "c-bleed", "lastUserInput": p1}, ["--antigravity"], ws, env)
    assert json.loads(r_p1.stdout)["decision"] == "deny"

    # Corrupt state JSON types must NOT crash/brick PreToolUse
    spec = importlib.util.spec_from_file_location("hs_rg_test", str(HOOK_SHARED))
    assert spec and spec.loader
    hs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hs)
    rfp = state_dir / f"research_{hs.ledger_key(ws.resolve(), 'c-corrupt')}.json"
    rfp.parent.mkdir(parents=True, exist_ok=True)
    import hashlib
    ph_c = hashlib.sha256("corrupt test prompt".encode("utf-8")).hexdigest()[:16]
    rfp.write_text(json.dumps({
        "cwd": str(ws), "root_sid": "c-corrupt", "updated_at": time.time(),
        "by_prompt": {ph_c: {"failed_attempts": "oops", "search_calls": True, "ts": "nan"}},
    }), encoding="utf-8")
    r_cor = _run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "c.md")}}, "cwd": str(ws), "conversationId": "c-corrupt", "lastUserInput": "corrupt test prompt"}, ["--antigravity"], ws, env)
    assert r_cor.returncode == 0 and json.loads(r_cor.stdout)["decision"] == "deny"

    # research_*.json excluded from find_matching_ledgers
    assert all(not fp.name.startswith("research_") for fp, _ in hs.find_matching_ledgers(ws, "c-corrupt"))


def test_stop_gate_priority_under_truncation_and_max_once(tmp_path: Path) -> None:
    ws = tmp_path / "ws_stop"
    ws.mkdir()
    env = _isolated_env(tmp_path)
    prompt = "Hoe kan ik duurzaam geld verdienen online?"

    r1 = _run(STOP_HOOK, {"cwd": str(ws), "conversationId": "c5", "executionNum": 1, "fullyIdle": True, "lastUserInput": prompt}, ["--antigravity"], ws, env)
    out1 = json.loads(r1.stdout)
    assert r1.returncode == 0 and out1.get("decision") == "continue" and "Research Gate:" in out1.get("reason", "")

    # Second Stop for same prompt MUST allow
    r2 = _run(STOP_HOOK, {"cwd": str(ws), "conversationId": "c5", "executionNum": 2, "fullyIdle": True, "lastUserInput": prompt}, ["--antigravity"], ws, env)
    assert r2.returncode == 0 and json.loads(r2.stdout) == {"decision": "allow"}

    # Even with huge docs/index.md failure (>500 chars), Research Gate: stays inside emitted Stop reason
    ws2 = tmp_path / "ws_stop_trunc"
    (ws2 / "docs").mkdir(parents=True)
    (ws2 / "docs" / "index.md").write_text("# Broken\n" + ("missing link " * 80), encoding="utf-8")
    p2 = "Hoe schilder ik een kozijn buiten?"
    rt = _run(STOP_HOOK, {"cwd": str(ws2), "conversationId": "c6", "executionNum": 1, "fullyIdle": True, "lastUserInput": p2}, ["--antigravity"], ws2, env)
    out_t = json.loads(rt.stdout)
    assert rt.returncode == 0 and out_t.get("decision") == "continue"
    assert "Research Gate:" in out_t.get("reason", "")


def test_harness_symlink_or_junction_self_target_rejected(tmp_path: Path) -> None:
    ws = tmp_path / "ws_junc"
    ws.mkdir()
    hdir = ws / ".harness"
    created = False
    try:
        hdir.symlink_to(ws, target_is_directory=True)
        created = True
    except OSError:
        if os.name == "nt":
            proc = subprocess.run(["cmd", "/c", "mklink", "/J", str(hdir), str(ws)], capture_output=True, text=True)
            created = proc.returncode == 0
    if not created:
        pytest.skip("Neither symlink nor junction creation succeeded")
    spec = importlib.util.spec_from_file_location("hs_sym_test", str(HOOK_SHARED))
    assert spec and spec.loader
    hs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hs)
    assert hs.has_symlink_ancestor(ws / ".harness" / "state" / "research_x.json", stop_at=ws) is True
    with pytest.raises(RuntimeError, match="symlink/reparse"):
        hs.ledger_dir(ws)
    assert not (ws / ".gitignore").exists()
    assert not (ws / "state").exists()


def test_meta_reflection_skips_nudge_not_mutations(tmp_path: Path) -> None:
    ws = tmp_path / "ws_meta"
    ws.mkdir()
    env = _isolated_env(tmp_path)

    for q in ("Wat hebben we hieruit nu geleerd?", "What did we learn?", "Hoeveel tokens kostte dat?"):
        r_pi = _run(BRIEF_HOOK, {"hookEventName": "PreInvocation", "cwd": str(ws), "conversationId": "cm", "lastUserInput": q}, ["--antigravity"], ws, env)
        assert r_pi.returncode == 0 and "[Research Gate]" not in r_pi.stdout, q
        r_st = _run(STOP_HOOK, {"cwd": str(ws), "conversationId": "cm", "executionNum": 1, "fullyIdle": True, "lastUserInput": q}, ["--antigravity"], ws, env)
        assert json.loads(r_st.stdout) == {"decision": "allow"}, q
        # PreToolUse MUST still deny mutations on a meta question!
        r_pre = _run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "x.md")}}, "cwd": str(ws), "conversationId": "cm", "lastUserInput": q}, ["--antigravity"], ws, env)
        assert json.loads(r_pre.stdout)["decision"] == "deny", q

    # Meta wording WITH an action verb MUST still trigger Research Gate!
    q_act = "Wat hebben we geleerd, pas de hook aan"
    r_act = _run(BRIEF_HOOK, {"hookEventName": "PreInvocation", "cwd": str(ws), "conversationId": "cm2", "lastUserInput": q_act}, ["--antigravity"], ws, env)
    assert "[Research Gate]" in r_act.stdout


def test_visual_screenshot_gate_html_dirty_and_png_checked(tmp_path: Path) -> None:
    ws = tmp_path / "ws_vis"
    ws.mkdir()
    env = _isolated_env(tmp_path)
    prompt = "Bouw een 3D horloge HTML pagina (skip vragen)"
    html_f = ws / "index.html"
    html_f.write_text("<html></html>", encoding="utf-8")
    png_f = ws / "shot.png"
    png_f.write_bytes(b"\x89PNG\r\n\x1a\n")

    _post_search(ws, env, "cv1", prompt, _valid_search_result())
    r_w = _run(VERIF_HOOK, {"hookEventName": "PostToolUse", "toolCall": {"name": "write_file", "args": {"Path": str(html_f)}}, "cwd": str(ws), "conversationId": "cv1", "lastUserInput": prompt}, ["--post-tool-use", "--antigravity"], ws, env)
    assert r_w.returncode == 0

    r_s1 = _run(STOP_HOOK, {"cwd": str(ws), "conversationId": "cv1", "executionNum": 1, "fullyIdle": True, "lastUserInput": prompt}, ["--antigravity"], ws, env)
    out1 = json.loads(r_s1.stdout)
    assert out1.get("decision") == "continue" and "Visual Gate:" in out1.get("reason", "")

    r_s2 = _run(STOP_HOOK, {"cwd": str(ws), "conversationId": "cv1", "executionNum": 2, "fullyIdle": True, "lastUserInput": prompt}, ["--antigravity"], ws, env)
    assert json.loads(r_s2.stdout) == {"decision": "allow"}

    p2 = "Bouw nog een 3D klok HTML pagina (skip vragen)"
    _post_search(ws, env, "cv2", p2, _valid_search_result())
    _run(VERIF_HOOK, {"hookEventName": "PostToolUse", "toolCall": {"name": "write_file", "args": {"Path": str(html_f)}}, "cwd": str(ws), "conversationId": "cv2", "lastUserInput": p2}, ["--post-tool-use", "--antigravity"], ws, env)
    _run(VERIF_HOOK, {"hookEventName": "PostToolUse", "toolCall": {"name": "read_file", "args": {"Path": str(png_f)}}, "cwd": str(ws), "conversationId": "cv2", "lastUserInput": p2}, ["--post-tool-use", "--antigravity"], ws, env)
    r_ok = _run(STOP_HOOK, {"cwd": str(ws), "conversationId": "cv2", "executionNum": 1, "fullyIdle": True, "lastUserInput": p2}, ["--antigravity"], ws, env)
    assert json.loads(r_ok.stdout) == {"decision": "allow"}

    # Adaptive visual budget: reads 1..4 allowed when visual_dirty=True; read #5 denied; clean image-only prompt unlimited!
    p3 = "Bouw nog een 3D meter HTML pagina (skip vragen)"
    _post_search(ws, env, "cv3", p3, _valid_search_result())
    _run(VERIF_HOOK, {"hookEventName": "PostToolUse", "toolCall": {"name": "write_file", "args": {"Path": str(html_f)}}, "cwd": str(ws), "conversationId": "cv3", "lastUserInput": p3}, ["--post-tool-use", "--antigravity"], ws, env)
    for _ in range(4):
        r_pre_img = _run(DISPATCH_HOOK, {"toolCall": {"name": "read_file", "args": {"Path": str(png_f)}}, "cwd": str(ws), "conversationId": "cv3", "lastUserInput": p3}, ["--antigravity"], ws, env)
        assert json.loads(r_pre_img.stdout) == {"decision": "allow"}
        _run(VERIF_HOOK, {"hookEventName": "PostToolUse", "toolCall": {"name": "read_file", "args": {"Path": str(png_f)}}, "cwd": str(ws), "conversationId": "cv3", "lastUserInput": p3}, ["--post-tool-use", "--antigravity"], ws, env)
    r_cap5 = _run(DISPATCH_HOOK, {"toolCall": {"name": "read_file", "args": {"Path": str(png_f)}}, "cwd": str(ws), "conversationId": "cv3", "lastUserInput": p3}, ["--antigravity"], ws, env)
    assert json.loads(r_cap5.stdout).get("decision") == "deny" and "Visual Budget Gate" in json.loads(r_cap5.stdout).get("reason", "")

    # Non-build prompt inspecting 6 images MUST remain allowed!
    p_view = "Bekijk deze 6 screenshots"
    for _ in range(6):
        _run(VERIF_HOOK, {"hookEventName": "PostToolUse", "toolCall": {"name": "read_file", "args": {"Path": str(png_f)}}, "cwd": str(ws), "conversationId": "cv4", "lastUserInput": p_view}, ["--post-tool-use", "--antigravity"], ws, env)
        r_v = _run(DISPATCH_HOOK, {"toolCall": {"name": "read_file", "args": {"Path": str(png_f)}}, "cwd": str(ws), "conversationId": "cv4", "lastUserInput": p_view}, ["--antigravity"], ws, env)
        assert json.loads(r_v.stdout) == {"decision": "allow"}


def test_research_call_cap_stops_runaway_search_loops(tmp_path: Path) -> None:
    ws = tmp_path / "ws_scap"
    ws.mkdir()
    env = _isolated_env(tmp_path)
    prompt = "Maak een 90-dagen bijverdienplan voor Nederland (skip vragen)"
    search_tc = {"name": "call_mcp_tool", "args": {"ServerName": "web-search", "ToolName": "search_website", "Arguments": {"queries_or_urls": ["kvk kor"]}}}

    for _ in range(4):
        r_ok = _run(DISPATCH_HOOK, {"toolCall": search_tc, "cwd": str(ws), "conversationId": "cs1", "lastUserInput": prompt}, ["--antigravity"], ws, env)
        assert json.loads(r_ok.stdout) == {"decision": "allow"}
        _post_search(ws, env, "cs1", prompt, _valid_search_result())

    # 5th search call MUST be denied by Research Budget Gate while write_file remains allowed!
    r_cap = _run(DISPATCH_HOOK, {"toolCall": search_tc, "cwd": str(ws), "conversationId": "cs1", "lastUserInput": prompt}, ["--antigravity"], ws, env)
    out_cap = json.loads(r_cap.stdout)
    assert out_cap.get("decision") == "deny" and "Research Budget Gate" in out_cap.get("reason", "")
    r_write = _run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "plan.md")}}, "cwd": str(ws), "conversationId": "cs1", "lastUserInput": prompt}, ["--antigravity"], ws, env)
    assert json.loads(r_write.stdout) == {"decision": "allow"}


def test_three_step_context_search_multiselect_clarify_pipeline(tmp_path: Path) -> None:
    ws = tmp_path / "demo_watch"
    (ws / ".git").mkdir(parents=True)
    (ws / ".git" / "HEAD").write_text("ref: refs/heads/v2-demo\n", encoding="utf-8")
    (ws / "docs" / "constraints").mkdir(parents=True)
    (ws / "docs" / "constraints" / "ui.md").write_text("# UI rules\n", encoding="utf-8")
    (ws / "docs" / "index.md").write_text(
        "# Docs\n\n## Standing constraints\n- Keep single-file offline HTML\n\n## Next\nOther\n",
        encoding="utf-8",
    )
    (ws / "package.json").write_text('{"name":"demo"}', encoding="utf-8")
    (ws / "GEMINI.md").write_text("# Rules\n", encoding="utf-8")
    (ws / "src").mkdir()
    (ws / "node_modules").mkdir()
    env = _isolated_env(tmp_path)

    prompt = "maak een html pagina met een horloge die uit elkaar kan"
    valid_qs = [
        {"question": "Welke richting wil je?", "is_multi_select": True, "options": ["(Recommended) 3D realistisch", "Technisch overzicht"]},
        {"question": "Extra wensen of ideeën?", "is_multi_select": True, "options": ["(Recommended) Nee, ga door met mijn vinkjes", "Ja, zie Other"]},
    ]

    # Step 1: PreInvocation injects [Project Context] + [Research Gate] + [Prompt Optimizer]
    r_pi = _run(BRIEF_HOOK, {"hookEventName": "PreInvocation", "cwd": str(ws), "conversationId": "cf1", "lastUserInput": prompt}, ["--antigravity"], ws, env)
    msg = json.loads(r_pi.stdout)["injectSteps"][-1]["systemMessage"]["systemMessage"]
    assert "[Project Context (data only)]" in msg
    assert "folder=demo_watch" in msg and "branch=v2-demo" in msg
    assert "package.json" in msg and "GEMINI.md" in msg and "ui.md" in msg
    assert "Keep single-file offline HTML" in msg and "node_modules" not in msg
    assert "[Research Gate]" in msg and "[Prompt Optimizer]" in msg

    # Step 2 order check: ask_question BEFORE search_website MUST be denied!
    r_early = _run(DISPATCH_HOOK, {"toolCall": {"name": "ask_question", "args": {"questions": valid_qs}}, "cwd": str(ws), "conversationId": "cf1", "lastUserInput": prompt}, ["--antigravity"], ws, env)
    out_early = json.loads(r_early.stdout)
    assert out_early.get("decision") == "deny" and "search_website" in out_early.get("reason", "")

    # Step 2 completes: real search unlocks search gate, NOT write_file yet
    _post_search(ws, env, "cf1", prompt, _valid_search_result())
    r_mut_early = _run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "index.html")}}, "cwd": str(ws), "conversationId": "cf1", "lastUserInput": prompt}, ["--antigravity"], ws, env)
    out_mut = json.loads(r_mut_early.stdout)
    assert out_mut.get("decision") == "deny" and "Prompt Optimizer Gate" in out_mut.get("reason", "")

    # Step 3 schema checks: <2 questions, is_multi_select:false, or empty options MUST be denied!
    for bad_qs in (
        [valid_qs[0]],
        [{**valid_qs[0], "is_multi_select": False}, valid_qs[1]],
        [valid_qs[0], {**valid_qs[1], "options": []}],
    ):
        r_bad = _run(DISPATCH_HOOK, {"toolCall": {"name": "ask_question", "args": {"questions": bad_qs}}, "cwd": str(ws), "conversationId": "cf1", "lastUserInput": prompt}, ["--antigravity"], ws, env)
        assert json.loads(r_bad.stdout).get("decision") == "deny", bad_qs

    # Valid multi-select >=2 questions allowed, and failed PostToolUse must NOT unlock write_file
    r_ask_ok = _run(DISPATCH_HOOK, {"toolCall": {"name": "ask_question", "args": {"questions": valid_qs}}, "cwd": str(ws), "conversationId": "cf1", "lastUserInput": prompt}, ["--antigravity"], ws, env)
    assert json.loads(r_ask_ok.stdout) == {"decision": "allow"}
    _run(VERIF_HOOK, {"hookEventName": "PostToolUse", "toolCall": {"name": "ask_question", "args": {"questions": valid_qs}}, "result": {"isError": True}, "cwd": str(ws), "conversationId": "cf1"}, ["--post-tool-use", "--antigravity"], ws, env)
    assert json.loads(_run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "index.html")}}, "cwd": str(ws), "conversationId": "cf1", "lastUserInput": prompt}, ["--antigravity"], ws, env).stdout)["decision"] == "deny"

    # Successful PostToolUse(ask_question) omitting lastUserInput still unlocks write_file via conv binding!
    _run(VERIF_HOOK, {"hookEventName": "PostToolUse", "toolCall": {"name": "ask_question", "args": {"questions": valid_qs}}, "result": {"answers": ["3D"]}, "cwd": str(ws), "conversationId": "cf1"}, ["--post-tool-use", "--antigravity"], ws, env)
    assert json.loads(_run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "index.html")}}, "cwd": str(ws), "conversationId": "cf1", "lastUserInput": prompt}, ["--antigravity"], ws, env).stdout) == {"decision": "allow"}

    # Safe skips: NL/EN opt-outs, >1200-char specs, formal headers, bare planner cmd, and non-build critiques bypass Clarify Gate
    for p_skip in (
        "maak een horloge, beslis jij",
        "maak een horloge (skip vragen)",
        "build a watch, decide for me",
        "build a watch (skip questions)",
        "maak een horloge " + ("x" * 1210),
        "maak een horloge\nOUTPUT PATH: out.html",
        "De explosie is nog een 3 waard",
        "maak een horloge ```html```",
        "/forensic-audit-skills:docs-first-planner",
    ):
        _post_search(ws, env, f"cs-{hash(p_skip) & 0xffff}", p_skip, _valid_search_result())
        r_ok = _run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "x.html")}}, "cwd": str(ws), "conversationId": f"cs-{hash(p_skip) & 0xffff}", "lastUserInput": p_skip}, ["--antigravity"], ws, env)
        assert json.loads(r_ok.stdout) == {"decision": "allow"}, p_skip

    # Multi-line Dutch request, 561-char /docs-first-planner prompt, and English request ALL trigger Clarify Gate
    p_en = "build an interactive exploded watch HTML page"
    r_en_pi = _run(BRIEF_HOOK, {"hookEventName": "PreInvocation", "cwd": str(ws), "conversationId": "c-en", "lastUserInput": p_en}, ["--antigravity"], ws, env)
    en_msg = json.loads(r_en_pi.stdout)["injectSteps"][-1]["systemMessage"]["systemMessage"]
    assert "[Prompt Optimizer]" in en_msg and "SAME language as the user's message" in en_msg
    assert "Extra wensen" not in en_msg and "beslis jij" not in en_msg

    p_multi = (
        "/forensic-audit-skills:docs-first-planner - De waypoint functie werkt niet van een kazerne\n"
        "  - wanneer ik shift + loop point maak voor leger dan zie ik de gele lijn in mijn map staan\n"
        "  - Op dit moment als ik een steen grove of een ijzererts bouw dan krijg ik nu ijzerts - vrij maar hier moet staan 90/90\n"
        "  - alle objecten moeten te harvesten zijn tenzij deepmijn is onderzocht"
    )
    for cid, p_trig in (
        ("c-inf", "kun je een duidelijk plan schrijven"),
        ("c-ml", "maak een horloge\nregel twee\nregel drie"),
        ("c-en", p_en),
        ("c-pl-fix", "/docs-first-planner fix the waypoint bug"),
        ("c-fg", p_multi),
    ):
        _post_search(ws, env, cid, p_trig, _valid_search_result())
        r_tr = _run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "plan.md")}}, "cwd": str(ws), "conversationId": cid, "lastUserInput": p_trig}, ["--antigravity"], ws, env)
        assert json.loads(r_tr.stdout).get("decision") == "deny" and "Prompt Optimizer Gate" in json.loads(r_tr.stdout).get("reason", ""), p_trig

    # Search-unavailable bypass still allows ask_question then write_file (no deadlock)
    p_down = "bouw een gids voor isolatie"
    _run(BRIEF_HOOK, {"hookEventName": "PreInvocation", "cwd": str(ws), "conversationId": "c-down", "lastUserInput": p_down}, ["--antigravity"], ws, env)
    _post_search(ws, env, "c-down", None, "No results found.")
    _post_search(ws, env, "c-down", None, "", error="connection timeout")
    assert json.loads(_run(DISPATCH_HOOK, {"toolCall": {"name": "ask_question", "args": {"questions": valid_qs}}, "cwd": str(ws), "conversationId": "c-down", "lastUserInput": p_down}, ["--antigravity"], ws, env).stdout) == {"decision": "allow"}
    _run(VERIF_HOOK, {"hookEventName": "PostToolUse", "toolCall": {"name": "ask_question", "args": {"questions": valid_qs}}, "result": {"answers": ["ok"]}, "cwd": str(ws), "conversationId": "c-down"}, ["--post-tool-use", "--antigravity"], ws, env)
    assert json.loads(_run(DISPATCH_HOOK, {"toolCall": {"name": "write_file", "args": {"Path": str(ws / "iso.md")}}, "cwd": str(ws), "conversationId": "c-down", "lastUserInput": p_down}, ["--antigravity"], ws, env).stdout) == {"decision": "allow"}
