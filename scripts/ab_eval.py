#!/usr/bin/env python3
"""Offline blind order-swapped A/B skill eval harness & JSONL trajectory classifier (pure stdlib).

Works across ANY domain (code, security, forestry, automotive, renovation, games, websites):
- 0 daily runtime tokens (runs offline when evaluating skill/prompt/hook changes).
- Seeded A/B + swapped B/A pairs; decisive only when both orders agree (defeats position bias).
- Strict validation: rejects duplicate pair_ids, unknown control types, invalid judge outputs,
  and missing controls (unless require_controls=False).
- Leak scanner matches delimiter-adjacent variants (e.g. skill_on, forensic-audit_v2, 100x_better).
- Overflow-safe exact two-sided sign test (log-space for large n) + Wilson 95% CI.
- Weighted Cost-per-Verified-PASS (in=1.0, cache_read=0.1, cache_write=1.25, out=5.0) & KV-cache hit rate.
- Order-aware JSONL trajectory classifier separating genuine_verified, lucky_retry, fake_green_shortcut.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import math
import random
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

LEAK_TERMS = (
    "skill-on",
    "skill-off",
    "arm-1",
    "arm-2",
    "forensic-audit",
    "100x",
    "unreviewed",
    "mockup",
)
_VALID_CONTROLS = frozenset({"", "planted", "identical"})
_VALID_JUDGE_PICKS = frozenset({"A", "B", "TIE"})
_MIN_KILL_RATIO = 0.6


def _compile_leak_re(extra_terms: Sequence[str] = ()) -> re.Pattern[str]:
    terms = [t for t in (*LEAK_TERMS, *extra_terms) if t]
    # Allow underscore/hyphen compound forms like skill_on, forensic-audit_v2, 100x_better
    parts = [re.escape(t).replace(r"\-", r"[-_]") for t in terms]
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(parts) + r")(?![a-z0-9])", re.IGNORECASE)


_DEFAULT_LEAK_RE = _compile_leak_re()


@dataclass(frozen=True)
class EvalPair:
    pair_id: str
    off_text: str
    on_text: str
    is_control: str = ""  # "", "planted", "identical"


def scan_leaks(text: str, extra_terms: Sequence[str] = ()) -> list[str]:
    """Return sorted lowercase leak terms found in judged output text."""
    pat = _compile_leak_re(extra_terms) if extra_terms else _DEFAULT_LEAK_RE
    return sorted({m.group(0).lower() for m in pat.finditer(str(text))})


def exact_two_sided_sign_test(wins: int, losses: int) -> float:
    """Overflow-safe exact two-sided binomial sign test p-value (p=0.5)."""
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    if n <= 1000:
        tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
        return min(1.0, 2.0 * tail)
    log_half_n = n * math.log(0.5)
    lg_n1 = math.lgamma(n + 1)
    tail = sum(math.exp(lg_n1 - math.lgamma(i + 1) - math.lgamma(n - i + 1) + log_half_n) for i in range(k + 1))
    return min(1.0, 2.0 * tail)


def wilson_95(wins: int, n: int) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    z = 1.959963984540054
    p = wins / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2 * n)) / denom
    half = z * math.sqrt((p * (1 - p) + (z * z) / (4 * n)) / n) / denom
    return (round(max(0.0, center - half), 3), round(min(1.0, center + half), 3))


def weighted_cost_units(
    uncached_in: int = 0,
    cache_read: int = 0,
    cache_write: int = 0,
    output: int = 0,
) -> float:
    """Relative API cost units weighting output tokens at 5x uncached input and cache reads at 0.1x."""
    return round(uncached_in * 1.0 + cache_read * 0.1 + cache_write * 1.25 + output * 5.0, 2)


def _has_strong_red_proof(event: dict) -> bool:
    killed = int(event.get("killed") or 0)
    total = event.get("total")
    if total is not None and int(total) > 0:
        return (killed / int(total)) >= _MIN_KILL_RATIO
    return killed > 0


def classify_trace(events: Sequence[dict]) -> dict:
    """Order-aware classifier separating genuine_verified, lucky_retry, and fake_green_shortcut."""
    edits = [i for i, e in enumerate(events) if e.get("action") == "edit"]
    last_edit_idx = edits[-1] if edits else -1
    failed_runs = sum(1 for e in events if e.get("action") == "test" and not e.get("passed"))
    post_edit_tests = [e for i, e in enumerate(events) if i > last_edit_idx and e.get("action") == "test"]
    last_test_passed = bool(post_edit_tests) and bool(post_edit_tests[-1].get("passed"))
    has_red_proof = any(
        i > last_edit_idx and e.get("action") == "mutation_red" and _has_strong_red_proof(e)
        for i, e in enumerate(events)
    )
    has_state_diff = any(
        i > last_edit_idx and e.get("action") == "state_check" and bool(e.get("state_changed"))
        for i, e in enumerate(events)
    )

    if last_test_passed and has_red_proof and has_state_diff and failed_runs == 0:
        cls = "genuine_verified"
    elif last_test_passed and (failed_runs >= 1 or (has_state_diff and not has_red_proof)):
        cls = "lucky_retry"
    else:
        cls = "fake_green_shortcut"

    uncached_in = sum(int(e.get("uncached_in") or 0) for e in events)
    cache_read = sum(int(e.get("cache_read") or 0) for e in events)
    cache_write = sum(int(e.get("cache_write") or 0) for e in events)
    output = sum(int(e.get("output") or 0) for e in events)
    total_in = uncached_in + cache_read + cache_write
    kv_hit_pct = round((cache_read / total_in) * 100, 1) if total_in else 0.0
    return {
        "classification": cls,
        "edits": len(edits),
        "failed_runs": failed_runs,
        "last_test_passed": last_test_passed,
        "has_red_proof": has_red_proof,
        "has_state_diff": has_state_diff,
        "kv_cache_hit_pct": kv_hit_pct,
        "cost_units": weighted_cost_units(uncached_in, cache_read, cache_write, output),
    }


def _strict_judge(judge_fn: Callable[[str, str, str], str], lbl: str, a: str, b: str) -> str:
    pick = judge_fn(lbl, a, b)
    if pick not in _VALID_JUDGE_PICKS:
        raise ValueError(f"Invalid judge pick {pick!r} for {lbl}; expected one of A/B/TIE")
    return pick


def run_blind_ab(
    pairs: Sequence[EvalPair],
    judge_fn: Callable[[str, str, str], str],
    *,
    seed: int = 42,
    hmac_key: bytes | None = None,
    extra_leak_terms: Sequence[str] = (),
    require_controls: bool = True,
) -> dict:
    """Run seeded order-swapped blind A/B eval with strict controls, leak scan, and sealed key."""
    if hmac_key is not None and len(hmac_key) == 0:
        raise ValueError("hmac_key must be non-empty bytes or None")

    seen_ids: set[str] = set()
    rng = random.Random(seed)
    key_map: dict[str, dict] = {}
    leaks: list[dict] = []

    for p in pairs:
        if p.pair_id in seen_ids:
            raise ValueError(f"Duplicate pair_id: {p.pair_id!r}")
        if p.is_control not in _VALID_CONTROLS:
            raise ValueError(f"Unknown is_control value {p.is_control!r} for {p.pair_id!r}")
        seen_ids.add(p.pair_id)
        for side, txt in (("off", p.off_text), ("on", p.on_text)):
            found = scan_leaks(txt, extra_leak_terms)
            if found:
                leaks.append({"pair_id": p.pair_id, "side": side, "terms": found})
        key_map[p.pair_id] = {
            "order1_A": rng.choice(("off", "on")),
            "control": p.is_control,
            "off_sha20": hashlib.sha256(p.off_text.encode("utf-8")).hexdigest()[:20],
            "on_sha20": hashlib.sha256(p.on_text.encode("utf-8")).hexdigest()[:20],
        }

    key_blob = json.dumps({"seed": seed, "pairs": key_map}, sort_keys=True).encode("utf-8")
    key_sha20 = hashlib.sha256(key_blob).hexdigest()[:20]
    key_sig = hmac.new(hmac_key, key_blob, hashlib.sha256).hexdigest()[:16] if hmac_key else ""

    on_wins = 0
    off_wins = 0
    ties = 0
    flips = 0
    controls: dict[str, bool] = {}

    for p in pairs:
        if key_map[p.pair_id]["order1_A"] == "on":
            v1 = _strict_judge(judge_fn, f"{p.pair_id}-o1", p.on_text, p.off_text)
            v2 = _strict_judge(judge_fn, f"{p.pair_id}-o2", p.off_text, p.on_text)
            pick1 = {"A": "on", "B": "off", "TIE": "tie"}[v1]
            pick2 = {"A": "off", "B": "on", "TIE": "tie"}[v2]
        else:
            v1 = _strict_judge(judge_fn, f"{p.pair_id}-o1", p.off_text, p.on_text)
            v2 = _strict_judge(judge_fn, f"{p.pair_id}-o2", p.on_text, p.off_text)
            pick1 = {"A": "off", "B": "on", "TIE": "tie"}[v1]
            pick2 = {"A": "on", "B": "off", "TIE": "tie"}[v2]

        if p.is_control == "planted":
            ok = (pick1 == "on" and pick2 == "on")
            controls["planted"] = controls.get("planted", True) and ok
            continue
        if p.is_control == "identical":
            ok = (pick1 == "tie" and pick2 == "tie")
            controls["identical"] = controls.get("identical", True) and ok
            continue

        if pick1 == "on" and pick2 == "on":
            on_wins += 1
        elif pick1 == "off" and pick2 == "off":
            off_wins += 1
        else:
            ties += 1
            if pick1 != pick2 and "tie" not in (pick1, pick2):
                flips += 1

    has_required = ("planted" in controls and "identical" in controls)
    controls_ok = (has_required and all(controls.values())) if require_controls else all(controls.values())
    decisive = on_wins + off_wins
    p_val = exact_two_sided_sign_test(on_wins, off_wins)
    ci_lo, ci_hi = wilson_95(on_wins, decisive)

    if leaks:
        verdict = "VOID_LEAK"
    elif not controls_ok:
        verdict = "VOID_CONTROL_FAIL"
    elif decisive >= 6 and on_wins > off_wins and p_val < 0.05:
        verdict = "AHEAD"
    elif decisive >= 6 and off_wins > on_wins and p_val < 0.05:
        verdict = "BEHIND"
    else:
        verdict = "NOT_SHOWN"

    return {
        "verdict": verdict,
        "key_sha20": key_sha20,
        "key_sig_prefix": key_sig,
        "on_wins": on_wins,
        "off_wins": off_wins,
        "ties": ties,
        "flips": flips,
        "decisive": decisive,
        "p_value": round(p_val, 4),
        "wilson_95": [ci_lo, ci_hi],
        "controls": controls,
        "leaks": leaks,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline JSONL trace classifier & leak scanner.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    pt = sub.add_parser("trace", help="Classify a JSONL session trace file")
    pt.add_argument("jsonl_path", type=Path)
    pl = sub.add_parser("leak-scan", help="Scan a file for leaked skill/arm terms")
    pl.add_argument("file_path", type=Path)
    args = parser.parse_args(argv)

    if args.cmd == "trace":
        events = [
            json.loads(ln)
            for ln in args.jsonl_path.read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        print(json.dumps(classify_trace(events)))
        return 0
    found = scan_leaks(args.file_path.read_text(encoding="utf-8"))
    if found:
        print(json.dumps({"leaks": found}), file=sys.stderr)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
