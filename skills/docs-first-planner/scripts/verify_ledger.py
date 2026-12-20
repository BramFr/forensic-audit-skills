#!/usr/bin/env python3
"""Pure-stdlib AST mutation checker & covers_hash verification ledger (Wave 1 / pre-PR only).

Design constraints:
- 0 context tokens emitted on HOLDS/SKIPPED (--verbose overrides).
- Non-zero default kill threshold (60%): weak suites return PARTIAL (exit 1), never fake-green HOLDS.
- 1 compact actionable line on PARTIAL / UNPROVEN / STALE / BROKEN failures.
- Never mutates repository source files in place; copies into an isolated temp directory without
  dereferencing external symlinks.
- Skips non-Python files cleanly so Pre/PostToolUse hooks and docs edits pay 0 ms / 0 tokens.
"""
from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

DEFAULT_MIN_SCORE = 60.0
_PYTEST_DEF_RE = re.compile(r"^\s*def\s+test_", re.MULTILINE)
_SKIP_DIRS = frozenset({
    ".git", ".harness", ".venv", "venv", "node_modules", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "build", "dist",
})

_CMP_SWAPS = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
}
_BOOL_SWAPS = {
    ast.And: ast.Or,
    ast.Or: ast.And,
}


@dataclass(frozen=True)
class Mutant:
    mutant_id: str
    lineno: int
    desc: str
    source: str


def covers_hash(paths: Sequence[Path], *, root: Path | None = None) -> str:
    """Compute a deterministic 16-hex SHA-256 digest over (relative_posix, bytes)."""
    base = root.resolve() if root is not None else None
    items: list[tuple[str, Path]] = []
    for raw in paths:
        rp = Path(raw).resolve()
        rel = rp.relative_to(base).as_posix() if (base is not None and rp.is_relative_to(base)) else rp.as_posix()
        items.append((rel, rp))
    h = hashlib.sha256()
    for rel, rp in sorted(items, key=lambda kv: kv[0]):
        h.update(rel.encode("utf-8"))
        h.update(b"\x00")
        h.update(rp.read_bytes())
        h.update(b"\x00")
    return h.hexdigest()[:16]


def _find_matching_node(root: ast.AST, target_type: type[ast.AST], lineno: int | None, col: int | None) -> ast.AST | None:
    for cand in ast.walk(root):
        if (
            isinstance(cand, target_type)
            and getattr(cand, "lineno", None) == lineno
            and getattr(cand, "col_offset", None) == col
        ):
            return cand
    return None


def _is_type_checking_if(node: ast.If) -> bool:
    test = node.test
    if isinstance(test, ast.Name) and test.id == "TYPE_CHECKING":
        return True
    if isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING":
        return True
    return False


def _is_main_guard(node: ast.If) -> bool:
    return (
        isinstance(node.test, ast.Compare)
        and isinstance(node.test.left, ast.Name)
        and node.test.left.id == "__name__"
    )


def generate_mutants(source: str, max_mutants: int = 20) -> list[Mutant]:
    """Generate single-edit Python AST mutants spread across functions/statements."""
    tree = ast.parse(source)
    baseline = ast.unparse(tree)
    candidates: list[tuple[int, str, ast.AST]] = []

    def _queue(mutated_tree: ast.AST, lineno: int, desc: str) -> None:
        ast.fix_missing_locations(mutated_tree)
        try:
            mutated_src = ast.unparse(mutated_tree)
        except Exception:
            return
        if mutated_src != baseline:
            candidates.append((lineno, desc, mutated_tree))

    class Collector(ast.NodeVisitor):
        def visit_If(self, node: ast.If) -> None:
            if _is_type_checking_if(node) or _is_main_guard(node):
                return
            clone = copy.deepcopy(tree)
            cand = _find_matching_node(clone, ast.If, node.lineno, node.col_offset)
            if isinstance(cand, ast.If):
                cand.test = ast.Constant(value=False)
                _queue(clone, node.lineno, "if_cond->False")
            self.generic_visit(node)

        def visit_Compare(self, node: ast.Compare) -> None:
            for idx, op in enumerate(node.ops):
                swap = _CMP_SWAPS.get(type(op))
                if swap is not None:
                    clone = copy.deepcopy(tree)
                    cand = _find_matching_node(clone, ast.Compare, node.lineno, node.col_offset)
                    if isinstance(cand, ast.Compare):
                        cand.ops[idx] = swap()
                        _queue(clone, node.lineno, f"{type(op).__name__}->{swap.__name__}")
            self.generic_visit(node)

        def visit_BoolOp(self, node: ast.BoolOp) -> None:
            swap = _BOOL_SWAPS.get(type(node.op))
            if swap is not None:
                clone = copy.deepcopy(tree)
                cand = _find_matching_node(clone, ast.BoolOp, node.lineno, node.col_offset)
                if isinstance(cand, ast.BoolOp):
                    cand.op = swap()
                    _queue(clone, node.lineno, f"{type(node.op).__name__}->{swap.__name__}")
            self.generic_visit(node)

        def visit_Constant(self, node: ast.Constant) -> None:
            if isinstance(node.value, bool):
                clone = copy.deepcopy(tree)
                cand = _find_matching_node(clone, ast.Constant, node.lineno, node.col_offset)
                if isinstance(cand, ast.Constant) and type(cand.value) is bool:
                    cand.value = not node.value
                    _queue(clone, node.lineno, f"bool->{not node.value}")
            elif isinstance(node.value, int) and not isinstance(node.value, bool):
                clone = copy.deepcopy(tree)
                cand = _find_matching_node(clone, ast.Constant, node.lineno, node.col_offset)
                if isinstance(cand, ast.Constant) and type(cand.value) is int:
                    cand.value = node.value + 1
                    _queue(clone, node.lineno, f"int {node.value}->{node.value + 1}")
            self.generic_visit(node)

    Collector().visit(tree)

    # Evenly sample across the file when candidates exceed max_mutants
    if len(candidates) > max_mutants > 0:
        step = len(candidates) / max_mutants
        picked = [candidates[int(i * step)] for i in range(max_mutants)]
    else:
        picked = candidates[:max_mutants]
    return [Mutant(f"m{i + 1:02d}", ln, desc, ast.unparse(mt)) for i, (ln, desc, mt) in enumerate(picked)]


def _last_line(text: str) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1][:180] if lines else "exit!=0"


def _copy_workspace_safe(src_root: Path, dst_root: Path) -> None:
    """Copy workspace into dst_root without dereferencing external or dangling symlinks."""
    root_res = src_root.resolve()
    dst_root.mkdir(parents=True, exist_ok=True)
    for cur_str, dirnames, filenames in os.walk(root_res, followlinks=False):
        cur = Path(cur_str)
        rel_dir = cur.relative_to(root_res)
        target_dir = dst_root / rel_dir
        target_dir.mkdir(parents=True, exist_ok=True)

        kept_dirs: list[str] = []
        for d in dirnames:
            if d in _SKIP_DIRS:
                continue
            dp = cur / d
            if dp.is_symlink():
                continue
            kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fn in filenames:
            sp = cur / fn
            if sp.is_symlink():
                try:
                    resolved = sp.resolve()
                except OSError:
                    continue
                if not resolved.is_relative_to(root_res) or not resolved.is_file():
                    continue
                shutil.copy2(resolved, target_dir / fn)
            else:
                shutil.copy2(sp, target_dir / fn)


def _build_test_cmd(test_path: Path) -> list[str]:
    """Use pytest runner for def test_* modules lacking a script entrypoint; else run directly."""
    src = test_path.read_text(encoding="utf-8", errors="replace")
    has_pytest_fn = bool(_PYTEST_DEF_RE.search(src))
    has_main = "__main__" in src
    if has_pytest_fn and not has_main:
        return [sys.executable, "-B", "-m", "pytest", "-q", "--tb=no", str(test_path)]
    return [sys.executable, "-B", str(test_path)]


def _subprocess_env(sandbox: Path) -> dict[str, str]:
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{sandbox}{os.pathsep}{existing}" if existing else str(sandbox)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_mutation_check(
    target_path: Path,
    test_path: Path,
    *,
    project_root: Path | None = None,
    max_mutants: int = 16,
    timeout_s: float = 5.0,
    min_score: float = DEFAULT_MIN_SCORE,
) -> dict:
    """Run tests against clean code and single-edit AST mutants in an isolated temp copy."""
    target_abs = Path(target_path).resolve()
    test_abs = Path(test_path).resolve()
    root = (Path(project_root) if project_root is not None else target_abs.parent).resolve()

    if not target_abs.is_relative_to(root) or not test_abs.is_relative_to(root):
        raise ValueError("target_path and test_path must reside inside project_root")

    cur_hash = covers_hash([target_abs, test_abs], root=root)
    if target_abs.suffix.lower() != ".py":
        return {
            "status": "SKIPPED",
            "reason": "non-python",
            "covers_hash": cur_hash,
            "killed": 0,
            "survived": 0,
            "total": 0,
            "score_pct": 0.0,
            "survivors": [],
            "red_proof": "",
            "elapsed_ms": 0.0,
        }

    rel_target = target_abs.relative_to(root)
    rel_test = test_abs.relative_to(root)
    orig_source = target_abs.read_text(encoding="utf-8")
    t0 = time.perf_counter()

    with tempfile.TemporaryDirectory(prefix="fas_mut_") as td:
        sandbox = Path(td)
        _copy_workspace_safe(root, sandbox)
        sb_target = sandbox / rel_target
        sb_test = sandbox / rel_test
        cmd = _build_test_cmd(sb_test)
        env = _subprocess_env(sandbox)

        try:
            clean = subprocess.run(
                cmd,
                cwd=str(sandbox),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired:
            return {
                "status": "BROKEN",
                "covers_hash": cur_hash,
                "killed": 0,
                "survived": 0,
                "total": 0,
                "score_pct": 0.0,
                "survivors": [],
                "red_proof": "CLEAN_TIMEOUT",
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
            }

        if clean.returncode != 0:
            return {
                "status": "BROKEN",
                "covers_hash": cur_hash,
                "killed": 0,
                "survived": 0,
                "total": 0,
                "score_pct": 0.0,
                "survivors": [],
                "red_proof": _last_line(clean.stderr or clean.stdout),
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
            }

        mutants = generate_mutants(orig_source, max_mutants=max_mutants)
        if not mutants:
            return {
                "status": "SKIPPED",
                "reason": "no-mutants",
                "covers_hash": cur_hash,
                "killed": 0,
                "survived": 0,
                "total": 0,
                "score_pct": 0.0,
                "survivors": [],
                "red_proof": "",
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
            }

        killed = 0
        timeouts = 0
        survivors: list[str] = []
        red_proof = ""
        for m in mutants:
            sb_target.write_text(m.source, encoding="utf-8")
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=str(sandbox),
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout_s,
                )
                is_killed = proc.returncode != 0
                out = proc.stderr or proc.stdout
            except subprocess.TimeoutExpired:
                is_killed = True
                timeouts += 1
                out = "TIMEOUT"
            if is_killed:
                killed += 1
                if not red_proof:
                    red_proof = f"{m.mutant_id}@L{m.lineno} ({m.desc}): {_last_line(out)}"
            else:
                survivors.append(f"{m.mutant_id}@L{m.lineno} ({m.desc})")

    total = len(mutants)
    score_pct = round((killed / total) * 100, 1) if total else 0.0
    if killed == 0:
        status = "UNPROVEN"
    elif score_pct < min_score:
        status = "PARTIAL"
    else:
        status = "HOLDS"
    return {
        "status": status,
        "covers_hash": cur_hash,
        "killed": killed,
        "timeouts": timeouts,
        "survived": len(survivors),
        "total": total,
        "score_pct": score_pct,
        "min_score": min_score,
        "survivors": survivors,
        "red_proof": red_proof,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def ledger_status(entry: dict, current_paths: Sequence[Path], *, root: Path | None = None) -> str:
    """Resolve current ledger state: UNPROVEN if no red_proof, STALE if covered code/test changed."""
    if not entry.get("red_proof"):
        return "UNPROVEN"
    if entry.get("covers_hash") != covers_hash(current_paths, root=root):
        return "STALE"
    return str(entry.get("status") or "UNPROVEN")


def format_compact_result(target_name: str, result: dict, *, quiet_on_pass: bool = True) -> str:
    """Return '' on HOLDS/SKIPPED when quiet_on_pass=True (0 context tokens), else 1 concise line."""
    st = result.get("status", "UNPROVEN")
    if quiet_on_pass and st in ("HOLDS", "SKIPPED"):
        return ""
    if st == "HOLDS":
        return f"HOLDS {target_name}: {result['killed']}/{result['total']} ({result['score_pct']}%) hash={result['covers_hash']}"
    if st == "SKIPPED":
        return f"SKIPPED {target_name}: {result.get('reason', 'n/a')}"
    if st == "STALE":
        return f"MUTATION_STALE {target_name}: covered code/test changed since last verified run"
    surv = ", ".join(result.get("survivors", [])[:4])
    extra = f" (survivors: {surv})" if surv else ""
    return f"MUTATION_{st} {target_name}: {result['killed']}/{result['total']} ({result.get('score_pct', 0.0)}%) killed{extra}"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pure-stdlib AST mutation checker (0 context tokens on HOLDS).")
    parser.add_argument("target", type=Path, help="Python source file to mutate")
    parser.add_argument("test", type=Path, help="Python test script or pytest file")
    parser.add_argument("--root", type=Path, default=None, help="Project root copied into isolated temp dir")
    parser.add_argument("--max-mutants", type=int, default=16)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--min-score", type=float, default=DEFAULT_MIN_SCORE, help="Minimum kill pct for HOLDS (default: 60)")
    parser.add_argument("--ledger", type=Path, default=None, help="Optional JSON ledger file to read/update")
    parser.add_argument("--check-stale", action="store_true", help="Check --ledger staleness without running mutants")
    parser.add_argument("--json", action="store_true", help="Emit JSON summary")
    parser.add_argument("--verbose", action="store_true", help="Print 1-line summary even on HOLDS")
    args = parser.parse_args(argv)

    root = (args.root or args.target.resolve().parent).resolve()
    key = args.target.resolve().relative_to(root).as_posix() if args.target.resolve().is_relative_to(root) else args.target.name

    if args.check_stale:
        if args.ledger is None or not args.ledger.is_file():
            print(f"MUTATION_UNPROVEN {args.target.name}: missing ledger", file=sys.stderr)
            return 1
        data = json.loads(args.ledger.read_text(encoding="utf-8"))
        entry = data.get(key, {})
        st = ledger_status(entry, [args.target, args.test], root=root)
        res = {"status": st, "covers_hash": entry.get("covers_hash", ""), "killed": entry.get("killed", 0), "total": entry.get("total", 0), "score_pct": entry.get("score_pct", 0.0)}
        line = format_compact_result(args.target.name, res, quiet_on_pass=not args.verbose)
        if line:
            print(line, file=sys.stderr if st != "HOLDS" else sys.stdout)
        return 0 if st == "HOLDS" else 1

    res = run_mutation_check(
        args.target,
        args.test,
        project_root=root,
        max_mutants=args.max_mutants,
        timeout_s=args.timeout,
        min_score=args.min_score,
    )
    if args.ledger is not None and res["status"] != "SKIPPED":
        existing = json.loads(args.ledger.read_text(encoding="utf-8")) if args.ledger.is_file() else {}
        existing[key] = res
        args.ledger.parent.mkdir(parents=True, exist_ok=True)
        args.ledger.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")

    ok = res["status"] in ("HOLDS", "SKIPPED")
    if args.json:
        print(json.dumps(res))
    else:
        line = format_compact_result(args.target.name, res, quiet_on_pass=not args.verbose)
        if line:
            print(line, file=sys.stderr if not ok else sys.stdout)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
