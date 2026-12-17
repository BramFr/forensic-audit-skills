"""Behavioral tests for Poorts 1-4 verification gate, 3-harness hooks, YAML sibling-diff, and home junction sync (AC2-AC4)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
VERIF_HOOK = REPO_ROOT / "hooks" / "verification_gate_hook.py"
STOP_HOOK = REPO_ROOT / "hooks" / "stop_quality_hook.py"
ARCHIVE_HOOK = REPO_ROOT / "hooks" / "archive_block_hook.py"
GUARD_HOOK = REPO_ROOT / "hooks" / "pre_tool_guard_hook.py"
BRIEF_HOOK = REPO_ROOT / "hooks" / "playbook_brief_hook.py"
SYNC_SCRIPT = REPO_ROOT / "scripts" / "sync_harness_rules.py"


def _isolated_env(tmp_path: Path, home_dir: Path | None = None, extra: dict[str, str] | None = None) -> dict[str, str]:
    tmp_dir = tmp_path / "_tmp_isolated"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    home = home_dir or (tmp_path / "_fake_home")
    home.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "TEMP": str(tmp_dir),
        "TMP": str(tmp_dir),
        "TMPDIR": str(tmp_dir),
        "HOME": str(home),
        "USERPROFILE": str(home),
        "COPILOT_HOME": str(home / ".copilot"),
    }
    env.pop("CLAUDE_PROJECT_DIR", None)
    env.pop("CLAUDE_CODE", None)
    if extra:
        env.update(extra)
    return env


def _run_hook(
    script: Path,
    payload: dict | str,
    *,
    args: list[str] | None = None,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(
        [sys.executable, "-B", str(script), *(args or [])],
        input=raw,
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_ac2_noop_empty_and_read_in_empty_nongit_dir(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty_ws"
    empty_dir.mkdir()
    env = _isolated_env(tmp_path)

    for raw in ("", "{invalid", "{}"):
        res = _run_hook(VERIF_HOOK, raw, cwd=empty_dir, env=env)
        assert res.returncode == 0
        assert json.loads(res.stdout) == {}

    res_read = _run_hook(
        VERIF_HOOK,
        {"tool_name": "read_file", "cwd": str(empty_dir), "Path": "notes.txt"},
        cwd=empty_dir,
        env=env,
    )
    assert res_read.returncode == 0
    assert json.loads(res_read.stdout) == {}


def test_ac2_web_mcp_gate_3harness_and_automatic_fallback(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    fake_home = tmp_path / "home"
    copilot_cfg = fake_home / ".copilot" / "mcp-config.json"
    copilot_cfg.parent.mkdir(parents=True)
    env = _isolated_env(tmp_path, home_dir=fake_home)

    # 1. Absent mcp-config.json -> automatic fallback allows built-in WebSearch
    r_fb = _run_hook(VERIF_HOOK, {"tool_name": "WebSearch", "cwd": str(ws)}, cwd=ws, env=env)
    assert r_fb.returncode == 0 and json.loads(r_fb.stdout) == {}

    # 2. Disabled web-search -> still allows built-in fallback
    copilot_cfg.write_text(json.dumps({"mcpServers": {"web-search": {"disabled": True}}}), encoding="utf-8")
    r_dis = _run_hook(VERIF_HOOK, {"tool_name": "web_search", "cwd": str(ws)}, cwd=ws, env=env)
    assert r_dis.returncode == 0 and json.loads(r_dis.stdout) == {}

    # 3. Enabled web-search -> denies built-in search across all 3 harnesses
    copilot_cfg.write_text(json.dumps({"mcpServers": {"web-search": {"command": "python"}}}), encoding="utf-8")
    for tool in ("WebSearch", "web_search", "search_web"):
        r_agy = _run_hook(VERIF_HOOK, {"tool_name": tool, "cwd": str(ws)}, cwd=ws, env=env)
        assert r_agy.returncode == 0 and json.loads(r_agy.stdout).get("decision") == "deny"

        r_cp = _run_hook(
            VERIF_HOOK,
            {"hookEventName": "preToolUse", "toolName": tool, "toolArgs": json.dumps({"query": "x"}), "cwd": str(ws)},
            cwd=ws,
            env=env,
        )
        assert r_cp.returncode == 0 and json.loads(r_cp.stdout).get("permissionDecision") == "deny"

        r_cl = _run_hook(VERIF_HOOK, {"tool_name": tool, "cwd": str(ws)}, args=["--claude"], cwd=ws, env=env)
        assert r_cl.returncode == 2 and "web-search" in r_cl.stderr

    # 4. MCP search_website & call_mcp_tool(web-search) remain allowed
    for ok_pl in (
        {"tool_name": "search_website", "cwd": str(ws), "queries_or_urls": ["test"]},
        {"tool_name": "mcp_web-search_search_website", "cwd": str(ws)},
        {"tool_name": "call_mcp_tool", "ServerName": "web-search", "ToolName": "search_website", "cwd": str(ws)},
    ):
        r_ok = _run_hook(VERIF_HOOK, ok_pl, cwd=ws, env=env)
        assert r_ok.returncode == 0 and json.loads(r_ok.stdout) == {}

    # 5. ~/.claude.json alone also enables the Claude built-in WebSearch gate
    claude_only_home = tmp_path / "home_claude_only"
    claude_only_home.mkdir()
    (claude_only_home / ".claude.json").write_text(
        json.dumps({"mcpServers": {"web-search": {"command": "uv"}}}), encoding="utf-8"
    )
    env_cl_only = _isolated_env(tmp_path, home_dir=claude_only_home)
    r_cl_only = _run_hook(
        VERIF_HOOK, {"tool_name": "WebSearch", "cwd": str(ws)}, args=["--claude"], cwd=ws, env=env_cl_only
    )
    assert r_cl_only.returncode == 2 and "web-search" in r_cl_only.stderr


def test_ac2_copilot_stringified_tool_args_across_pre_hooks(tmp_path: Path) -> None:
    ws = tmp_path / "cp_ws"
    ws.mkdir()
    env = _isolated_env(tmp_path)

    # archive_block_hook with stringified toolArgs
    r_arch = _run_hook(
        ARCHIVE_HOOK,
        {"hookEventName": "preToolUse", "toolName": "view", "toolArgs": json.dumps({"path": "docs\\archive\\old.md"})},
        cwd=ws,
        env=env,
    )
    assert r_arch.returncode == 0 and json.loads(r_arch.stdout).get("permissionDecision") == "deny"

    # pre_tool_guard_hook with stringified toolArgs (shell & secret path)
    r_cmd = _run_hook(
        GUARD_HOOK,
        {"hookEventName": "preToolUse", "toolName": "bash", "toolArgs": json.dumps({"command": "rm -rf /"})},
        cwd=ws,
        env=env,
    )
    assert r_cmd.returncode == 0 and json.loads(r_cmd.stdout).get("permissionDecision") == "deny"

    r_sec = _run_hook(
        GUARD_HOOK,
        {"hookEventName": "preToolUse", "toolName": "read", "toolArgs": json.dumps({"path": ".env.production"})},
        cwd=ws,
        env=env,
    )
    assert r_sec.returncode == 0 and json.loads(r_sec.stdout).get("permissionDecision") == "deny"


def test_ac2_state0_preservation_yaml_incident2_postinvocation_and_push_gate(tmp_path: Path) -> None:
    ws = tmp_path / "nongit_yaml"
    ws.mkdir()
    env = _isolated_env(tmp_path)

    cfg = ws / "pipeline.yaml"
    state0_yaml = (
        "services:\n"
        "  app:\n"
        "    image: myapp:1.0\n"
        "    dependencies:\n"
        "      - db\n"
        "    tags:\n"
        "      - tag: env\n"
        "        value: prod\n"
    )
    cfg.write_text(state0_yaml, encoding="utf-8")

    # First PreToolUse captures State 0 under <ws>/.harness/state/ with .harness/.gitignore
    r_pre1 = _run_hook(
        VERIF_HOOK,
        {"tool_name": "edit_file", "cwd": str(ws), "sessionId": "s-inc2", "Path": "pipeline.yaml"},
        args=["--pre-tool-use"],
        cwd=ws,
        env=env,
    )
    assert r_pre1.returncode == 0 and json.loads(r_pre1.stdout) == {}
    assert (ws / ".harness" / ".gitignore").read_text(encoding="utf-8") == "*\n"
    assert list((ws / ".harness" / "state").glob("*.json"))
    assert not list((tmp_path / "_tmp_isolated").glob("forensic_verif_ledger_*"))

    # Benign edit #1: add replicas: 2, State 0 still has tags:
    cfg.write_text(state0_yaml + "    replicas: 2\n", encoding="utf-8")
    r_post1 = _run_hook(
        VERIF_HOOK,
        {"tool_name": "edit_file", "cwd": str(ws), "sessionId": "s-inc2", "Path": "pipeline.yaml"},
        args=["--post-tool-use"],
        cwd=ws,
        env=env,
    )
    assert r_post1.returncode == 0 and json.loads(r_post1.stdout) == {}

    # Second PreToolUse must NOT overwrite State 0
    _run_hook(
        VERIF_HOOK,
        {"tool_name": "edit_file", "cwd": str(ws), "sessionId": "s-inc2", "Path": "pipeline.yaml"},
        args=["--pre-tool-use"],
        cwd=ws,
        env=env,
    )

    # Incident 2: drop 'tags:' line so '- tag: env' reparents under 'dependencies:' (valid YAML syntax, broken structure!)
    broken_yaml = (
        "services:\n"
        "  app:\n"
        "    image: myapp:1.0\n"
        "    dependencies:\n"
        "      - db\n"
        "      - tag: env\n"
        "        value: prod\n"
        "    replicas: 2\n"
    )
    cfg.write_text(broken_yaml, encoding="utf-8")

    # Copilot PostToolUse emits additionalContext
    r_cp = _run_hook(
        VERIF_HOOK,
        {
            "hookEventName": "postToolUse",
            "toolName": "edit",
            "toolArgs": json.dumps({"path": "pipeline.yaml"}),
            "cwd": str(ws),
            "sessionId": "s-inc2",
        },
        args=["--post-tool-use", "--copilot"],
        cwd=ws,
        env=env,
    )
    assert r_cp.returncode == 0
    cp_out = json.loads(r_cp.stdout)
    assert "additionalContext" in cp_out and "tags" in cp_out["additionalContext"] and "dependencies" in cp_out["additionalContext"]

    # Claude PostToolUse emits decision: block
    r_cl = _run_hook(
        VERIF_HOOK,
        {"tool_name": "Edit", "file_path": "pipeline.yaml", "cwd": str(ws), "sessionId": "s-inc2"},
        args=["--post-tool-use", "--claude"],
        cwd=ws,
        env=env,
    )
    assert r_cl.returncode == 0 and json.loads(r_cl.stdout).get("decision") == "block"

    # Antigravity PostToolUse emits {} and arms PostInvocation force_continue
    r_agy = _run_hook(
        VERIF_HOOK,
        {"tool_name": "edit_file", "Path": "pipeline.yaml", "cwd": str(ws), "sessionId": "s-inc2"},
        args=["--post-tool-use", "--antigravity"],
        cwd=ws,
        env=env,
    )
    assert r_agy.returncode == 0 and json.loads(r_agy.stdout) == {}

    r_pi = _run_hook(
        VERIF_HOOK,
        {"hookEventName": "PostInvocation", "cwd": str(ws), "sessionId": "s-inc2"},
        args=["--post-invocation"],
        cwd=ws,
        env=env,
    )
    assert r_pi.returncode == 0
    pi_out = json.loads(r_pi.stdout)
    assert pi_out.get("terminationBehavior") == "force_continue"
    assert "tags" in pi_out["injectSteps"][0]["userMessage"]

    # Second PostInvocation without new PostToolUse clears pending_post_warning -> {}
    r_pi2 = _run_hook(
        VERIF_HOOK,
        {"hookEventName": "PostInvocation", "cwd": str(ws), "sessionId": "s-inc2"},
        args=["--post-invocation"],
        cwd=ws,
        env=env,
    )
    assert r_pi2.returncode == 0 and json.loads(r_pi2.stdout) == {}

    # git commit / git push / gh pr blocked while corrupt
    for cmd in ("git commit -m test", "git push origin main", "gh pr create --fill"):
        r_push = _run_hook(
            VERIF_HOOK,
            {"hookEventName": "preToolUse", "toolName": "bash", "toolArgs": json.dumps({"command": cmd}), "cwd": str(ws), "sessionId": "s-inc2"},
            cwd=ws,
            env=env,
        )
        assert r_push.returncode == 0 and json.loads(r_push.stdout).get("permissionDecision") == "deny"

    # Repair YAML -> corrupt_files clears, but unjudged_edits STILL blocks push until judge PASS
    cfg.write_text(state0_yaml + "    replicas: 2\n", encoding="utf-8")
    r_fix = _run_hook(
        VERIF_HOOK,
        {"tool_name": "edit_file", "Path": "pipeline.yaml", "cwd": str(ws), "sessionId": "s-inc2"},
        args=["--post-tool-use"],
        cwd=ws,
        env=env,
    )
    assert r_fix.returncode == 0 and json.loads(r_fix.stdout) == {}

    r_unjudged_push = _run_hook(
        VERIF_HOOK,
        {"tool_name": "run_command", "CommandLine": "git push", "cwd": str(ws), "sessionId": "s-inc2"},
        cwd=ws,
        env=env,
    )
    assert r_unjudged_push.returncode == 0 and json.loads(r_unjudged_push.stdout).get("decision") == "deny"

    # Judge PASS -> git push allowed
    r_judge = _run_hook(
        VERIF_HOOK,
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "verdict": "PASS", "cwd": str(ws), "sessionId": "s-inc2"},
        args=["--subagent-stop"],
        cwd=ws,
        env=env,
    )
    assert r_judge.returncode == 0
    r_push_ok = _run_hook(
        VERIF_HOOK,
        {"tool_name": "run_command", "CommandLine": "git push", "cwd": str(ws), "sessionId": "s-inc2"},
        cwd=ws,
        env=env,
    )
    assert r_push_ok.returncode == 0 and json.loads(r_push_ok.stdout) == {}


def test_ac2_structural_parsers_py_json_toml_xml_md_yaml(tmp_path: Path) -> None:
    ws = tmp_path / "parsers"
    ws.mkdir()
    env = _isolated_env(tmp_path)

    bad_files = {
        "bad.py": "def broken(:\n    pass\n",
        "bad.json": '{"a": 1,}\n',
        "bad.toml": "[section\nkey = 1\n",
        "bad.xml": "<root><unclosed></root>",
        "bad_fm.md": "---\ntitle: broken\nno closing fence\n",
        "bad_tab.yaml": "root:\n\tchild: 1\n",
        "bad_dup.yaml": "root:\n  a: 1\n  a: 2\n",
    }
    for name, body in bad_files.items():
        (ws / name).write_text(body, encoding="utf-8")
        res = _run_hook(
            VERIF_HOOK,
            {"tool_name": "write_file", "Path": name, "cwd": str(ws)},
            args=["--post-tool-use", "--copilot"],
            cwd=ws,
            env=env,
        )
        assert res.returncode == 0
        out = json.loads(res.stdout)
        assert "additionalContext" in out, f"Expected structural error for {name}, got {out}"

    # Valid list of dicts with repeated 'tag' key must NOT trigger duplicate key false positive
    (ws / "valid_list.yaml").write_text(
        "tags:\n  - tag: env\n    value: prod\n  - tag: team\n    value: ops\n",
        encoding="utf-8",
    )
    r_valid = _run_hook(
        VERIF_HOOK,
        {"tool_name": "write_file", "Path": "valid_list.yaml", "cwd": str(ws)},
        args=["--post-tool-use", "--copilot"],
        cwd=ws,
        env=env,
    )
    assert r_valid.returncode == 0 and json.loads(r_valid.stdout) == {}


def test_ac2_antigravity_toolcall_allow_contract_and_retry_cap(tmp_path: Path) -> None:
    ws = tmp_path / "agy_rt"
    ws.mkdir()
    env = _isolated_env(tmp_path)

    # 1. Real Antigravity PreToolUse payloads (including --antigravity & lastUserInput mentioning secrets/archive) return {"decision": "allow"}
    agy_read = {
        "toolCall": {"name": "read_file", "args": {"Path": "README.md"}},
        "workspacePaths": [str(ws)],
        "transcriptPath": str(tmp_path / "t.jsonl"),
        "lastUserInput": "Check why docs/archive/old.md and rm -rf / and .env are mentioned",
        "conversationId": "agy-conv-1",
        "stepIdx": 1,
    }
    for script, extra in ((ARCHIVE_HOOK, []), (GUARD_HOOK, []), (VERIF_HOOK, ["--pre-tool-use"])):
        r = _run_hook(script, agy_read, args=[*extra, "--antigravity"], cwd=ws, env=env)
        assert r.returncode == 0 and json.loads(r.stdout) == {"decision": "allow"}, (script.name, r.stdout)

    # Even malformed/empty stdin under --antigravity emits {"decision": "allow"} (never empty {} reject)
    for script, extra in ((ARCHIVE_HOOK, []), (GUARD_HOOK, []), (VERIF_HOOK, ["--pre-tool-use"])):
        r_bad = _run_hook(script, "{bad-json", args=[*extra, "--antigravity"], cwd=ws, env=env)
        assert r_bad.returncode == 0 and json.loads(r_bad.stdout) == {"decision": "allow"}

    # 2. transcriptPath on Antigravity must NOT switch deny format to Copilot permissionDecision
    agy_arch = {
        "toolCall": {"name": "read_file", "args": {"Path": "docs/archive/old.md"}},
        "workspacePaths": [str(ws)],
        "transcriptPath": str(tmp_path / "t.jsonl"),
        "conversationId": "agy-conv-1",
    }
    r_arch_deny = _run_hook(ARCHIVE_HOOK, agy_arch, args=["--antigravity"], cwd=ws, env=env)
    arch_out = json.loads(r_arch_deny.stdout)
    assert r_arch_deny.returncode == 0 and arch_out.get("decision") == "deny" and "permissionDecision" not in arch_out

    # 3. Antigravity toolCall edit_file State 0 -> PostToolUse sibling-drop -> PostInvocation -> push deny
    cfg = ws / "pipeline.yaml"
    cfg.write_text("root:\n  deps:\n    - a\n  tags:\n    - tag: x\n", encoding="utf-8")
    agy_edit = {
        "toolCall": {"name": "edit_file", "args": {"Path": "pipeline.yaml"}},
        "workspacePaths": [str(ws)],
        "transcriptPath": str(tmp_path / "t.jsonl"),
        "conversationId": "agy-conv-yaml",
    }
    assert json.loads(_run_hook(VERIF_HOOK, agy_edit, args=["--pre-tool-use", "--antigravity"], cwd=ws, env=env).stdout) == {"decision": "allow"}
    cfg.write_text("root:\n  deps:\n    - a\n    - tag: x\n", encoding="utf-8")
    assert json.loads(_run_hook(VERIF_HOOK, agy_edit, args=["--post-tool-use", "--antigravity"], cwd=ws, env=env).stdout) == {}
    pi = json.loads(_run_hook(VERIF_HOOK, {"workspacePaths": [str(ws)], "conversationId": "agy-conv-yaml"}, args=["--post-invocation"], cwd=ws, env=env).stdout)
    assert pi.get("terminationBehavior") == "force_continue" and "tags" in pi["injectSteps"][0]["userMessage"]
    agy_push = {
        "toolCall": {"name": "run_command", "args": {"CommandLine": "git push origin main"}},
        "workspacePaths": [str(ws)],
        "transcriptPath": str(tmp_path / "t.jsonl"),
        "conversationId": "agy-conv-yaml",
    }
    push_out = json.loads(_run_hook(VERIF_HOOK, agy_push, args=["--pre-tool-use", "--antigravity"], cwd=ws, env=env).stdout)
    assert push_out.get("decision") == "deny" and "permissionDecision" not in push_out

    # 4. stop_quality_hook --antigravity clean / fullyIdle=False returns {"decision": "allow"} & timeout retry cap normalizes floats
    clean_ws = tmp_path / "agy_clean_ws"
    clean_ws.mkdir()
    clean_stop = _run_hook(STOP_HOOK, {"workspacePaths": [str(clean_ws)], "executionNum": 1, "fullyIdle": True}, args=["--antigravity"], cwd=clean_ws, env=env)
    assert clean_stop.returncode == 0 and json.loads(clean_stop.stdout) == {"decision": "allow"}
    bg_wait_stop = _run_hook(STOP_HOOK, {"workspacePaths": [str(ws)], "executionNum": 1, "fullyIdle": False}, args=["--antigravity"], cwd=ws, env=env)
    assert bg_wait_stop.returncode == 0 and json.loads(bg_wait_stop.stdout) == {"decision": "allow"}

    import importlib.util
    spec = importlib.util.spec_from_file_location("sqh_cap_mod", str(STOP_HOOK))
    assert spec and spec.loader
    sqh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sqh)
    r1 = re.sub(r"\btimed out after \d+(?:\.\d+)?s\b", "timed out", "pytest docs_tool timed out after 5.6s")
    r2 = re.sub(r"\btimed out after \d+(?:\.\d+)?s\b", "timed out", "pytest docs_tool timed out after 4.4s")
    assert r1 == r2
    d1 = hashlib.sha256(r1.encode("utf-8")).hexdigest()[:16]
    pl_cap = {"conversationId": "cap-timeout", "workspacePaths": [str(ws)]}
    assert sqh._should_cap_retry(pl_cap, ws, "antigravity", d1) is False
    assert sqh._should_cap_retry(pl_cap, ws, "antigravity", d1) is True
    assert list((ws / ".harness" / "state").glob("stop_retry_*.json"))
    assert not list((tmp_path / "_tmp_isolated").glob("antigravity_stop_hook_cache_*"))


def test_ac2_wave2_hardening_scalar_lists_quotes_verdicts_flags_and_copilot_session(tmp_path: Path) -> None:
    ws = tmp_path / "hardening_ws"
    ws.mkdir()
    env = _isolated_env(tmp_path)

    # 1. Scalar-list sibling reparenting caught; multi-line quoted scalars, escaped trailing backslash, block header '|2-', and slash keys allowed
    sc_yaml = ws / "lists.yaml"
    sc_yaml.write_text(
        "services:\n"
        "  app:\n"
        "    dependencies:\n"
        "      - db\n"
        "    tags:\n"
        "      - web\n"
        "      - api\n",
        encoding="utf-8",
    )
    _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "lists.yaml", "cwd": str(ws), "conversationId": "c-hard"}, args=["--pre-tool-use"], cwd=ws, env=env)
    sc_yaml.write_text(
        "services:\n"
        "  app:\n"
        "    dependencies:\n"
        "      - db\n"
        "      - web\n"
        "      - api\n",
        encoding="utf-8",
    )
    r_sc = _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "lists.yaml", "cwd": str(ws), "conversationId": "c-hard"}, args=["--post-tool-use", "--copilot"], cwd=ws, env=env)
    assert "additionalContext" in json.loads(r_sc.stdout) and "tags" in r_sc.stdout

    valid_complex = ws / "complex.yaml"
    valid_complex.write_text(
        'a/b: "line1\n  # not comment\n  line2"\ntrail: "value\\\\"\nscript: |2-\n  echo ok\n',
        encoding="utf-8",
    )
    r_cplx = _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "complex.yaml", "cwd": str(ws), "conversationId": "c-cplx"}, args=["--post-tool-use", "--copilot"], cwd=ws, env=env)
    assert r_cplx.returncode == 0 and json.loads(r_cplx.stdout) == {}

    # 2. Reverting back to State 0 pops unjudged_edits; global git flags & git.exe & str_replace_editor guarded; --mark-judged requires non-default conversationId
    rev = ws / "rev.py"
    rev.write_text("x = 1\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "str_replace_editor", "Path": "rev.py", "cwd": str(ws), "conversationId": "c-rev"}, args=["--pre-tool-use"], cwd=ws, env=env)
    rev.write_text("x = 2\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "str_replace_editor", "Path": "rev.py", "cwd": str(ws), "conversationId": "c-rev"}, args=["--post-tool-use"], cwd=ws, env=env)
    for git_cmd in ("git -C . push", "git -c commit.gpgsign=false commit -m x", "git --no-pager push", "git.exe push origin main"):
        r_g = _run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": git_cmd, "cwd": str(ws), "conversationId": "c-rev"}, args=["--pre-tool-use"], cwd=ws, env=env)
        assert json.loads(r_g.stdout).get("decision") == "deny", git_cmd
    # Omitting conversationId on --mark-judged must NOT clear c-rev
    _run_hook(VERIF_HOOK, {"cwd": str(ws)}, args=["--mark-judged"], cwd=ws, env=env)
    assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git push", "cwd": str(ws), "conversationId": "c-rev"}, args=["--pre-tool-use"], cwd=ws, env=env).stdout).get("decision") == "deny"
    # Revert back to State 0 clears unjudged_edits
    rev.write_text("x = 1\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "rev.py", "cwd": str(ws), "conversationId": "c-rev"}, args=["--post-tool-use"], cwd=ws, env=env)
    assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git -C . push", "cwd": str(ws), "conversationId": "c-rev"}, args=["--pre-tool-use"], cwd=ws, env=env).stdout) == {}

    # 3. Judge verdict edge cases: FAIL followed by prose PASS, FAIL response + stale PASS transcriptPath, nameless subagent rejected
    bad_tr = tmp_path / "stale_pass_tr.txt"
    bad_tr.write_text("Return PASS or FAIL\nVerdict: PASS\n", encoding="utf-8")
    judge_ws = tmp_path / "judge_ws"
    judge_ws.mkdir()
    (judge_ws / "mod.py").write_text("z = 1\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "mod.py", "cwd": str(judge_ws), "conversationId": "c-j"}, args=["--post-tool-use"], cwd=judge_ws, env=env)
    for bad_sub in (
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "response": "Verdict: FAIL — AC5 requires blind-mcp-judge PASS", "cwd": str(judge_ws), "conversationId": "c-j"},
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "response": "Verdict: FAIL — broken", "transcriptPath": str(bad_tr), "cwd": str(judge_ws), "conversationId": "c-j"},
        {"hookEventName": "subagentStop", "response": "Completed.\nPASS\n", "cwd": str(judge_ws), "conversationId": "c-j"},
    ):
        _run_hook(VERIF_HOOK, bad_sub, args=["--subagent-stop"], cwd=judge_ws, env=env)
        assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git push", "cwd": str(judge_ws), "conversationId": "c-j"}, args=["--pre-tool-use"], cwd=judge_ws, env=env).stdout).get("decision") == "deny"
    _run_hook(VERIF_HOOK, {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "response": "# Judge\nVerdict: PASS\n", "cwd": str(judge_ws), "conversationId": "c-j"}, args=["--subagent-stop"], cwd=judge_ws, env=env)
    assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git push", "cwd": str(judge_ws), "conversationId": "c-j"}, args=["--pre-tool-use"], cwd=judge_ws, env=env).stdout) == {}

    # 4. Non-UTF8 file fails cleanly without crashing PostToolUse
    bin_f = ws / "bad_bytes.yaml"
    bin_f.write_bytes(b"\xff\xfe\x00\x01")
    r_bin = _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "bad_bytes.yaml", "cwd": str(ws), "conversationId": "c-bin"}, args=["--post-tool-use", "--copilot"], cwd=ws, env=env)
    assert r_bin.returncode == 0 and "additionalContext" in json.loads(r_bin.stdout)

    # 5. Copilot sessionStart normalizes sessionId/initialPrompt so two sessions don't collide on 'default'
    pb_proj = tmp_path / "pb_cp"
    (pb_proj / "docs" / "playbook").mkdir(parents=True)
    (pb_proj / "docs" / "index.md").write_text("# Index\n", encoding="utf-8")
    (pb_proj / "docs" / "playbook" / "01-alpha.md").write_text("---\nid: playbook/01\ntitle: Alpha\ncategory: playbook\nstatus: done\nsummary: Alpha\n---\nalpha rule\n", encoding="utf-8")
    r_pb1 = _run_hook(BRIEF_HOOK, {"hookEventName": "sessionStart", "sessionId": "cp-s1", "initialPrompt": "alpha", "cwd": str(pb_proj)}, args=["--copilot"], cwd=pb_proj, env=env)
    r_pb2 = _run_hook(BRIEF_HOOK, {"hookEventName": "sessionStart", "sessionId": "cp-s2", "initialPrompt": "alpha", "cwd": str(pb_proj)}, args=["--copilot"], cwd=pb_proj, env=env)
    assert "additionalContext" in json.loads(r_pb1.stdout) and "additionalContext" in json.loads(r_pb2.stdout)

    # 6. Plain-scalar apostrophes, '' escapes, list-item block scalars, and list-of-mappings sibling reparenting
    apo_md = ws / "guide.md"
    apo_md.write_text("---\nsummary: User's hooks don't break\nnote: 'it''s fine'\nitems:\n  - |2-\n    unclosed \" quote here\n---\nbody\n", encoding="utf-8")
    r_apo = _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "guide.md", "cwd": str(ws), "conversationId": "c-apo"}, args=["--post-tool-use", "--copilot"], cwd=ws, env=env)
    assert r_apo.returncode == 0 and json.loads(r_apo.stdout) == {}

    jobs_yaml = ws / "jobs.yaml"
    jobs_yaml.write_text("jobs:\n  - steps:\n      - a\n    tags:\n      - x\n  - tags:\n      - y\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "jobs.yaml", "cwd": str(ws), "conversationId": "c-jobs"}, args=["--pre-tool-use"], cwd=ws, env=env)
    jobs_yaml.write_text("jobs:\n  - steps:\n      - a\n      - x\n  - tags:\n      - y\n", encoding="utf-8")
    r_jobs = _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "jobs.yaml", "cwd": str(ws), "conversationId": "c-jobs"}, args=["--post-tool-use", "--copilot"], cwd=ws, env=env)
    assert "additionalContext" in json.loads(r_jobs.stdout) and "tags" in r_jobs.stdout

    # 7. Markdown bold **Verdict:** FAIL, quoted Verdict: PASS in FAIL body, last_assistant_message, and nameless --subagent-stop isolation
    _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "mod.py", "cwd": str(judge_ws), "conversationId": "c-j2"}, args=["--post-tool-use"], cwd=judge_ws, env=env)
    for bad_j in (
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "response": "**Verdict:** FAIL\nPASS on static checks\n", "cwd": str(judge_ws), "conversationId": "c-j2"},
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "response": "Verdict: FAIL\n- Evidence: matched Verdict: PASS\n", "cwd": str(judge_ws), "conversationId": "c-j2"},
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "verdict": "PASS", "cwd": str(judge_ws)},
    ):
        _run_hook(VERIF_HOOK, bad_j, args=["--subagent-stop"], cwd=judge_ws, env=env)
        assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git push", "cwd": str(judge_ws), "conversationId": "c-j2"}, args=["--pre-tool-use"], cwd=judge_ws, env=env).stdout).get("decision") == "deny"
    _run_hook(VERIF_HOOK, {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "last_assistant_message": "**Verdict:** PASS\n", "cwd": str(judge_ws), "conversationId": "c-j2"}, args=["--subagent-stop"], cwd=judge_ws, env=env)
    assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git push", "cwd": str(judge_ws), "conversationId": "c-j2"}, args=["--pre-tool-use"], cwd=judge_ws, env=env).stdout) == {}

    # 8. Copilot 'view' secret guard + global git flag/wrapper guards + shell revert ledger reconciliation
    assert json.loads(_run_hook(GUARD_HOOK, {"hookEventName": "preToolUse", "toolName": "view", "toolArgs": json.dumps({"path": ".env"}), "cwd": str(ws)}, args=["--copilot"], cwd=ws, env=env).stdout).get("permissionDecision") == "deny"
    for bad_cmd in ("git -C . reset --hard", "env -u GIT_DIR git -C . push --force", "bash -c 'git -c x=y reset --hard'"):
        assert json.loads(_run_hook(GUARD_HOOK, {"tool_name": "run_command", "CommandLine": bad_cmd, "cwd": str(ws)}, cwd=ws, env=env).stdout).get("decision") == "deny", bad_cmd
    for wrap_push in ("env -u VAR git -C . push", 'cmd /c "git -C . push"', "bash -c 'git -C . commit -m x'"):
        assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": wrap_push, "cwd": str(ws), "conversationId": "c-jobs"}, args=["--pre-tool-use"], cwd=ws, env=env).stdout).get("decision") == "deny", wrap_push

    # Shell revert of broken jobs.yaml without calling PostToolUse reconciles both Stop & PreToolUse cleanly
    jobs_yaml.write_text("jobs:\n  - steps:\n      - a\n    tags:\n      - x\n  - tags:\n      - y\n", encoding="utf-8")
    assert json.loads(_run_hook(STOP_HOOK, {"cwd": str(ws), "conversationId": "c-jobs"}, cwd=ws, env=env).stdout) == {}
    assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git -C . push", "cwd": str(ws), "conversationId": "c-jobs"}, args=["--pre-tool-use"], cwd=ws, env=env).stdout) == {}

    # 9. Wave 2 Re-audit hardening: >Verdict blockquote/FAIL+PASS fail-closed, env -S / pwsh / bash -lc / cmd apostrophe, '90s plain scalar, deleted pre-existing file retained on Stop
    _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "mod.py", "cwd": str(judge_ws), "conversationId": "c-j3"}, args=["--post-tool-use"], cwd=judge_ws, env=env)
    for stealth_fail in (
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "response": "**Verdict:** FAIL\n> Verdict: PASS\n", "cwd": str(judge_ws), "conversationId": "c-j3"},
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "response": "## Verdict\nFAIL\n\nSub-check:\nPASS\n", "cwd": str(judge_ws), "conversationId": "c-j3"},
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "verdict": "FAIL", "response": "- Verdict: PASS", "cwd": str(judge_ws), "conversationId": "c-j3"},
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "verdict": "PASS", "cwd": str(judge_ws)},
    ):
        _run_hook(VERIF_HOOK, stealth_fail, cwd=judge_ws, env=env)
        assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git push", "cwd": str(judge_ws), "conversationId": "c-j3"}, args=["--pre-tool-use"], cwd=judge_ws, env=env).stdout).get("decision") == "deny"

    for stealth_cmd in (
        "powershell -Command git -C . reset --hard",
        'env -S "git -C . push --force"',
        "bash -lc 'git -C . reset --hard'",
        "cmd /c echo it's && git -C . reset --hard",
    ):
        assert json.loads(_run_hook(GUARD_HOOK, {"tool_name": "run_command", "CommandLine": stealth_cmd, "cwd": str(ws)}, cwd=ws, env=env).stdout).get("decision") == "deny", stealth_cmd
    # str_replace_editor view stays allowed under TDD guard
    assert json.loads(_run_hook(GUARD_HOOK, {"tool_name": "str_replace_editor", "command": "view", "path": "tests/test_app.py", "cwd": str(ws)}, env={**env, "FORENSIC_TDD_GUARD": "1"}, cwd=ws).stdout) == {}

    plain_q = ws / "plain_quotes.yaml"
    plain_q.write_text("title: The '90s trend\nsummary: Rock 'n roll\ndependencies: [\n  \"db\"\n]\n", encoding="utf-8")
    assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "plain_quotes.yaml", "cwd": str(ws), "conversationId": "c-pq"}, args=["--post-tool-use", "--copilot"], cwd=ws, env=env).stdout) == {}

    del_f = ws / "existing_del.py"
    del_f.write_text("k = 1\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "existing_del.py", "cwd": str(ws), "conversationId": "c-del"}, args=["--pre-tool-use"], cwd=ws, env=env)
    del_f.write_text("k = 2\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "existing_del.py", "cwd": str(ws), "conversationId": "c-del"}, args=["--post-tool-use"], cwd=ws, env=env)
    del_f.unlink()
    assert json.loads(_run_hook(STOP_HOOK, {"cwd": str(ws), "conversationId": "c-del"}, cwd=ws, env=env).stdout).get("decision") == "continue"

    # 10. Mixed Verdict: PASS + FAIL, bulleted/double-bold FAIL, PascalCase SessionStart --antigravity, subdir -> root PostInvocation/Stop/PreToolUse parity, gh pr -R create
    _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "mod.py", "cwd": str(judge_ws), "conversationId": "c-j4"}, args=["--post-tool-use"], cwd=judge_ws, env=env)
    for stealth_fail2 in (
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "response": "Verdict: PASS\n## Overall Verdict\nFAIL (3 flaws)\n", "cwd": str(judge_ws), "conversationId": "c-j4"},
        {"hookEventName": "subagentStop", "verdict": "PASS", "cwd": str(judge_ws), "conversationId": "c-j4"},
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "verdict": "PASS", "response": "~~~\nVerdict: PASS\n~~~\nFAIL.\n", "cwd": str(judge_ws), "conversationId": "c-j4"},
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "response": "- **Verdict:** FAIL\nChecked syntax:\nPASS\n", "cwd": str(judge_ws), "conversationId": "c-j4"},
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "response": "**Final Verdict:** FAIL\nPASS\n", "cwd": str(judge_ws), "conversationId": "c-j4"},
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "response": "**Verdict:** **FAIL**\nVerdict: PASS\n", "cwd": str(judge_ws), "conversationId": "c-j4"},
    ):
        _run_hook(VERIF_HOOK, stealth_fail2, cwd=judge_ws, env=env)
        assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "gh pr -R o/r create", "cwd": str(judge_ws), "conversationId": "c-j4"}, args=["--pre-tool-use"], cwd=judge_ws, env=env).stdout).get("decision") == "deny"

    # Subdirectory edit -> root Stop blocks & PreToolUse blocks -> root PostInvocation clears pending once without clobbering subpkg cwd -> root subagentStop PASS clears both
    sub_dir = judge_ws / "subpkg"
    sub_dir.mkdir()
    sub_cfg = sub_dir / "bad_sub.yaml"
    sub_cfg.write_text("root:\n\tbad: 1\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "bad_sub.yaml", "cwd": str(sub_dir), "conversationId": "c-sub"}, args=["--post-tool-use", "--antigravity"], cwd=sub_dir, env=env)
    pi_sub1 = json.loads(_run_hook(VERIF_HOOK, {"workspacePaths": [str(judge_ws)], "conversationId": "c-sub"}, args=["--post-invocation"], cwd=judge_ws, env=env).stdout)
    assert pi_sub1.get("terminationBehavior") == "force_continue"
    pi_sub2 = json.loads(_run_hook(VERIF_HOOK, {"workspacePaths": [str(judge_ws)], "conversationId": "c-sub"}, args=["--post-invocation"], cwd=judge_ws, env=env).stdout)
    assert pi_sub2 == {}
    assert json.loads(_run_hook(STOP_HOOK, {"cwd": str(judge_ws), "conversationId": "c-sub"}, cwd=judge_ws, env=env).stdout).get("decision") == "continue"
    sub_cfg.write_text("root:\n  ok: 1\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "bad_sub.yaml", "cwd": str(sub_dir), "conversationId": "c-sub"}, args=["--post-tool-use", "--antigravity"], cwd=sub_dir, env=env)
    assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git push", "cwd": str(judge_ws), "conversationId": "c-sub"}, args=["--pre-tool-use"], cwd=judge_ws, env=env).stdout).get("decision") == "deny"
    _run_hook(VERIF_HOOK, {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "verdict": "PASS", "cwd": str(judge_ws), "conversationId": "c-sub"}, cwd=judge_ws, env=env)
    assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git push", "cwd": str(judge_ws), "conversationId": "c-sub"}, args=["--pre-tool-use"], cwd=judge_ws, env=env).stdout) == {}
    assert json.loads(_run_hook(STOP_HOOK, {"cwd": str(judge_ws), "conversationId": "c-sub"}, cwd=judge_ws, env=env).stdout) == {}

    # str_replace_editor view stays exempt on verification_gate_hook PreToolUse/PostToolUse
    (sub_dir / "ro.py").write_text("x = 1\n", encoding="utf-8")
    assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "str_replace_editor", "command": "view", "path": "ro.py", "cwd": str(sub_dir), "conversationId": "c-ro"}, args=["--pre-tool-use"], cwd=sub_dir, env=env).stdout) == {}
    assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "str_replace_editor", "command": "view", "path": "ro.py", "cwd": str(sub_dir), "conversationId": "c-ro"}, args=["--post-tool-use"], cwd=sub_dir, env=env).stdout) == {}
    assert json.loads(_run_hook(STOP_HOOK, {"cwd": str(sub_dir), "conversationId": "c-ro"}, cwd=sub_dir, env=env).stdout) == {}

    # 11. Claude agent_type & agent_transcript_path, backticked verdicts (`PASS`/`FAIL`), and 4-backtick nested fences
    _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "mod.py", "cwd": str(judge_ws), "conversationId": "c-j5"}, args=["--post-tool-use"], cwd=judge_ws, env=env)
    parent_tr = tmp_path / "parent_tr.jsonl"
    parent_tr.write_text("Verdict: PASS\n", encoding="utf-8")
    agent_tr_fail = tmp_path / "agent_tr_fail.txt"
    agent_tr_fail.write_text("**Verdict:** `FAIL`\n1. PASS\n", encoding="utf-8")
    for stealth_fail3 in (
        {"hook_event_name": "SubagentStop", "session_id": "c-j5", "agent_type": "forensic-executor", "last_assistant_message": "Done. Run blind-mcp-judge next.\nVerdict: PASS", "cwd": str(judge_ws)},
        {"hookEventName": "subagentStop", "agentType": "blind-mcp-judge", "response": "**Verdict:** `FAIL`\n1. PASS", "cwd": str(judge_ws), "conversationId": "c-j5"},
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "response": "- `FAIL` — 2 flaws\nPASS", "cwd": str(judge_ws), "conversationId": "c-j5"},
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "response": "````md\n```\nVerdict: PASS\n```\n````\n**Verdict:** `FAIL`", "cwd": str(judge_ws), "conversationId": "c-j5"},
        {"hook_event_name": "SubagentStop", "session_id": "c-j5", "agent_type": "blind-mcp-judge", "agent_transcript_path": str(agent_tr_fail), "transcript_path": str(parent_tr), "cwd": str(judge_ws)},
    ):
        _run_hook(VERIF_HOOK, stealth_fail3, cwd=judge_ws, env=env)
        assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git push", "cwd": str(judge_ws), "conversationId": "c-j5"}, args=["--pre-tool-use"], cwd=judge_ws, env=env).stdout).get("decision") == "deny"
    _run_hook(VERIF_HOOK, {"hook_event_name": "SubagentStop", "session_id": "c-j5", "agent_type": "blind-mcp-judge", "last_assistant_message": "**Verdict:** `PASS`\n", "cwd": str(judge_ws)}, cwd=judge_ws, env=env)
    assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git push", "cwd": str(judge_ws), "conversationId": "c-j5"}, args=["--pre-tool-use"], cwd=judge_ws, env=env).stdout) == {}

    # PascalCase Antigravity SessionStart emits injectSteps (NOT Copilot additionalContext)
    r_pb_agy = _run_hook(BRIEF_HOOK, {"hookEventName": "SessionStart", "conversationId": "agy-ss-1", "lastUserInput": "alpha", "cwd": str(pb_proj)}, args=["--antigravity"], cwd=pb_proj, env=env)
    pb_out = json.loads(r_pb_agy.stdout)
    assert "injectSteps" in pb_out and "additionalContext" not in pb_out

    # 12. git commit gate checks multi-file dirty YAML via cat-file --batch & -z (CRLF, A/??/M/R, UTF-8, " -> ")
    gws = tmp_path / "git_batch_ws"
    gws.mkdir()
    subprocess.run(["git", "init"], cwd=str(gws), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "t@e.local"], cwd=str(gws), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(gws), capture_output=True, check=True)
    subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=str(gws), capture_output=True, check=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=str(gws), capture_output=True, check=True)
    (gws / "00_crlf.yaml").write_bytes(b"root:\r\n  deps:\r\n    - db\r\n")
    _special_name = "a -> b.yaml" if os.name != "nt" else " spaced dir/sub file.yaml"
    (gws / _special_name).parent.mkdir(parents=True, exist_ok=True)
    (gws / _special_name).write_text("items:\n  - name: x\n", encoding="utf-8")
    (gws / "caf\u00e9.yaml").write_bytes(b"a: 1\r\nb: 2\r\n")
    (gws / "old_move.yaml").write_text("root:\n  deps:\n    - db\n  tags:\n    - tag: env\n", encoding="utf-8")
    gcfg = gws / "zz_cfg.yaml"
    gcfg.write_bytes(b"root:\r\n  deps:\r\n    - db\r\n  tags:\r\n    - tag: env\r\n")
    subprocess.run(["git", "add", "."], cwd=str(gws), capture_output=True, check=True)
    subprocess.run(["git", "-c", "commit.gpgsign=false", "commit", "-m", "init"], cwd=str(gws), capture_output=True, check=True)
    (gws / "00_crlf.yaml").write_bytes(b"root:\r\n  deps:\r\n    - db\r\n    - cache\r\n")
    (gws / _special_name).write_text("items:\n  - name: y\n", encoding="utf-8")
    (gws / "caf\u00e9.yaml").write_bytes(b"a: 1\r\nb: 3\r\n")
    (gws / "added_missing.yaml").write_text("k: 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "added_missing.yaml"], cwd=str(gws), capture_output=True, check=True)
    (gws / "zz_untracked.yaml").write_text("u: 2\n", encoding="utf-8")
    gcfg.write_bytes(b"root:\r\n  deps:\r\n    - db\r\n    - tag: env\r\n")
    r_gc = _run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git commit -m bad", "cwd": str(gws), "conversationId": "c-gbatch"}, args=["--pre-tool-use"], cwd=gws, env=env)
    assert json.loads(r_gc.stdout).get("decision") == "deny" and "tags" in r_gc.stdout
    subprocess.run(["git", "checkout", "--", "zz_cfg.yaml"], cwd=str(gws), capture_output=True, check=True)
    subprocess.run(["git", "mv", "old_move.yaml", "moved_new.yaml"], cwd=str(gws), capture_output=True, check=True)
    (gws / "moved_new.yaml").write_text("root:\n  deps:\n    - db\n    - tag: env\n", encoding="utf-8")
    r_mv = _run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git commit -m bad-mv", "cwd": str(gws), "conversationId": "c-gbatch"}, args=["--pre-tool-use"], cwd=gws, env=env)
    assert json.loads(r_mv.stdout).get("decision") == "deny" and "tags" in r_mv.stdout
    (gws / "moved_new.yaml").write_text("root:\n  deps:\n    - db\r\n    - cache\n  tags:\n    - tag: env\n", encoding="utf-8")
    # Trigger PreToolUse write_file in gws so .harness/state/ + .harness/.gitignore exist, and verify git ignores .harness/
    _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "00_crlf.yaml", "cwd": str(gws), "conversationId": "c-gbatch"}, args=["--pre-tool-use"], cwd=gws, env=env)
    assert (gws / ".harness" / ".gitignore").read_text(encoding="utf-8") == "*\n"
    st_gws = subprocess.run(["git", "status", "--short"], cwd=str(gws), capture_output=True, text=True, check=True)
    assert ".harness" not in st_gws.stdout
    r_ok = _run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git commit -m ok", "cwd": str(gws), "conversationId": "c-gbatch"}, args=["--pre-tool-use"], cwd=gws, env=env)
    assert json.loads(r_ok.stdout) == {}
    import importlib.util as _ilu
    _sqh_spec = _ilu.spec_from_file_location("sqh_mod", str(STOP_HOOK))
    _sqh_mod = _ilu.module_from_spec(_sqh_spec)
    assert _sqh_spec and _sqh_spec.loader
    _sqh_spec.loader.exec_module(_sqh_mod)
    assert _sqh_mod._parse_porcelain_paths("R  new dir/caf\u00e9.py\0old.py\0M  a -> b.py\0?? u.py\0") == ["new dir/caf\u00e9.py", "a -> b.py", "u.py"]


def test_ac3_copilot_agent_allowlist_and_nongit_stop_ledger(tmp_path: Path) -> None:
    fake_home = tmp_path / "home_ac3"
    fake_home.mkdir(parents=True, exist_ok=True)
    if SYNC_SCRIPT.is_file():
        r_sync = subprocess.run(
            [sys.executable, "-B", str(SYNC_SCRIPT), "--write-home", "--home-dir", str(fake_home)],
            capture_output=True, text=True, encoding="utf-8",
        )
        assert r_sync.returncode == 0, r_sync.stderr

        agent_md = fake_home / ".copilot" / "agents" / "blind-mcp-judge.agent.md"
        fm = agent_md.read_text(encoding="utf-8").split("---", 2)[1]
        tl = re.search(r"(?ms)^tools:\s*(.*?)(?=^[A-Za-z0-9_-]+:|\Z)", fm).group(1)
        assert "[]" not in tl
        assert all(k in tl for k in ("read", "search", "context-compressor/*", "web-search/*"))
        assert not any(b in tl.lower() for b in ("edit", "execute", "write"))

    # Empty non-git Stop passes cleanly
    ws = tmp_path / "empty_stop_ws"
    ws.mkdir()
    env = _isolated_env(tmp_path, home_dir=fake_home)
    r_clean = _run_hook(STOP_HOOK, {"cwd": str(ws)}, cwd=ws, env=env)
    assert r_clean.returncode == 0 and json.loads(r_clean.stdout) == {}

    # Create a file in non-git dir and record unjudged edit via PostToolUse
    (ws / "logic.py").write_text("x = 42\n", encoding="utf-8")
    _run_hook(
        VERIF_HOOK,
        {"tool_name": "write_file", "Path": "logic.py", "cwd": str(ws), "sessionId": "s-stop"},
        args=["--post-tool-use"],
        cwd=ws,
        env=env,
    )

    # Copilot agentStop blocks with {"decision": "block"} rc=0
    r_cp = _run_hook(
        STOP_HOOK,
        {"hookEventName": "agentStop", "cwd": str(ws), "sessionId": "s-stop"},
        args=["--copilot"],
        cwd=ws,
        env=env,
    )
    assert r_cp.returncode == 0 and json.loads(r_cp.stdout).get("decision") == "block"

    # Antigravity Stop blocks with {"decision": "continue"} rc=0
    r_agy = _run_hook(
        STOP_HOOK,
        {"cwd": str(ws), "sessionId": "s-stop"},
        cwd=ws,
        env=env,
    )
    assert r_agy.returncode == 0 and json.loads(r_agy.stdout).get("decision") == "continue"

    # Claude Stop blocks with rc=2 + stderr
    r_cl = _run_hook(
        STOP_HOOK,
        {"cwd": str(ws), "sessionId": "s-stop"},
        args=["--claude"],
        cwd=ws,
        env=env,
    )
    assert r_cl.returncode == 2 and "blind-mcp-judge" in r_cl.stderr

    # stop_hook_active=True bypasses cleanly
    r_active = _run_hook(
        STOP_HOOK,
        {"hookEventName": "agentStop", "cwd": str(ws), "sessionId": "s-stop", "stop_hook_active": True},
        args=["--copilot"],
        cwd=ws,
        env=env,
    )
    assert r_active.returncode == 0 and json.loads(r_active.stdout) == {}

    # Non-judge subagentStop or judge FAIL does NOT clear ledger
    _run_hook(
        VERIF_HOOK,
        {"hookEventName": "subagentStop", "agentName": "forensic-executor", "verdict": "PASS", "cwd": str(ws), "sessionId": "s-stop"},
        args=["--subagent-stop"],
        cwd=ws,
        env=env,
    )
    _run_hook(
        VERIF_HOOK,
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "verdict": "FAIL", "cwd": str(ws), "sessionId": "s-stop"},
        args=["--subagent-stop"],
        cwd=ws,
        env=env,
    )

    # Judge PASS via transcriptPath clears unjudged edit
    tr = tmp_path / "judge_transcript.txt"
    tr.write_text("Audited logic.py.\nVerdict: PASS\n", encoding="utf-8")
    _run_hook(
        VERIF_HOOK,
        {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "transcriptPath": str(tr), "cwd": str(ws), "sessionId": "s-stop"},
        args=["--subagent-stop"],
        cwd=ws,
        env=env,
    )
    r_after = _run_hook(
        STOP_HOOK,
        {"hookEventName": "agentStop", "cwd": str(ws), "sessionId": "s-stop"},
        args=["--copilot"],
        cwd=ws,
        env=env,
    )
    assert r_after.returncode == 0 and json.loads(r_after.stdout) == {}

    # Also check playbook_brief_hook --copilot and --claude return valid JSON ({} or harness-specific context)
    r_pb = _run_hook(BRIEF_HOOK, {"hookEventName": "sessionStart", "cwd": str(ws)}, args=["--copilot"], cwd=ws, env=env)
    assert r_pb.returncode == 0 and isinstance(json.loads(r_pb.stdout), dict)
    r_pb_cl_empty = _run_hook(BRIEF_HOOK, {"session_id": "s-cl-empty", "cwd": str(ws)}, args=["--claude"], cwd=ws, env=env)
    assert r_pb_cl_empty.returncode == 0 and json.loads(r_pb_cl_empty.stdout) == {}

    # With a matching playbook, --claude emits hookSpecificOutput.SessionStart.additionalContext
    pb_dir = ws / "docs" / "playbook"
    pb_dir.mkdir(parents=True, exist_ok=True)
    (ws / "docs" / "index.md").write_text("---\ntitle: Index\n---\n# Index\n", encoding="utf-8")
    (pb_dir / "01-demo.md").write_text(
        "---\nid: playbook/01\ntitle: Demo PB\ncategory: playbook\nstatus: done\nsummary: Demo brief\ntags: [demo]\n---\n"
        "## Decision rules\n- **When** demo runs **-> verify** state.\n",
        encoding="utf-8",
    )
    r_pb_cl = _run_hook(
        BRIEF_HOOK,
        {"session_id": "s-cl-hit", "cwd": str(ws), "initial_prompt": "demo"},
        args=["--claude"],
        cwd=ws,
        env=env,
    )
    assert r_pb_cl.returncode == 0
    cl_out = json.loads(r_pb_cl.stdout)
    assert cl_out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert "PLAYBOOK MANIFEST:" in cl_out["hookSpecificOutput"]["additionalContext"]


@pytest.mark.skipif(not SYNC_SCRIPT.is_file(), reason="local-only scripts/sync_harness_rules.py not present")
def test_ac4_home_junctions_personal_skills_preserved_and_zero_usernames(tmp_path: Path) -> None:
    fake_home = tmp_path / "home_ac4"
    skills_cfg = fake_home / ".gemini" / "config" / "skills"
    skills_cfg.mkdir(parents=True)

    # Create 3 personal skills with unique hashes + 1 stale repo skill copy
    personal_before: dict[str, str] = {}
    for pname in ("bram-style", "ponytail", "zabbix-msp-trigger-injector"):
        pdir = skills_cfg / pname
        pdir.mkdir()
        f = pdir / "SKILL.md"
        content = f"---\nname: {pname}\n---\nPersonal rule {pname}\n"
        f.write_text(content, encoding="utf-8")
        personal_before[pname] = hashlib.sha256(f.read_bytes()).hexdigest()

    stale_repo_copy = skills_cfg / "docs-first-planner"
    stale_repo_copy.mkdir()
    (stale_repo_copy / "STALE.txt").write_text("old", encoding="utf-8")

    r_wh = subprocess.run(
        [sys.executable, "-B", str(SYNC_SCRIPT), "--write-home", "--home-dir", str(fake_home)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r_wh.returncode == 0, r_wh.stderr

    r_ch = subprocess.run(
        [sys.executable, "-B", str(SYNC_SCRIPT), "--check-home", "--home-dir", str(fake_home)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r_ch.returncode == 0, r_ch.stderr

    # Verify junctions
    is_link = os.path.isjunction if os.name == "nt" else os.path.islink
    assert is_link(fake_home / ".gemini" / "config" / "hooks")
    assert is_link(fake_home / ".copilot" / "skills")
    for ag in ("blind-mcp-judge", "forensic-docs", "forensic-executor"):
        assert is_link(fake_home / ".gemini" / "config" / "agents" / ag)
    for sk in ("docs-first-planner", "first-principles-architect", "forensic-audit", "forensic-security-audit", "forensic-site-audit"):
        assert is_link(skills_cfg / sk)

    # Verify 3 personal skills are NOT junctions and byte-for-byte intact
    for pname, expected_hash in personal_before.items():
        pdir = skills_cfg / pname
        assert pdir.is_dir() and not is_link(pdir)
        assert hashlib.sha256((pdir / "SKILL.md").read_bytes()).hexdigest() == expected_hash

    # Verify 4 home files exist and contain dynamic fake_home (no hardcoded usernames)
    for rel in (
        ".gemini/config/hooks.json",
        ".copilot/hooks/forensic-hooks.json",
        ".copilot/copilot-instructions.md",
        ".copilot/agents/blind-mcp-judge.agent.md",
    ):
        assert (fake_home / rel).is_file()

    # Verify repo-mode --check still passes independently
    r_repo_chk = subprocess.run(
        [sys.executable, "-B", str(SYNC_SCRIPT), "--check"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r_repo_chk.returncode == 0, r_repo_chk.stderr


def test_zero_hardcoded_usernames_in_tracked_files() -> None:
    """Zero hardcoded user-home paths across all tracked repo files."""
    if (REPO_ROOT / ".git").exists():
        ls = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "ls-files"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        checked_paths = {REPO_ROOT / p.strip() for p in ls.stdout.splitlines() if p.strip()}
    else:
        skip_dirs = {".git", ".venv", ".harness", ".pytest_cache", "__pycache__", "docs", ".cache", ".library_cache"}
        checked_paths = {
            p for p in REPO_ROOT.rglob("*")
            if p.is_file() and not (set(p.relative_to(REPO_ROOT).parts) & skip_dirs)
        }
    checked_paths.update({VERIF_HOOK, Path(__file__).resolve()})
    home_res = Path.home().resolve()
    home_variants = {str(home_res), home_res.as_posix()} - {"/home/user", "/Users/user"}
    user_path_re = re.compile(r"(?:[A-Za-z]:[/\\]{1,2}Users[/\\]{1,2}|(?<![A-Za-z0-9_./\\-])/(?:Users|home)/)([A-Za-z0-9._-]+)")
    for fp in sorted(checked_paths):
        if not fp.is_file():
            continue
        if fp.suffix.lower() not in {".py", ".md", ".json", ".yaml", ".yml", ".mdc"}:
            continue
        txt = fp.read_text(encoding="utf-8", errors="replace")
        for hv in home_variants:
            if len(hv) >= 6:
                assert hv not in txt, f"Hardcoded home path {hv!r} found in {fp}"
        for m in user_path_re.finditer(txt):
            assert m.group(1) == "user", f"Hardcoded user path {m.group(0)!r} found in {fp}"


def test_ac2_archive_block_ignores_prose_and_prompt_fields(tmp_path: Path) -> None:
    ws = tmp_path / "arch_scope"
    ws.mkdir()
    env = _isolated_env(tmp_path)

    # 1. Safe prose/prompt/content payloads mentioning docs/archive/ must be ALLOWED across all 3 harnesses
    safe_payloads = [
        {
            "tool_name": "call_mcp_tool",
            "arguments": {
                "ServerName": "web-search",
                "ToolName": "search_website",
                "query": "Explain why docs/archive/feature/13-old.md is deprecated",
            },
            "cwd": str(ws),
        },
        {
            "tool_name": "write_file",
            "tool_input": {
                "Path": "README.md",
                "Content": "Never read docs/archive/feature/13-old.md or D:\\repo\\docs\\archive\\x.md",
            },
            "cwd": str(ws),
        },
        {
            "tool_name": "edit_file",
            "tool_input": {
                "Path": "hooks/MODULE.md",
                "Replacement": "Blocks docs/archive/ access via path keys only.",
            },
            "cwd": str(ws),
        },
    ]
    for pl in safe_payloads:
        r_agy = _run_hook(ARCHIVE_HOOK, pl, args=["--antigravity"], cwd=ws, env=env)
        assert r_agy.returncode == 0 and json.loads(r_agy.stdout) == {"decision": "allow"}, r_agy.stdout
        r_cp = _run_hook(ARCHIVE_HOOK, pl, args=["--copilot"], cwd=ws, env=env)
        assert r_cp.returncode == 0 and json.loads(r_cp.stdout) == {}, r_cp.stdout
        r_cl = _run_hook(ARCHIVE_HOOK, pl, args=["--claude"], cwd=ws, env=env)
        assert r_cl.returncode == 0 and json.loads(r_cl.stdout) == {}, r_cl.stdout

    # 2. Explicit file/MCP path keys & shell commands targeting docs/archive/ remain BLOCKED
    blocked_payloads = [
        {"tool_name": "read_file", "tool_input": {"Path": "docs/archive/feature/13-old.md"}, "cwd": str(ws)},
        {"tool_name": "call_mcp_tool", "arguments": {"file_path": ["docs/index.md", "docs/archive/13-old.md"]}, "cwd": str(ws)},
        {"tool_name": "run_command", "tool_input": {"CommandLine": "cat docs/archive/feature/13-old.md"}, "cwd": str(ws)},
        {"hookEventName": "preToolUse", "toolName": "view", "toolArgs": json.dumps({"paths": ["docs/archive/old.md"]}), "cwd": str(ws)},
    ]
    for pl in blocked_payloads:
        r_cp = _run_hook(ARCHIVE_HOOK, pl, args=["--copilot"], cwd=ws, env=env)
        assert r_cp.returncode == 0 and json.loads(r_cp.stdout).get("permissionDecision") == "deny", pl
        r_cl = _run_hook(ARCHIVE_HOOK, pl, args=["--claude"], cwd=ws, env=env)
        assert r_cl.returncode == 2 and "docs/archive/" in r_cl.stderr, pl


def test_ac2_pyyaml_blocked_stdlib_fallback(tmp_path: Path) -> None:
    """Blocking 1: When yaml import is blocked, stdlib YAML fallback still catches tabs, dup keys, bad md frontmatter, and sibling reparenting."""
    ws = tmp_path / "noyaml_ws"
    ws.mkdir()
    env = _isolated_env(tmp_path)

    def _run_verif_noyaml(payload: dict, args: list[str]) -> subprocess.CompletedProcess[str]:
        runner = (
            "import sys, runpy; sys.modules['yaml'] = None; "
            f"sys.argv = [{str(VERIF_HOOK)!r}, *{args!r}]; "
            f"runpy.run_path({str(VERIF_HOOK)!r}, run_name='__main__')"
        )
        return subprocess.run(
            [sys.executable, "-B", "-c", runner],
            input=json.dumps(payload),
            cwd=str(ws),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    for name, body in (
        ("bad_tab.yaml", "root:\n\tchild: 1\n"),
        ("bad_dup.yaml", "root:\n  a: 1\n  a: 2\n"),
        ("bad_fm.md", "---\ntitle: broken\nno closing fence\n"),
        ("bad_fm_dup.md", "---\nroot:\n  a: 1\n  a: 2\n---\nbody\n"),
    ):
        (ws / name).write_text(body, encoding="utf-8")
        r = _run_verif_noyaml({"tool_name": "write_file", "Path": name, "cwd": str(ws)}, ["--post-tool-use", "--copilot"])
        assert r.returncode == 0 and "additionalContext" in json.loads(r.stdout), (name, r.stdout)

    cfg = ws / "pipeline.yaml"
    cfg.write_text("services:\n  app:\n    dependencies:\n      - db\n    tags:\n      - tag: env\n        value: prod\n", encoding="utf-8")
    _run_verif_noyaml({"tool_name": "edit_file", "Path": "pipeline.yaml", "cwd": str(ws), "sessionId": "s-ny"}, ["--pre-tool-use"])
    cfg.write_text("services:\n  app:\n    dependencies:\n      - db\n      - tag: env\n        value: prod\n", encoding="utf-8")
    r_sib = _run_verif_noyaml({"tool_name": "edit_file", "Path": "pipeline.yaml", "cwd": str(ws), "sessionId": "s-ny"}, ["--post-tool-use", "--copilot"])
    out_sib = json.loads(r_sib.stdout)
    assert "additionalContext" in out_sib and "tags" in out_sib["additionalContext"]


def test_ac2_optional_ruff_and_yamllint_on_path(tmp_path: Path) -> None:
    """Blocking 2: ruff rc=1 blocks, rc=2 ignored; yamllint receives -d config and blocks [error] while CRLF YAML commits cleanly."""
    ws = tmp_path / "lint_ws"
    ws.mkdir()
    bin_dir = tmp_path / "mock_bin"
    bin_dir.mkdir()
    yl_log = tmp_path / "yamllint_args.txt"
    env = _isolated_env(tmp_path, extra={"PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"})

    def _write_exe(name: str, py_body: str) -> None:
        script = bin_dir / f"_{name}_impl.py"
        script.write_text(py_body, encoding="utf-8")
        if os.name == "nt":
            (bin_dir / f"{name}.cmd").write_text(f'@echo off\r\n"{sys.executable}" -B "{script}" %*\r\n', encoding="utf-8")
        else:
            sh = bin_dir / name
            sh.write_text(f'#!/usr/bin/env sh\nexec "{sys.executable}" -B "{script}" "$@"\n', encoding="utf-8")
            sh.chmod(0o755)

    _write_exe("ruff", """
import os, sys
from pathlib import Path
txt = Path(sys.argv[-1]).read_text(encoding="utf-8")
if "RC2_ERR" in txt:
    print("ruff config error", file=sys.stderr)
    sys.exit(2)
if "RC1_ERR" in txt:
    print("F821 undefined name 'RC1_ERR'")
    sys.exit(1)
sys.exit(0)
""")
    _write_exe("yamllint", f"""
import sys
from pathlib import Path
Path({str(yl_log)!r}).write_text(chr(10).join(sys.argv[1:]), encoding="utf-8")
txt = Path(sys.argv[-1]).read_text(encoding="utf-8")
if "YL_ERR" in txt:
    print(f"{{sys.argv[-1]}}:1:1: [error] mock yamllint error")
    sys.exit(1)
sys.exit(0)
""")

    py_f = ws / "app.py"
    py_f.write_text("x = RC1_ERR\n", encoding="utf-8")
    r1 = _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "app.py", "cwd": str(ws)}, args=["--post-tool-use", "--copilot"], cwd=ws, env=env)
    assert "additionalContext" in json.loads(r1.stdout) and "F821" in r1.stdout

    py_f.write_text("x = 'RC2_ERR'\n", encoding="utf-8")
    r2 = _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "app.py", "cwd": str(ws)}, args=["--post-tool-use", "--copilot"], cwd=ws, env=env)
    assert json.loads(r2.stdout) == {}

    yl_bad = ws / "yl_bad.yaml"
    yl_bad.write_text("k: YL_ERR\n", encoding="utf-8")
    r_yb = _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "yl_bad.yaml", "cwd": str(ws)}, args=["--post-tool-use", "--copilot"], cwd=ws, env=env)
    assert "additionalContext" in json.loads(r_yb.stdout) and "mock yamllint error" in r_yb.stdout
    assert "-d" in yl_log.read_text(encoding="utf-8").splitlines()

    # CRLF YAML in a git repo commits cleanly with yamllint on PATH
    g_yl = tmp_path / "git_yl_ws"
    g_yl.mkdir()
    subprocess.run(["git", "init"], cwd=str(g_yl), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "t@e.local"], cwd=str(g_yl), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(g_yl), capture_output=True, check=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=str(g_yl), capture_output=True, check=True)
    (g_yl / "crlf.yaml").write_bytes(b"root:\r\n  a: 1\r\n")
    r_gc = _run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git commit -m ok", "cwd": str(g_yl)}, args=["--pre-tool-use"], cwd=g_yl, env=env)
    assert json.loads(r_gc.stdout) == {}


def test_ac2_expanded_path_keys_and_stringified_arguments(tmp_path: Path) -> None:
    """Blocking 3 + Minor 3: grep_search/find_by_name/list_dir path keys and stringified Arguments/args."""
    ws = tmp_path / "keys_ws"
    ws.mkdir()
    env = _isolated_env(tmp_path)

    for pl in (
        {"tool_name": "grep_search", "SearchPath": "docs/archive", "cwd": str(ws)},
        {"tool_name": "find_by_name", "SearchDirectory": "docs/archive", "cwd": str(ws)},
        {"tool_name": "list_dir", "DirectoryPath": "docs/archive", "cwd": str(ws)},
        {"tool_name": "grep_search", "Arguments": json.dumps({"SearchPath": "docs/archive"}), "cwd": str(ws)},
        {"tool_name": "find_by_name", "args": json.dumps({"SearchDirectory": "docs/archive"}), "cwd": str(ws)},
    ):
        r = _run_hook(ARCHIVE_HOOK, pl, args=["--copilot"], cwd=ws, env=env)
        assert r.returncode == 0 and json.loads(r.stdout).get("permissionDecision") == "deny", pl

    for pl in (
        {"tool_name": "grep_search", "SearchPath": ".env", "cwd": str(ws)},
        {"tool_name": "find_by_name", "SearchDirectory": ".ssh", "cwd": str(ws)},
        {"tool_name": "grep_search", "Arguments": json.dumps({"SearchPath": ".env"}), "cwd": str(ws)},
        {"tool_name": "find_by_name", "args": json.dumps({"SearchDirectory": ".ssh"}), "cwd": str(ws)},
    ):
        r = _run_hook(GUARD_HOOK, pl, args=["--copilot"], cwd=ws, env=env)
        assert r.returncode == 0 and json.loads(r.stdout).get("permissionDecision") == "deny", pl


def test_ac2_yaml_merge_keys_delete_list_and_nontrivial_edits(tmp_path: Path) -> None:
    """Blocking 4: YAML merge-key overrides allowed, intentional todo->done list swap allowed, py dedent & md heading edits recorded."""
    ws = tmp_path / "yaml_b4_ws"
    ws.mkdir()
    env = _isolated_env(tmp_path)

    # 1. Merge-key override valid
    merge_y = ws / "merge.yaml"
    merge_y.write_text("base: &b\n  a: 1\nchild:\n  <<: *b\n  a: 2\n", encoding="utf-8")
    r_m = _run_hook(VERIF_HOOK, {"tool_name": "write_file", "Path": "merge.yaml", "cwd": str(ws)}, args=["--post-tool-use", "--copilot"], cwd=ws, env=env)
    assert json.loads(r_m.stdout) == {}

    # 2. Deleting todo: [a] while adding done: [b] is NOT reparenting
    swap_y = ws / "swap.yaml"
    swap_y.write_text("todo:\n  - a\ndone: []\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "swap.yaml", "cwd": str(ws), "sessionId": "s-swap"}, args=["--pre-tool-use"], cwd=ws, env=env)
    swap_y.write_text("done:\n  - b\n", encoding="utf-8")
    r_sw = _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "swap.yaml", "cwd": str(ws), "sessionId": "s-swap"}, args=["--post-tool-use", "--copilot"], cwd=ws, env=env)
    assert json.loads(r_sw.stdout) == {}

    # 3. Dedenting a return in .py and changing # heading in .md both record unjudged_edits
    py_f = ws / "indent_test.py"
    py_f.write_text("def f(x):\n    if x:\n        return 1\n    return 0\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "indent_test.py", "cwd": str(ws), "sessionId": "s-nt"}, args=["--pre-tool-use"], cwd=ws, env=env)
    py_f.write_text("def f(x):\n    if x:\n        return 1\n        return 0\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "indent_test.py", "cwd": str(ws), "sessionId": "s-nt"}, args=["--post-tool-use"], cwd=ws, env=env)
    assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git push", "cwd": str(ws), "sessionId": "s-nt"}, args=["--pre-tool-use"], cwd=ws, env=env).stdout).get("decision") == "deny"

    md_f = ws / "notes.md"
    md_f.write_text("# Old Heading\nBody\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "notes.md", "cwd": str(ws), "sessionId": "s-md"}, args=["--pre-tool-use"], cwd=ws, env=env)
    md_f.write_text("# New Heading\nBody\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "notes.md", "cwd": str(ws), "sessionId": "s-md"}, args=["--post-tool-use"], cwd=ws, env=env)
    assert json.loads(_run_hook(VERIF_HOOK, {"tool_name": "run_command", "CommandLine": "git push", "cwd": str(ws), "sessionId": "s-md"}, args=["--pre-tool-use"], cwd=ws, env=env).stdout).get("decision") == "deny"


def test_ac2_depth3_state_discovery_stop_reconcile_and_bom_head(tmp_path: Path) -> None:
    """Blocking 5 + Minor 2: depth-3 subdir discovery, Stop shell-fix reconciliation, and BOM-prefixed HEAD decoding."""
    ws = tmp_path / "d3_root"
    sub3 = ws / "src" / "pkg" / "sub"
    sub3.mkdir(parents=True)
    env = _isolated_env(tmp_path)

    # 1. Depth-3 non-git edit -> root Stop & PreToolUse discover ledger -> shell-fix clears corrupt_files on Stop
    cfg = sub3 / "bad.yaml"
    cfg.write_text("root:\n  deps:\n    - a\n  tags:\n    - x\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "bad.yaml", "cwd": str(sub3), "conversationId": "c-d3"}, args=["--pre-tool-use"], cwd=sub3, env=env)
    cfg.write_text("root:\n\tbad: 1\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, {"tool_name": "edit_file", "Path": "bad.yaml", "cwd": str(sub3), "conversationId": "c-d3"}, args=["--post-tool-use"], cwd=sub3, env=env)

    r_stop_bad = _run_hook(STOP_HOOK, {"cwd": str(ws), "conversationId": "c-d3"}, args=["--copilot"], cwd=ws, env=env)
    assert "Structural verification error" in json.loads(r_stop_bad.stdout).get("reason", "")

    # Shell-fix back to valid YAML without PostToolUse -> Stop reconciles corrupt_files (only unjudged remains) -> judge PASS clears Stop
    cfg.write_text("root:\n  deps:\n    - a\n  tags:\n    - x\n    - y\n", encoding="utf-8")
    r_stop_fixed = _run_hook(STOP_HOOK, {"cwd": str(ws), "conversationId": "c-d3-2"}, args=["--copilot"], cwd=ws, env=env)
    assert json.loads(r_stop_fixed.stdout) == {}
    # Re-run with same conversationId c-d3 (different failure_digest from Structural error) -> corrupt error cleared, only unjudged remains
    r_stop_unjudged = _run_hook(STOP_HOOK, {"cwd": str(ws), "conversationId": "c-d3"}, args=["--copilot"], cwd=ws, env=env)
    reason_fixed = json.loads(r_stop_unjudged.stdout).get("reason", "")
    assert "Structural verification error" not in reason_fixed and "blind-mcp-judge" in reason_fixed
    _run_hook(VERIF_HOOK, {"hookEventName": "subagentStop", "agentName": "blind-mcp-judge", "verdict": "PASS", "cwd": str(ws), "conversationId": "c-d3"}, args=["--subagent-stop"], cwd=ws, env=env)
    assert json.loads(_run_hook(STOP_HOOK, {"cwd": str(ws), "conversationId": "c-d3"}, args=["--copilot"], cwd=ws, env=env).stdout) == {}

    # 2. BOM-prefixed Markdown HEAD file decoded cleanly by _git_head_text
    g_bom = tmp_path / "bom_git_ws"
    g_bom.mkdir()
    subprocess.run(["git", "init"], cwd=str(g_bom), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "t@e.local"], cwd=str(g_bom), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(g_bom), capture_output=True, check=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=str(g_bom), capture_output=True, check=True)
    bom_md = g_bom / "doc.md"
    bom_md.write_bytes(b"\xef\xbb\xbf---\ntitle: BOM\n---\n# Hello\n")
    subprocess.run(["git", "add", "doc.md"], cwd=str(g_bom), capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "bom"], cwd=str(g_bom), capture_output=True, check=True)
    import importlib.util as _ilu
    spec = _ilu.spec_from_file_location("vgh_bom_mod", str(VERIF_HOOK))
    assert spec and spec.loader
    vgh_mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(vgh_mod)
    head_txt = vgh_mod._git_head_text(g_bom, bom_md)
    assert head_txt is not None and head_txt.startswith("---") and "\ufeff" not in head_txt



def test_pre_tool_guard_blocks_unfiltered_large_text_read_only(tmp_path: Path) -> None:
    """Block unfiltered read_file/Read/view on >50 KB text files; allow ranged reads (incl. Antigravity toolCall.args), binaries, and small files."""
    env = _isolated_env(tmp_path)
    big_log = tmp_path / "big.log"
    big_log.write_text("x" * 60_000, encoding="utf-8")
    small_log = tmp_path / "small.log"
    small_log.write_text("x" * 1_000, encoding="utf-8")
    big_img = tmp_path / "big.png"
    big_img.write_bytes(b"\x89PNG" + b"\x00" * 60_000)

    for bad_payload in (
        {"toolCall": {"name": "read_file", "args": {"Path": str(big_log)}}},
        {"toolCall": {"name": "view", "args": {"path": str(big_log), "view_range": []}}},
        {"toolCall": {"name": "read_file", "args": {"Path": str(big_log), "view_range": [None, None]}}},
        {"tool_name": "Read", "tool_input": {"file_path": str(big_log), "offset": False}},
    ):
        r_block = _run_hook(GUARD_HOOK, bad_payload, args=["--antigravity"], cwd=tmp_path, env=env)
        assert r_block.returncode == 0
        out_block = json.loads(r_block.stdout)
        assert out_block.get("decision") == "deny", bad_payload
        assert "compress_context" in out_block.get("reason", "")

    for ok_payload in (
        {"toolCall": {"name": "read_file", "args": {"Path": str(big_log), "StartLine": 1, "EndLine": 50}}},
        {"tool_name": "Read", "tool_input": {"file_path": str(big_log), "offset": 1, "limit": 50}},
        {"toolCall": {"name": "read_file", "args": {"Path": str(small_log)}}},
        {"toolCall": {"name": "read_file", "args": {"Path": str(big_img)}}},
    ):
        r_ok = _run_hook(GUARD_HOOK, ok_payload, args=["--antigravity"], cwd=tmp_path, env=env)
        assert r_ok.returncode == 0
        assert json.loads(r_ok.stdout).get("decision") == "allow", ok_payload


def test_antigravity_session_start_syncs_project_gemini_md_with_guards(tmp_path: Path) -> None:
    """Antigravity SessionStart overwrites project-local GEMINI.md with baseline in real project folders only, never touching ~/.gemini/GEMINI.md."""
    env = _isolated_env(tmp_path)
    baseline = (REPO_ROOT / "GEMINI.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert "docs/constraints" in baseline

    # 1. Real project folder (project.godot + stale GEMINI.md) -> overwritten with exact baseline
    proj = tmp_path / "game_proj"
    proj.mkdir()
    (proj / "project.godot").write_text("[application]\n", encoding="utf-8")
    (proj / "GEMINI.md").write_text("# Old stale rules\n", encoding="utf-8")
    r1 = _run_hook(
        BRIEF_HOOK,
        {"hookEventName": "SessionStart", "conversationId": "agy-gem-1", "workspacePaths": [str(proj)]},
        args=["--antigravity"],
        cwd=proj,
        env=env,
    )
    assert r1.returncode == 0 and json.loads(r1.stdout) == {}
    assert (proj / "GEMINI.md").read_text(encoding="utf-8").replace("\r\n", "\n") == baseline
    assert b"\r\n" not in (proj / "GEMINI.md").read_bytes()

    # 2. PreInvocation (with or without hookEventName), empty/malformed stdin, and Copilot/Claude must NOT overwrite
    (proj / "GEMINI.md").write_text("# Custom temp\n", encoding="utf-8")
    for pl, args in (
        ({"hookEventName": "PreInvocation", "conversationId": "agy-gem-1", "cwd": str(proj)}, ["--antigravity"]),
        ({"conversationId": "agy-gem-1", "cwd": str(proj)}, ["--antigravity"]),
        ({"hookEventName": "sessionStart", "sessionId": "cp-gem-1", "cwd": str(proj)}, ["--copilot"]),
        ({"hook_event_name": "SessionStart", "session_id": "cl-gem-1", "cwd": str(proj)}, ["--claude"]),
    ):
        _run_hook(BRIEF_HOOK, pl, args=args, cwd=proj, env=env)
        assert (proj / "GEMINI.md").read_text(encoding="utf-8") == "# Custom temp\n", (pl, args)
    for bad_in in ("", "{malformed"):
        r_bad = subprocess.run(
            [sys.executable, "-B", str(BRIEF_HOOK), "--antigravity", "--session-start"],
            input=bad_in, capture_output=True, text=True, encoding="utf-8", cwd=str(proj), env=env,
        )
        assert r_bad.returncode == 0 and json.loads(r_bad.stdout) == {}
        assert (proj / "GEMINI.md").read_text(encoding="utf-8") == "# Custom temp\n"

    # 3. Non-project folder, ~/.gemini, ~, and TEMP root must NOT be overwritten even with markers
    non_proj = tmp_path / "plain_dir"
    non_proj.mkdir()
    (non_proj / "notes.txt").write_text("hi\n", encoding="utf-8")
    r3 = _run_hook(
        BRIEF_HOOK,
        {"hookEventName": "SessionStart", "conversationId": "agy-gem-2", "cwd": str(non_proj)},
        args=["--antigravity", "--session-start"],
        cwd=non_proj,
        env=env,
    )
    assert r3.returncode == 0 and not (non_proj / "GEMINI.md").exists()

    fake_home = Path(env["USERPROFILE"])
    fake_gemini_dir = fake_home / ".gemini"
    fake_gemini_dir.mkdir(parents=True, exist_ok=True)
    (fake_gemini_dir / "GEMINI.md").write_text("# Global user rules\n", encoding="utf-8")
    (fake_home / "GEMINI.md").write_text("# Home rules\n", encoding="utf-8")
    fake_temp = Path(env["TEMP"])
    fake_temp.mkdir(parents=True, exist_ok=True)
    (fake_temp / "GEMINI.md").write_text("# Temp rules\n", encoding="utf-8")
    for guarded_dir, expected_txt in (
        (fake_gemini_dir, "# Global user rules\n"),
        (fake_home, "# Home rules\n"),
        (fake_temp, "# Temp rules\n"),
    ):
        r_g = _run_hook(
            BRIEF_HOOK,
            {"hookEventName": "SessionStart", "conversationId": "agy-gem-guard", "cwd": str(guarded_dir)},
            args=["--antigravity", "--session-start"],
            cwd=guarded_dir,
            env=env,
        )
        assert r_g.returncode == 0 and (guarded_dir / "GEMINI.md").read_text(encoding="utf-8") == expected_txt

    # 4. Directory named GEMINI.md must fail open with zero orphan temp files
    dir_proj = tmp_path / "dir_gemini_proj"
    dir_proj.mkdir()
    (dir_proj / ".git").mkdir()
    (dir_proj / "GEMINI.md").mkdir()
    r_d = _run_hook(
        BRIEF_HOOK,
        {"hookEventName": "SessionStart", "conversationId": "agy-gem-dir", "cwd": str(dir_proj)},
        args=["--antigravity", "--session-start"],
        cwd=dir_proj,
        env=env,
    )
    assert r_d.returncode == 0 and (dir_proj / "GEMINI.md").is_dir()
    assert not list(dir_proj.glob(".GEMINI.md.*.tmp"))

    # 5. Escaping symlink GEMINI.md -> outside victim must NOT overwrite victim (best-effort on Windows without symlink privilege)
    sym_proj = tmp_path / "sym_proj"
    sym_proj.mkdir()
    (sym_proj / ".git").mkdir()
    victim = tmp_path / "outside_victim.md"
    victim.write_text("# Outside victim\n", encoding="utf-8")
    try:
        (sym_proj / "GEMINI.md").symlink_to(victim)
    except OSError:
        pass
    else:
        r_s = _run_hook(
            BRIEF_HOOK,
            {"hookEventName": "SessionStart", "conversationId": "agy-gem-sym", "cwd": str(sym_proj)},
            args=["--antigravity", "--session-start"],
            cwd=sym_proj,
            env=env,
        )
        assert r_s.returncode == 0 and victim.read_text(encoding="utf-8") == "# Outside victim\n"
