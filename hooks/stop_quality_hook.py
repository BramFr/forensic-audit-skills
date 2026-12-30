#!/usr/bin/env python3
"""3-harness fast Stop quality gate: checks docs_tool check, sync_harness_rules --check, and changed Python syntax/tests."""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time

_HOOKS_DIR = str(Path(__file__).resolve().parent)
if _HOOKS_DIR not in sys.path:
    sys.path.insert(0, _HOOKS_DIR)
import _hook_shared as hs  # noqa: E402


def _discover_project_root(payload: dict) -> Path | None:
    """Find project root containing docs/index.md or scripts/sync_harness_rules.py."""
    raw_cands: list[str] = []
    if payload.get("cwd"):
        raw_cands.append(str(payload["cwd"]))
    for key in ("workspacePaths", "workspace_paths"):
        vals = payload.get(key)
        if isinstance(vals, list):
            raw_cands.extend(str(v) for v in vals if v)
    if not raw_cands:
        raw_cands = [str(Path.cwd())]

    seen: set[Path] = set()
    for raw in raw_cands:
        try:
            p = Path(raw).expanduser().resolve()
        except Exception:
            continue
        if not p.exists():
            continue
        cur = p.parent if p.is_file() else p
        for _ in range(10):
            if cur in seen:
                break
            seen.add(cur)
            if (cur / "docs" / "index.md").is_file() or (cur / "scripts" / "sync_harness_rules.py").is_file():
                return cur
            if cur.parent == cur:
                break
            cur = cur.parent
    return None


def _resolve_docs_tool(proj_root: Path) -> Path | None:
    cands = [
        proj_root / "skills" / "docs-first-planner" / "scripts" / "docs_tool.py",
        Path(__file__).resolve().parent.parent / "skills" / "docs-first-planner" / "scripts" / "docs_tool.py",
        Path.home() / ".gemini" / "config" / "skills" / "docs-first-planner" / "scripts" / "docs_tool.py",
    ]
    return next((p for p in cands if p.is_file()), None)


_SKIP_PY_PARTS = frozenset({".venv", "venv", ".pytest_cache", "__pycache__", "node_modules"})
_FAIL_LINE_RE = re.compile(r"(?:FAILED|ERROR|AssertionError|SyntaxError|Traceback|^\s*E\s{2,}|\d+\s+failed)")
_STOP_WALL_BUDGET_S = 13.5
_RETRY_TTL_S = 1800.0
_MAX_STOP_BLOCKS = 5


def _compact_output(stdout_txt: str, stderr_txt: str, test_mode: bool = False) -> str:
    lines = [ln.strip() for ln in (stdout_txt + "\n" + stderr_txt).splitlines() if ln.strip()]
    if test_mode:
        fail_lines = [ln for ln in lines if _FAIL_LINE_RE.search(ln)]
        if fail_lines:
            lines = fail_lines
    joined = "; ".join(lines[:4])
    return joined[:260] + ("..." if len(joined) > 260 else "")


def _run_subprocess_check(
    cmd: list[str], cwd: Path, timeout_s: float, label: str, test_mode: bool = False
) -> str | None:
    if timeout_s <= 0.05:
        return f"{label} skipped: Stop 15s wall budget exhausted"
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired:
        return f"{label} timed out after {timeout_s:.1f}s"
    except OSError as exc:
        return f"{label} error: {exc}"
    if proc.returncode != 0:
        detail = _compact_output(proc.stdout, proc.stderr, test_mode=test_mode) or f"exit {proc.returncode}"
        return f"{label} failed: {detail}"
    return None


def _find_venv_python(proj_root: Path, rel_venv: str) -> Path | None:
    for sub in (("Scripts", "python.exe"), ("bin", "python")):
        cand = proj_root / rel_venv / sub[0] / sub[1]
        if cand.is_file():
            return cand
    return None


def _parse_porcelain_paths(output: str) -> list[str]:
    paths: list[str] = []
    if "\0" in output:
        tokens = output.split("\0")
        idx = 0
        while idx < len(tokens):
            raw = tokens[idx]
            idx += 1
            if len(raw) < 4:
                continue
            xy = raw[:2]
            p = raw[3:]
            if ("R" in xy or "C" in xy) and idx < len(tokens):
                idx += 1
            if "D" in xy:
                continue
            if p:
                paths.append(p)
        return paths
    for raw in output.splitlines():
        if len(raw) < 4 or "D" in raw[:2]:
            continue
        p = raw[3:].strip()
        if " -> " in p:
            p = p.split(" -> ", 1)[1].strip()
        p = p.strip('"').replace("\\", "/")
        if p:
            paths.append(p)
    return paths


def _check_changed_python(proj_root: Path, deadline: float | None = None) -> list[str]:
    if not (proj_root / ".git").exists():
        return []
    rem = (deadline - time.monotonic()) if deadline is not None else 2.0
    if rem <= 0.1:
        return ["git status skipped: Stop 15s wall budget exhausted"]
    try:
        proc = subprocess.run(
            ["git", "-C", str(proj_root), "-c", "core.quotePath=false", "status", "--porcelain", "-z", "-uall", "--", "*.py"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=min(2.0, rem),
        )
        if proc.returncode != 0:
            return [f"git status --porcelain *.py failed: exit {proc.returncode}"]
    except (subprocess.TimeoutExpired, OSError):
        return ["git status --porcelain *.py timed out or failed"]

    failures: list[str] = []
    changed_cc = False
    changed_docs_hooks = False
    for rel in _parse_porcelain_paths(proc.stdout):
        if not rel.lower().endswith(".py") or (set(Path(rel).parts) & _SKIP_PY_PARTS):
            continue
        fp = proj_root / rel
        if not fp.is_file():
            continue
        try:
            ast.parse(fp.read_text(encoding="utf-8-sig", errors="replace"), filename=rel)
        except SyntaxError as exc:
            failures.append(f"Python SyntaxError in {rel}:L{exc.lineno}: {exc.msg}"[:260])
        except OSError:
            continue
        if rel.startswith("mcp/context-compressor/"):
            changed_cc = True
        if rel.startswith(("skills/docs-first-planner/", "hooks/")):
            changed_docs_hooks = True

    if changed_cc and (proj_root / "mcp" / "context-compressor" / "tests").is_dir():
        cc_py = _find_venv_python(proj_root, "mcp/context-compressor/.venv")
        if cc_py is not None:
            rem = (deadline - time.monotonic()) if deadline is not None else 6.0
            err = _run_subprocess_check(
                [str(cc_py), "-B", "-m", "pytest", "mcp/context-compressor/tests", "-k", "feature50 or impact or filter_query", "-q", "--tb=line", "-p", "no:cacheprovider"],
                proj_root, min(6.0, rem), "pytest context-compressor", test_mode=True,
            )
            if err:
                failures.append(err)

    if changed_docs_hooks and (proj_root / "skills" / "docs-first-planner" / "tests" / "test_docs_tool.py").is_file():
        ws_py = _find_venv_python(proj_root, "mcp/web-search/.venv")
        if ws_py is not None:
            rem = (deadline - time.monotonic()) if deadline is not None else 6.0
            err = _run_subprocess_check(
                [str(ws_py), "-B", "-m", "pytest", "skills/docs-first-planner/tests/test_docs_tool.py", "-k", "pre_tool_guard or changed_python_syntax", "-q", "--tb=line", "-p", "no:cacheprovider"],
                proj_root, min(6.0, rem), "pytest docs_tool", test_mode=True,
            )
            if err:
                failures.append(err)

    if changed_docs_hooks and (proj_root / "tests" / "test_verification_gate.py").is_file():
        cc_py = _find_venv_python(proj_root, "mcp/context-compressor/.venv")
        if cc_py is not None:
            rem = (deadline - time.monotonic()) if deadline is not None else 4.0
            if rem > 1.5:
                err = _run_subprocess_check(
                    [str(cc_py), "-B", "-m", "pytest", "tests/test_verification_gate.py", "-k", "test_ac2_noop", "-q", "--tb=line", "-p", "no:cacheprovider"],
                    proj_root, min(4.0, rem), "pytest verification_gate", test_mode=True,
                )
                if err:
                    failures.append(err)

    return failures


def _run_checks(proj_root: Path) -> list[str]:
    deadline = time.monotonic() + _STOP_WALL_BUDGET_S
    failures: list[str] = []
    docs_dir = proj_root / "docs"
    if (docs_dir / "index.md").is_file():
        docs_tool = _resolve_docs_tool(proj_root)
        if docs_tool is not None:
            err = _run_subprocess_check(
                [sys.executable, "-B", str(docs_tool), "--docs", str(docs_dir), "check"],
                proj_root, min(4.0, deadline - time.monotonic()), "docs_tool check",
            )
            if err:
                failures.append(err)

    sync_script = proj_root / "scripts" / "sync_harness_rules.py"
    if sync_script.is_file():
        err = _run_subprocess_check(
            [sys.executable, "-B", str(sync_script), "--check"],
            proj_root, min(2.5, deadline - time.monotonic()), "sync_harness_rules --check",
        )
        if err:
            failures.append(err)

    failures.extend(_check_changed_python(proj_root, deadline=deadline))
    return failures


def _emit_stop_allow(payload: dict | None, argv: list[str]) -> None:
    print('{"decision": "allow"}' if hs.is_agy_runtime(payload, argv, stop_mode=True) else "{}")
    sys.exit(0)


def _check_verification_ledger(
    cwd: Path,
    sid: str,
    extra_roots: list[Path] | None = None,
    payload: dict | None = None,
) -> list[str]:
    vgh = None
    try:
        import verification_gate_hook as vgh  # noqa: E402
    except Exception:
        vgh = None

    errs: list[str] = []
    for fp, ledger in hs.find_matching_ledgers(cwd, sid, extra_roots=extra_roots):
        l_cwd = Path(str(ledger.get("cwd") or cwd))
        l_sid = str(ledger.get("session_id") or sid)
        if vgh is not None:
            with hs.file_lock(fp.with_suffix(".lock")):
                ledger = vgh._load_ledger_from_path(fp, l_cwd, l_sid)
                if vgh.reconcile_ledger(ledger):
                    vgh._write_ledger_unlocked(l_cwd, l_sid, ledger, fp=fp)
        state0 = ledger.get("state0") or {}
        corrupt = ledger.get("corrupt_files") or {}
        unjudged = ledger.get("unjudged_edits") or {}
        cleared_corrupt: set[str] = set()
        cleared_unjudged: set[str] = set()
        for k in set(corrupt.keys()) | set(unjudged.keys()):
            rp = Path(k)
            s0 = state0.get(k) if isinstance(state0, dict) else None
            if not rp.exists():
                cleared_corrupt.add(k)
                if not (isinstance(s0, dict) and s0.get("exists")):
                    cleared_unjudged.add(k)
            elif isinstance(s0, dict) and s0.get("exists") and rp.is_file():
                try:
                    if hashlib.sha256(rp.read_bytes()).hexdigest() == s0.get("sha256"):
                        cleared_corrupt.add(k)
                        cleared_unjudged.add(k)
                except OSError:
                    pass
        if isinstance(corrupt, dict):
            for k, detail in corrupt.items():
                if k not in cleared_corrupt:
                    errs.append(f"Structural verification error: {detail}")
        if isinstance(unjudged, dict) and unjudged:
            active_unjudged = [k for k in unjudged.keys() if k not in cleared_unjudged]
            if active_unjudged:
                j_status, j_detail = "NONE", ""
                if vgh is not None:
                    j_status, j_detail = vgh.reconcile_antigravity_judge(payload or {}, ledger, l_cwd, l_sid, fp=fp)
                    active_unjudged = [k for k in (ledger.get("unjudged_edits") or {}).keys() if k not in cleared_unjudged]
                if active_unjudged:
                    if vgh is not None and j_status not in ("PASS", "PENDING") and int(ledger.get("judge_rounds") or 0) >= vgh._max_judge_rounds():
                        print(
                            f"[WARN] stop_quality_hook: judge circuit breaker ({ledger.get('judge_rounds')} rounds) reached; escalating to user.",
                            file=sys.stderr,
                        )
                    else:
                        names = ", ".join(Path(p).name for p in active_unjudged[:3])
                        if j_status in ("FAIL", "PENDING", "STALE"):
                            errs.append(f"Unjudged edit(s) [{names}]: {j_detail}")
                        else:
                            errs.append(f"Unjudged edit(s) [{names}] require blind-mcp-judge PASS")
    return errs


def _should_cap_retry(payload: dict, ledger_scope: Path, harness: str, failure_digest: str) -> bool:
    """Enforce max 1 block per (harness, ledger_scope, conv_id, failure_digest) within 1800s TTL in .harness/state/."""
    conv_id = hs.session_id(payload)
    state_dir = hs.ledger_dir(ledger_scope)
    conv_hash = hashlib.sha256(f"{harness}|{ledger_scope.resolve()}|{conv_id or 'default'}".encode("utf-8")).hexdigest()[:16]
    state_file = state_dir / f"stop_retry_{conv_hash}.json"
    now = time.time()
    with hs.file_lock(state_file.with_suffix(".lock")):
        blocked: dict[str, float] = {}
        turn_count = 0
        if state_file.is_file():
            try:
                raw = json.loads(state_file.read_text(encoding="utf-8"))
                raw_blocked = raw.get("blocked") if isinstance(raw, dict) else None
                if isinstance(raw_blocked, dict):
                    for k, v in raw_blocked.items():
                        if isinstance(v, (int, float)) and (now - float(v)) < _RETRY_TTL_S:
                            blocked[str(k)] = float(v)
                if isinstance(raw, dict) and isinstance(raw.get("turns"), int) and not isinstance(raw.get("turns"), bool):
                    turn_count = int(raw["turns"])
            except Exception as exc:
                print(f"[WARN] stop_retry read error: {exc}", file=sys.stderr)
                blocked = {}
        if failure_digest in blocked:
            print(f"[WARN] stop_quality_hook retry-cap hit for digest {failure_digest}", file=sys.stderr)
            return True
        if turn_count >= _MAX_STOP_BLOCKS:
            print(f"[WARN] stop_quality_hook max blocks ({_MAX_STOP_BLOCKS}) reached for conv {conv_hash}", file=sys.stderr)
            return True
        blocked[failure_digest] = now
        kept = dict(sorted(blocked.items(), key=lambda kv: kv[1])[-32:])
        hs.atomic_write_json(state_file, {"blocked": kept, "turns": turn_count + 1})
    return False


def main() -> None:
    argv = sys.argv[1:]
    try:
        raw_stdin = sys.stdin.read()
    except Exception:
        _emit_stop_allow(None, argv)
    if not raw_stdin or not raw_stdin.strip():
        _emit_stop_allow(None, argv)
    try:
        payload = json.loads(raw_stdin)
    except Exception:
        _emit_stop_allow(None, argv)
    if not isinstance(payload, dict) or payload.get("stop_hook_active") or payload.get("fullyIdle") is False:
        _emit_stop_allow(payload if isinstance(payload, dict) else None, argv)

    failures: list[str] = []
    rg_ph = ""
    rg_msg: str | None = None
    vg_ph = ""
    vg_msg: str | None = None
    proj_root: Path | None = None
    cwd_path = hs.resolve_cwd(payload)
    sid = hs.session_id(payload)
    try:
        proj_root = _discover_project_root(payload)
        if proj_root is not None:
            failures.extend(_run_checks(proj_root))
        extra = [proj_root] if (proj_root is not None and proj_root != cwd_path) else []
        failures.extend(_check_verification_ledger(cwd_path, sid, extra_roots=extra, payload=payload))
        if hs.extract_last_user_input(payload):
            try:
                import _research_gate as rg
                rg_msg, rg_ph = rg.peek_stop_gate(payload, cwd_path)
                if rg_msg:
                    failures.append(rg_msg)
                vg_msg, vg_ph = rg.peek_visual_gate(payload, cwd_path)
                if vg_msg:
                    failures.append(vg_msg)
            except Exception as exc:
                print(f"[WARN] research_gate Stop skipped: {type(exc).__name__}: {exc}", file=sys.stderr)
    except Exception as exc:
        print(f"[ERROR] stop_quality_hook failed open: {type(exc).__name__}: {exc}", file=sys.stderr)
        _emit_stop_allow(payload, argv)

    if not failures:
        _emit_stop_allow(payload, argv)

    full_reason = " | ".join(failures)
    # Prioritize verification/judge + Research/Visual Gate failures ahead of verbose docs/pytest output so [:500] never drops them.
    prio_fails = [f for f in failures if f.startswith(("Unjudged edit(s)", "Structural verification error:", "Research Gate:", "Visual Gate:"))]
    other_fails = [f for f in failures if f not in prio_fails]
    if prio_fails and other_fails:
        prio_part = " | ".join(prio_fails)[:360]
        rem = max(0, 500 - len(prio_part) - 3)
        reason = f"{prio_part} | {' | '.join(other_fails)[:rem]}" if rem > 0 else prio_part
    else:
        reason = full_reason[:500]
    harness = hs.detect_harness(payload, argv)
    ledger_scope = proj_root if proj_root is not None else cwd_path
    norm_full = re.sub(r"\btimed out after \d+(?:\.\d+)?s\b", "timed out", full_reason)
    failure_digest = hashlib.sha256(norm_full.encode("utf-8")).hexdigest()[:16]
    try:
        if _should_cap_retry(payload, ledger_scope, harness, failure_digest):
            _emit_stop_allow(payload, argv)
    except Exception as exc:
        print(f"[WARN] stop_quality_hook retry-cap error: {type(exc).__name__}: {exc}", file=sys.stderr)
    if rg_msg and "Research Gate:" in reason:
        try:
            import _research_gate as rg
            rg.mark_stop_nudged(payload, cwd_path, rg_ph)
        except Exception as exc:
            print(f"[WARN] research_gate mark_stop_nudged skipped: {type(exc).__name__}: {exc}", file=sys.stderr)
    if vg_msg and "Visual Gate:" in reason:
        try:
            import _research_gate as rg
            rg.mark_visual_nudged(payload, cwd_path, vg_ph)
        except Exception as exc:
            print(f"[WARN] visual_gate mark_visual_nudged skipped: {type(exc).__name__}: {exc}", file=sys.stderr)

    if harness == "copilot":
        print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
        sys.exit(0)
    if harness == "claude":
        print(reason, file=sys.stderr)
        sys.exit(2)
    print(json.dumps({"decision": "continue", "reason": reason}, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
