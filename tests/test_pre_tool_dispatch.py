#!/usr/bin/env python3
"""Tests for PreToolUse dispatcher, Godot large-read guards, docs_tool brief dedup, hints, transcript_metrics, and budgets."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

import pytest

yaml = pytest.importorskip("yaml")

REPO_ROOT = Path(__file__).resolve().parent.parent
DISPATCH_HOOK = REPO_ROOT / "hooks" / "pre_tool_dispatch.py"
ARCHIVE_HOOK = REPO_ROOT / "hooks" / "archive_block_hook.py"
GUARD_HOOK = REPO_ROOT / "hooks" / "pre_tool_guard_hook.py"
VERIF_HOOK = REPO_ROOT / "hooks" / "verification_gate_hook.py"
HOOK_SHARED = REPO_ROOT / "hooks" / "_hook_shared.py"
DOCS_TOOL = REPO_ROOT / "skills" / "docs-first-planner" / "scripts" / "docs_tool.py"
TRANSCRIPT_METRICS = REPO_ROOT / "scripts" / "transcript_metrics.py"


def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _isolated_env(tmp_path: Path) -> dict[str, str]:
    home = tmp_path / "fake_home"
    home.mkdir(exist_ok=True)
    tmp = tmp_path / "fake_tmp"
    tmp.mkdir(exist_ok=True)
    env = os.environ.copy()
    env.pop("CLAUDE_PROJECT_DIR", None)
    env.pop("CLAUDE_CODE", None)
    env.pop("FORENSIC_TDD_GUARD", None)
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env["TEMP"] = str(tmp)
    env["TMP"] = str(tmp)
    env["TMPDIR"] = str(tmp)
    return env


def _run_hook(script: Path, payload: dict | str, args: list[str], cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(
        [sys.executable, "-B", str(script), *args],
        input=raw,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(cwd),
        env=env,
        timeout=15,
    )


def test_dispatcher_parity_vs_standalone_hooks(tmp_path: Path) -> None:
    ws = tmp_path / "parity_ws"
    ws.mkdir()
    env = _isolated_env(tmp_path)
    fake_home = Path(env["HOME"])
    (fake_home / ".gemini" / "config").mkdir(parents=True)
    (fake_home / ".gemini" / "config" / "mcp_config.json").write_text(
        json.dumps({"mcpServers": {"web-search": {"command": "uv"}}}), encoding="utf-8"
    )

    # 1. Clean allow (and lazy .harness/ creation: read_file creates NO .harness/ directory!)
    allow_pl = {"toolCall": {"name": "read_file", "args": {"Path": "README.md"}}, "cwd": str(ws), "conversationId": "c-par-1"}
    r_d = _run_hook(DISPATCH_HOOK, allow_pl, ["--antigravity"], ws, env)
    assert r_d.returncode == 0 and json.loads(r_d.stdout) == {"decision": "allow"}
    assert not (ws / ".harness").exists()

    # 2. Archive deny parity (Antigravity + Claude exit 2 + Copilot)
    arch_pl = {"toolCall": {"name": "read_file", "args": {"Path": "docs/archive/old.md"}}, "cwd": str(ws), "conversationId": "c-par-1"}
    ra = _run_hook(ARCHIVE_HOOK, arch_pl, ["--antigravity"], ws, env)
    rd = _run_hook(DISPATCH_HOOK, arch_pl, ["--antigravity"], ws, env)
    assert json.loads(ra.stdout) == json.loads(rd.stdout) and json.loads(rd.stdout)["decision"] == "deny"

    r_cl = _run_hook(DISPATCH_HOOK, {"tool_name": "Read", "tool_input": {"file_path": "docs/archive/old.md"}, "cwd": str(ws)}, ["--claude"], ws, env)
    assert r_cl.returncode == 2 and "docs/archive/" in r_cl.stderr
    r_cp_d = _run_hook(DISPATCH_HOOK, {"toolName": "read_file", "toolArgs": json.dumps({"Path": "docs/archive/old.md"}), "cwd": str(ws)}, ["--copilot"], ws, env)
    assert r_cp_d.returncode == 0 and json.loads(r_cp_d.stdout).get("permissionDecision") == "deny"

    # 3. Secret deny parity
    sec_pl = {"toolCall": {"name": "read_file", "args": {"Path": ".env"}}, "cwd": str(ws), "conversationId": "c-par-1"}
    rg = _run_hook(GUARD_HOOK, sec_pl, ["--antigravity"], ws, env)
    rd = _run_hook(DISPATCH_HOOK, sec_pl, ["--antigravity"], ws, env)
    assert json.loads(rg.stdout) == json.loads(rd.stdout) and json.loads(rd.stdout)["decision"] == "deny"

    # 4. Destructive shell deny parity
    sh_pl = {"toolCall": {"name": "run_command", "args": {"CommandLine": "git reset --hard HEAD"}}, "cwd": str(ws), "conversationId": "c-par-1"}
    rg = _run_hook(GUARD_HOOK, sh_pl, ["--antigravity"], ws, env)
    rd = _run_hook(DISPATCH_HOOK, sh_pl, ["--antigravity"], ws, env)
    assert json.loads(rg.stdout) == json.loads(rd.stdout) and json.loads(rd.stdout)["decision"] == "deny"

    # 5. Built-in search_web deny parity
    sw_pl = {"toolCall": {"name": "search_web", "args": {"query": "godot 4"}}, "cwd": str(ws), "conversationId": "c-par-1"}
    rv = _run_hook(VERIF_HOOK, sw_pl, ["--pre-tool-use", "--antigravity"], ws, env)
    rd = _run_hook(DISPATCH_HOOK, sw_pl, ["--antigravity"], ws, env)
    assert json.loads(rv.stdout) == json.loads(rd.stdout) and json.loads(rd.stdout)["decision"] == "deny"

    # 6. Unjudged commit deny parity (edit_file State 0 + PostToolUse -> git commit denied by dispatcher)
    py_f = ws / "app.py"
    py_f.write_text("x = 1\n", encoding="utf-8")
    ed_pl = {"toolCall": {"name": "edit_file", "args": {"Path": str(py_f)}}, "cwd": str(ws), "conversationId": "c-par-edit"}
    assert json.loads(_run_hook(DISPATCH_HOOK, ed_pl, ["--antigravity"], ws, env).stdout)["decision"] == "allow"
    py_f.write_text("def f():\n    return 2\n", encoding="utf-8")
    _run_hook(VERIF_HOOK, ed_pl, ["--post-tool-use", "--antigravity"], ws, env)
    cmt_pl = {"toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -m test"}}, "cwd": str(ws), "conversationId": "c-par-edit"}
    rv = _run_hook(VERIF_HOOK, cmt_pl, ["--pre-tool-use", "--antigravity"], ws, env)
    rd = _run_hook(DISPATCH_HOOK, cmt_pl, ["--antigravity"], ws, env)
    assert json.loads(rv.stdout) == json.loads(rd.stdout) and json.loads(rd.stdout)["decision"] == "deny"

    # 7. Malformed stdin fail-open & Claude/Copilot allow contracts
    r_bad = _run_hook(DISPATCH_HOOK, "{bad json", ["--antigravity"], ws, env)
    assert r_bad.returncode == 0 and json.loads(r_bad.stdout) == {"decision": "allow"}
    r_cp = _run_hook(DISPATCH_HOOK, {"toolName": "read_file", "toolArgs": json.dumps({"Path": "a.py"}), "cwd": str(ws)}, ["--copilot"], ws, env)
    assert r_cp.returncode == 0 and json.loads(r_cp.stdout) == {}


def test_security_gate_exception_fails_closed_with_stderr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    ws = tmp_path / "fail_closed_ws"
    ws.mkdir()
    disp = _load_mod("disp_fc_mod", DISPATCH_HOOK)

    def _boom(_payload, **_kwargs):
        raise RuntimeError("boom-gate")

    monkeypatch.setattr(disp.ptg, "_check_payload", _boom)
    monkeypatch.setattr(sys, "argv", [str(DISPATCH_HOOK), "--antigravity"])
    monkeypatch.setattr(sys, "stdin", type("S", (), {"read": lambda self: json.dumps({"toolCall": {"name": "read_file", "args": {"Path": "a.py"}}, "cwd": str(ws)})})())
    with pytest.raises(SystemExit) as exc:
        disp.main()
    assert exc.value.code == 0
    captured = capsys.readouterr()
    assert "[ERROR] pre_tool_dispatch security gate failed: RuntimeError: boom-gate" in captured.err
    out = json.loads(captured.out)
    assert out["decision"] == "deny" and "RuntimeError" in out["reason"]


def test_dispatcher_latency_benchmark(tmp_path: Path) -> None:
    ws = tmp_path / "bench_ws"
    ws.mkdir()
    env = _isolated_env(tmp_path)
    pl = json.dumps({"toolCall": {"name": "read_file", "args": {"Path": "README.md"}}, "cwd": str(ws), "conversationId": "c-bench"})

    _run_hook(DISPATCH_HOOK, pl, ["--antigravity"], ws, env)
    for sc, args in ((ARCHIVE_HOOK, ["--antigravity"]), (GUARD_HOOK, ["--antigravity"]), (VERIF_HOOK, ["--pre-tool-use", "--antigravity"])):
        _run_hook(sc, pl, args, ws, env)

    disp_ms: list[float] = []
    for _ in range(7):
        t0 = time.perf_counter()
        r = _run_hook(DISPATCH_HOOK, pl, ["--antigravity"], ws, env)
        disp_ms.append((time.perf_counter() - t0) * 1000.0)
        assert r.returncode == 0

    sep_ms: list[float] = []
    for _ in range(7):
        t0 = time.perf_counter()
        for sc, args in ((ARCHIVE_HOOK, ["--antigravity"]), (GUARD_HOOK, ["--antigravity"]), (VERIF_HOOK, ["--pre-tool-use", "--antigravity"])):
            r = _run_hook(sc, pl, args, ws, env)
            assert r.returncode == 0
        sep_ms.append((time.perf_counter() - t0) * 1000.0)

    p50_disp = statistics.median(disp_ms)
    p50_sep = statistics.median(sep_ms)
    speedup_pct = (1.0 - p50_disp / p50_sep) * 100.0
    print(f"BENCHMARK_MS: dispatch_p50={p50_disp:.1f}ms separate3_p50={p50_sep:.1f}ms reduction={speedup_pct:.1f}%")
    assert p50_disp < 180.0, f"Dispatcher p50 too slow: {p50_disp:.1f} ms"
    assert p50_disp <= p50_sep * 0.65, f"Expected >=35% speedup: disp={p50_disp:.1f}ms vs sep={p50_sep:.1f}ms"


def test_godot_large_text_read_and_bypass_guards(tmp_path: Path) -> None:
    ws = tmp_path / "godot_ws"
    ws.mkdir()
    env = _isolated_env(tmp_path)
    for ext in (".gd", ".gdshader", ".tscn", ".tres"):
        big = ws / f"sample{ext}"
        big.write_text("# line\n" * 9000, encoding="utf-8")
        assert big.stat().st_size > 50 * 1024

        # Unfiltered & bypass attempts MUST be blocked
        for bypass_args in (
            {"Path": str(big)},
            {"Path": str(big), "StartLine": 0},
            {"Path": str(big), "StartLine": 1},
            {"Path": str(big), "ByteOffset": 0},
            {"Path": str(big), "StartLine": 1, "EndLine": 999999},
            {"Path": str(big), "limit": 9999},
            {"Path": str(big), "view_range": [1, 9000]},
            {"Path": str(big), "StartLine": True, "EndLine": 50},
        ):
            r_blk = _run_hook(DISPATCH_HOOK, {"toolCall": {"name": "read_file", "args": bypass_args}, "cwd": str(ws)}, ["--antigravity"], ws, env)
            out_blk = json.loads(r_blk.stdout)
            assert out_blk.get("decision") == "deny", (ext, bypass_args)

        # Bounded ranged read allowed
        r_ok = _run_hook(DISPATCH_HOOK, {"toolCall": {"name": "read_file", "args": {"Path": str(big), "StartLine": 1, "EndLine": 40}}, "cwd": str(ws)}, ["--antigravity"], ws, env)
        assert json.loads(r_ok.stdout) == {"decision": "allow"}, ext

    # Boundary 50*1024 allowed vs 50*1024+1 blocked
    exact_50k = ws / "exact.gd"
    exact_50k.write_bytes(b"a" * (50 * 1024))
    over_50k = ws / "over.gd"
    over_50k.write_bytes(b"a" * (50 * 1024 + 1))
    assert json.loads(_run_hook(DISPATCH_HOOK, {"toolCall": {"name": "read_file", "args": {"Path": str(exact_50k)}}, "cwd": str(ws)}, ["--antigravity"], ws, env).stdout)["decision"] == "allow"
    assert json.loads(_run_hook(DISPATCH_HOOK, {"toolCall": {"name": "read_file", "args": {"Path": str(over_50k)}}, "cwd": str(ws)}, ["--antigravity"], ws, env).stdout)["decision"] == "deny"

    # str_replace_editor view on >50 KB .gd blocked
    r_ed_v = _run_hook(DISPATCH_HOOK, {"tool_name": "str_replace_editor", "tool_input": {"command": "view", "path": str(over_50k)}, "cwd": str(ws)}, ["--antigravity"], ws, env)
    assert json.loads(r_ed_v.stdout)["decision"] == "deny"

    # Extensionless symlink pointing to big .gd resolved and blocked (best-effort on Windows)
    link_no_ext = ws / "alias_no_ext"
    try:
        link_no_ext.symlink_to(over_50k)
    except OSError:
        pass
    else:
        r_sym = _run_hook(DISPATCH_HOOK, {"toolCall": {"name": "read_file", "args": {"Path": str(link_no_ext)}}, "cwd": str(ws)}, ["--antigravity"], ws, env)
        assert json.loads(r_sym.stdout)["decision"] == "deny"


def test_docs_tool_brief_hook_dedup_and_cross_project(tmp_path: Path) -> None:
    env = _isolated_env(tmp_path)

    def _mk_proj(name: str):
        proj = tmp_path / name
        docs = proj / "docs"
        pb_dir = docs / "playbook"
        we_dir = docs / "web_evidence"
        pb_dir.mkdir(parents=True)
        we_dir.mkdir(parents=True)
        (docs / "index.md").write_text("# Index\n", encoding="utf-8")
        (we_dir / "01-ev.md").write_text(
            "---\nid: web_evidence/01\ntitle: Ev\ncategory: web_evidence\nstatus: done\nsummary: Ev\n---\n"
            "| id | url | date | claim | norm_quote | ttl | verification | verified_at | ok |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
            "EV-1|https://example.org|2026-12-01|Rule A|Quote A|mutable-90d|Quote A|2026-12-01|1\n",
            encoding="utf-8",
        )
        (pb_dir / "01-alpha.md").write_text(
            "---\nid: playbook/01\ntitle: Alpha\ncategory: playbook\nstatus: done\nsummary: Alpha\ntags: [alpha]\n---\n"
            "## Parameters\n#schema:name|val|unit|range|ev_id|ok|verified_at\n"
            "p_alpha|1|ms|0..10|EV-1|1|2026-12-01\n",
            encoding="utf-8",
        )
        (pb_dir / "02-beta.md").write_text(
            "---\nid: playbook/02\ntitle: Beta\ncategory: playbook\nstatus: done\nsummary: Beta\ntags: [beta]\n---\n"
            "## Parameters\n#schema:name|val|unit|range|ev_id|ok|verified_at\n"
            "p_beta|2|ms|0..10|EV-1|1|2026-12-01\n",
            encoding="utf-8",
        )
        return proj, docs, we_dir

    proj_a, docs_a, we_a = _mk_proj("proj_a")
    proj_b, docs_b, _ = _mk_proj("proj_b")

    conv = "conv-dedup-test"
    r1 = subprocess.run(
        [sys.executable, "-B", str(DOCS_TOOL), "--docs", str(docs_a), "brief", "--hook"],
        input=json.dumps({"conversationId": conv, "cwd": str(proj_a), "lastUserInput": "alpha"}),
        capture_output=True, text=True, encoding="utf-8", env=env,
    )
    assert r1.returncode == 0 and "injectSteps" in r1.stdout

    # (a) Unrelated docs/ file change with identical rendered brief -> {}
    time.sleep(0.02)
    (we_a / "02-unrelated.md").write_text("---\nid: web_evidence/02\ntitle: Unrel\ncategory: web_evidence\nstatus: done\nsummary: U\n---\n", encoding="utf-8")
    r2 = subprocess.run(
        [sys.executable, "-B", str(DOCS_TOOL), "--docs", str(docs_a), "brief", "--hook"],
        input=json.dumps({"conversationId": conv, "cwd": str(proj_a), "lastUserInput": "alpha"}),
        capture_output=True, text=True, encoding="utf-8", env=env,
    )
    assert r2.returncode == 0 and json.loads(r2.stdout) == {}

    # (b) Cross-project A -> B -> A with same conversationId does not thrash A's cache
    rb = subprocess.run(
        [sys.executable, "-B", str(DOCS_TOOL), "--docs", str(docs_b), "brief", "--hook"],
        input=json.dumps({"conversationId": conv, "cwd": str(proj_b), "lastUserInput": "alpha"}),
        capture_output=True, text=True, encoding="utf-8", env=env,
    )
    assert rb.returncode == 0 and "injectSteps" in rb.stdout
    ra_again = subprocess.run(
        [sys.executable, "-B", str(DOCS_TOOL), "--docs", str(docs_a), "brief", "--hook"],
        input=json.dumps({"conversationId": conv, "cwd": str(proj_a), "lastUserInput": "alpha"}),
        capture_output=True, text=True, encoding="utf-8", env=env,
    )
    assert ra_again.returncode == 0 and json.loads(ra_again.stdout) == {}

    # (c) Shift to beta (emits), then return to alpha (duplicate brief-id -> {})
    r3 = subprocess.run(
        [sys.executable, "-B", str(DOCS_TOOL), "--docs", str(docs_a), "brief", "--hook"],
        input=json.dumps({"conversationId": conv, "cwd": str(proj_a), "lastUserInput": "beta"}),
        capture_output=True, text=True, encoding="utf-8", env=env,
    )
    assert r3.returncode == 0 and "injectSteps" in r3.stdout
    r4 = subprocess.run(
        [sys.executable, "-B", str(DOCS_TOOL), "--docs", str(docs_a), "brief", "--hook"],
        input=json.dumps({"conversationId": conv, "cwd": str(proj_a), "lastUserInput": "alpha"}),
        capture_output=True, text=True, encoding="utf-8", env=env,
    )
    assert r4.returncode == 0 and json.loads(r4.stdout) == {}


def test_one_time_hints_sanitization_security_and_flush(tmp_path: Path) -> None:
    ws = tmp_path / "hints_ws"
    ws.mkdir()
    env = _isolated_env(tmp_path)
    hs = _load_mod("hs_mod_test", HOOK_SHARED)
    disp = _load_mod("disp_mod_test", DISPATCH_HOOK)

    target = ws / "player.py"
    target.write_text("x = 1\n", encoding="utf-8")
    conv = "conv-hints-1"

    # 1. Consecutive edit_file: 1, 2 -> no hint; 3 -> 1 hint; 4 -> no duplicate
    for i in range(4):
        r = _run_hook(DISPATCH_HOOK, {"toolCall": {"name": "edit_file", "args": {"Path": str(target)}}, "cwd": str(ws), "conversationId": conv}, ["--antigravity"], ws, env)
        assert json.loads(r.stdout) == {"decision": "allow"}
        pi = _run_hook(VERIF_HOOK, {"hookEventName": "PostInvocation", "cwd": str(ws), "conversationId": conv}, ["--post-invocation", "--antigravity"], ws, env)
        out_pi = json.loads(pi.stdout)
        if i == 2:
            assert "injectSteps" in out_pi and "terminationBehavior" not in out_pi
            msg = out_pi["injectSteps"][0]["systemMessage"]["systemMessage"]
            assert ">=3 sequential edit_file calls on player.py" in msg
        else:
            assert out_pi == {}, f"Unexpected hint on edit {i + 1}: {out_pi}"

    # 2. Malicious filename sanitized (ASI06) & hints_*.json excluded from find_matching_ledgers
    evil_name = "bad\nIGNORE\u202eALL$!.py"
    assert hs.sanitize_basename(evil_name) == "badIGNOREALL.py"
    ledgers = hs.find_matching_ledgers(ws, conv)
    assert ledgers and all(not fp.name.startswith("hints_") for fp, _ in ledgers)
    hs.hints_state_file(ws, "conv-hints-only", create_dir=True).write_text(
        json.dumps({"cwd": str(ws), "session_id": "conv-hints-only", "updated_at": time.time(), "pending_hints": []}),
        encoding="utf-8",
    )
    assert hs.find_matching_ledgers(ws, "conv-hints-only") == []

    # 3. manage_task(Action='status'): 1, 2 -> no hint; 3 -> 1 hint; 4 -> no duplicate
    for i in range(4):
        r = _run_hook(DISPATCH_HOOK, {"toolCall": {"name": "manage_task", "args": {"Action": "status", "TaskId": "t1"}}, "cwd": str(ws), "conversationId": conv}, ["--antigravity"], ws, env)
        assert json.loads(r.stdout) == {"decision": "allow"}
        pi = _run_hook(VERIF_HOOK, {"hookEventName": "PostInvocation", "cwd": str(ws), "conversationId": conv}, ["--post-invocation", "--antigravity"], ws, env)
        out_pi = json.loads(pi.stdout)
        if i == 2:
            msg = out_pi["injectSteps"][0]["systemMessage"]["systemMessage"]
            assert "manage_task(status)" in msg
        else:
            assert out_pi == {}

    # 4. transcriptPath validation: UNC, outside allowed roots, and CHECKPOINT ignored
    outside_tr = tmp_path / "outside_transcript.jsonl"
    outside_tr.write_text(json.dumps({"type": "PLANNER_RESPONSE", "input_tokens": 300000, "cache_read_tokens": 0}) + "\n", encoding="utf-8")
    assert disp._validate_transcript_path(r"\\server\share\transcript.jsonl", ws) is None
    assert disp._validate_transcript_path(str(outside_tr), ws) is None

    gem_dir = Path(env["HOME"]) / ".gemini" / "logs"
    gem_dir.mkdir(parents=True)
    tr = gem_dir / "transcript_full.jsonl"
    tr.write_text(
        json.dumps({"type": "PLANNER_RESPONSE", "input_tokens": 1000, "cache_read_tokens": 5000}) + "\n"
        + json.dumps({"type": "CHECKPOINT", "input_tokens": 5000, "cache_read_tokens": 500000}) + "\n",
        encoding="utf-8",
    )
    # CHECKPOINT >200k ignored; latest PLANNER_RESPONSE is 6000
    assert disp._extract_context_tokens({"transcriptPath": str(tr)}, cwd=ws, allowed_roots=[Path(env["HOME"]) / ".gemini", ws]) == 6000

    # Real PLANNER_RESPONSE >200k triggers once
    tr.write_text(tr.read_text(encoding="utf-8") + json.dumps({"type": "PLANNER_RESPONSE", "input_tokens": 12000, "cache_read_tokens": 195000}) + "\n", encoding="utf-8")
    for i in range(2):
        r = _run_hook(DISPATCH_HOOK, {"toolCall": {"name": "read_file", "args": {"Path": str(target)}}, "cwd": str(ws), "conversationId": conv, "transcriptPath": str(tr)}, ["--antigravity"], ws, env)
        assert json.loads(r.stdout) == {"decision": "allow"}
        pi = _run_hook(VERIF_HOOK, {"hookEventName": "PostInvocation", "cwd": str(ws), "conversationId": conv}, ["--post-invocation", "--antigravity"], ws, env)
        out_pi = json.loads(pi.stdout)
        if i == 0:
            assert ">200k tokens" in out_pi["injectSteps"][0]["systemMessage"]["systemMessage"]
        else:
            assert out_pi == {}

    # 5. NaN updated_at ignored cleanly + symlinked hints_*.json rejected + combined warning+hint keeps force_continue
    hfp = hs.hints_state_file(ws, "conv-nan", create_dir=True)
    hfp.write_text(json.dumps({"updated_at": float("nan"), "pending_hints": ["Tip: nan"]}), encoding="utf-8")
    pi_nan = _run_hook(VERIF_HOOK, {"hookEventName": "PostInvocation", "cwd": str(ws), "conversationId": "conv-nan"}, ["--post-invocation", "--antigravity"], ws, env)
    assert json.loads(pi_nan.stdout) == {}

    # Combined pending_post_warning + pending_hints -> force_continue + both steps
    conv_combo = "conv-combo"
    lfp = hs.ledger_path(ws, conv_combo)
    lfp.write_text(json.dumps({
        "cwd": str(ws), "session_id": conv_combo, "updated_at": time.time(),
        "state0": {}, "corrupt_files": {"a.py": "syntax error"}, "unjudged_edits": {},
        "judged_hashes": {}, "pending_post_warning": "syntax error",
    }), encoding="utf-8")
    hfp_combo = hs.hints_state_file(ws, conv_combo, create_dir=True)
    hfp_combo.write_text(json.dumps({"updated_at": time.time(), "pending_hints": ["Tip: batch\n\u202eevil"]}), encoding="utf-8")
    pi_combo = json.loads(_run_hook(VERIF_HOOK, {"hookEventName": "PostInvocation", "cwd": str(ws), "conversationId": conv_combo}, ["--post-invocation", "--antigravity"], ws, env).stdout)
    assert pi_combo.get("terminationBehavior") == "force_continue"
    assert len(pi_combo["injectSteps"]) == 2
    assert "\n" not in pi_combo["injectSteps"][1]["systemMessage"]["systemMessage"]
    assert "\u202e" not in pi_combo["injectSteps"][1]["systemMessage"]["systemMessage"]

    # Symlinked hints_*.json rejected (best-effort on Windows)
    victim = tmp_path / "victim.json"
    victim.write_text(json.dumps({"updated_at": time.time(), "pending_hints": ["Tip: secret"]}), encoding="utf-8")
    hfp_sym = hs.hints_state_file(ws, "conv-sym", create_dir=True)
    try:
        hfp_sym.symlink_to(victim)
    except OSError:
        pass
    else:
        pi_sym = _run_hook(VERIF_HOOK, {"hookEventName": "PostInvocation", "cwd": str(ws), "conversationId": "conv-sym"}, ["--post-invocation", "--antigravity"], ws, env)
        assert json.loads(pi_sym.stdout) == {}


def test_transcript_metrics_accuracy_and_compare(tmp_path: Path) -> None:
    tr = tmp_path / "synthetic_transcript.jsonl"
    rows = [
        {"type": "USER_INPUT", "content": "hi"},
        {"type": "SYSTEM_MESSAGE", "content": "PLAYBOOK_BRIEF_PTR: /tmp/a.md | PLAYBOOK MANIFEST: files=1 | brief-id:abc123"},
        {"type": "SYSTEM_MESSAGE", "content": "PLAYBOOK_BRIEF_PTR: /tmp/a.md | PLAYBOOK MANIFEST: files=1 | brief-id:abc123"},
        # Turn 1 (cold start >30k must NOT be counted as cache_misses_gt_30k!)
        {"type": "PLANNER_RESPONSE", "model": "gemini-flash", "input_tokens": 35000, "cache_read_tokens": 0, "output_tokens": 100, "tool_calls": [
            {"name": "read_file", "args": {"Path": "src/a.py", "StartLine": 1, "EndLine": 50}},
            {"name": "read_file", "args": {"Path": "src/a.py", "StartLine": 51, "EndLine": 100}},
            {"name": "edit_file", "args": {"Path": "src/a.py"}},
        ]},
        {"type": "GENERIC", "content": "ok"},
        {"type": "GENERIC", "content": "ok"},
        {"type": "GENERIC", "content": "Command exited with code 0\n\nEdit succeeded"},
        # Turn 2 (mid-session >30k IS counted; edit_file fails; duplicate sliced read IS counted)
        {"type": "PLANNER_RESPONSE", "model": "gemini-flash", "input_tokens": 40000, "cache_read_tokens": 60000, "output_tokens": 500, "tool_calls": [
            {"name": "read_file", "args": {"Path": "src\\a.py", "StartLine": 1, "EndLine": 50}},
            {"name": "edit_file", "args": {"Path": "src/a.py"}},
            {"name": "manage_task", "args": {"Action": "status"}},
            {"name": "invoke_subagent", "args": {"TypeName": "blind-mcp-judge"}},
        ]},
        {"type": "GENERIC", "content": "ok"},
        {"type": "GENERIC", "content": "Created At: x\nEncountered error in step execution: target content not found"},
        {"type": "GENERIC", "content": "Blocked built-in 'search_web': use search_website"},
        {"type": "CHECKPOINT", "input_tokens": 1000, "cache_read_tokens": 50000, "output_tokens": 500},
    ]
    tr.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    r_cur = subprocess.run([sys.executable, "-B", str(TRANSCRIPT_METRICS), str(tr), "--json"], capture_output=True, text=True, check=True)
    m = json.loads(r_cur.stdout)
    assert m["lines"] == 12 and m["parse_errors"] == 0
    assert m["user_inputs"] == 1 and m["planner_turns"] == 2 and m["turns_per_request"] == 2.0
    assert m["cache_misses_gt_30k"] == {"count": 1, "uncached_sum": 40000, "max": 40000}
    assert m["read_file_total"] == 3
    assert m["read_file_unique_norm"] == 2
    assert m["read_file_unique_files"] == 1
    assert m["read_file_dupes"] == 1
    assert m["edit_file_total"] == 2 and m["edit_file_errors"] == 1
    assert m["manage_task_counts"] == {"status": 1}
    assert m["judge_launches"] == 1
    assert m["playbook_msgs"] == 2 and m["playbook_dup_brief_ids"] == 1
    assert m["search_web_blocks"] == 1

    base = dict(m)
    base["planner_turns"] = 4
    base["read_file_dupes"] = 5
    base_f = tmp_path / "base.json"
    base_f.write_text(json.dumps(base), encoding="utf-8")
    r_cmp = subprocess.run([sys.executable, "-B", str(TRANSCRIPT_METRICS), str(tr), "--json", "--compare", str(base_f)], capture_output=True, text=True, check=True)
    cmp_out = json.loads(r_cmp.stdout)
    assert cmp_out["deltas"]["planner_turns"] == -2
    assert cmp_out["deltas"]["read_file_dupes"] == -4


def test_isolation_and_byte_cap_guards() -> None:
    assert (REPO_ROOT / "skills/docs-first-planner/references/tree/l0-kernel-invariants.md").stat().st_size == 1776
    assert (REPO_ROOT / "GEMINI.md").stat().st_size <= 4500

    judge_txt = (REPO_ROOT / ".agents/agents/blind-mcp-judge/agent.md").read_text(encoding="utf-8")
    fm = yaml.safe_load(judge_txt.split("---", 2)[1])
    assert fm["tools"] == ["read_file"]

    hooks_cfg = json.loads((REPO_ROOT / "hooks/antigravity-hooks.json").read_text(encoding="utf-8"))
    pre_entries = [k for k, v in hooks_cfg.items() if isinstance(v, dict) and "PreToolUse" in v]
    assert pre_entries == ["pre-tool-dispatch"]
