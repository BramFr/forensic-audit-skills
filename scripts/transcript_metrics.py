#!/usr/bin/env python3
"""Pure-stdlib Antigravity transcript_full.jsonl metrics & baseline comparison CLI."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import re
import sys

_BRIEF_ID_RE = re.compile(r"\bbrief-id:([0-9a-f]+)\b", re.IGNORECASE)
_SEARCH_WEB_BLOCK_RE = re.compile(r"Blocked built-in ['\"]search_web['\"]", re.IGNORECASE)
_EDIT_ERROR_RE = re.compile(
    r"(?:^|\n)\s*(?:encountered error in step execution:|error:|no edits were applied\b|target content not found\b|command exited with code [1-9]\d*)",
    re.IGNORECASE,
)


def _norm_path(raw: str) -> str:
    s = raw.strip().replace("\\", "/")
    return os.path.normcase(os.path.normpath(s)) if s else ""


def _safe_int(val: object) -> int:
    if isinstance(val, bool) or val is None:
        return 0
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val) if math.isfinite(val) else 0
    if isinstance(val, str):
        s = val.strip()
        if s.lstrip("-").isdigit():
            return int(s)
    return 0


def _is_edit_error_text(text: str) -> bool:
    return bool(_EDIT_ERROR_RE.search(text))


def _extract_system_message_text(entry: dict) -> str:
    parts: list[str] = []
    for key in ("content", "systemMessage"):
        val = entry.get(key)
        if isinstance(val, str) and val:
            parts.append(val)
        elif isinstance(val, dict):
            for sub_k in ("systemMessage", "text", "message", "content"):
                sv = val.get(sub_k)
                if isinstance(sv, str) and sv:
                    parts.append(sv)
    return "\n".join(parts)


def analyze_transcript(path: Path) -> dict:
    raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    entries: list[dict] = []
    parse_errors = 0
    for ln in raw_lines:
        ln_s = ln.strip()
        if not ln_s:
            continue
        try:
            obj = json.loads(ln_s)
        except Exception:
            parse_errors += 1
            continue
        if isinstance(obj, dict):
            entries.append(obj)
        else:
            parse_errors += 1

    user_inputs = 0
    planner_turns = 0
    checkpoints = 0
    models: Counter[str] = Counter()
    input_tokens = 0
    cache_read_tokens = 0
    output_tokens = 0
    ctx_per_turn: list[int] = []
    miss_gt_30k: list[int] = []

    read_file_total = 0
    read_slices: set[tuple[str, object, object, object]] = set()
    read_files_only: set[str] = set()
    edit_file_total = 0
    edit_file_errors = 0
    manage_task_counts: Counter[str] = Counter()
    judge_launches = 0

    playbook_msgs = 0
    playbook_chars = 0
    playbook_bids: list[str] = []
    playbook_broad_msgs = 0
    playbook_broad_chars = 0
    search_web_blocks = 0

    n = len(entries)
    for i, entry in enumerate(entries):
        etype = str(entry.get("type") or "")
        if etype == "USER_INPUT":
            user_inputs += 1
        elif etype == "CHECKPOINT":
            checkpoints += 1
        elif etype == "SYSTEM_MESSAGE":
            content = _extract_system_message_text(entry)
            if (
                "PLAYBOOK_BRIEF_PTR:" in content
                or "PLAYBOOK MANIFEST:" in content
                or "brief-id:" in content
            ):
                playbook_msgs += 1
                playbook_chars += len(content)
                if m := _BRIEF_ID_RE.search(content):
                    playbook_bids.append(m.group(1))
            if "PLAYBOOK" in content or "DO NOT USE" in content:
                playbook_broad_msgs += 1
                playbook_broad_chars += len(content)
        elif etype == "GENERIC":
            content = str(entry.get("content") or "")
            if _SEARCH_WEB_BLOCK_RE.search(content):
                search_web_blocks += 1
        elif etype == "PLANNER_RESPONSE":
            planner_turns += 1
            model_name = str(entry.get("model") or "unknown")
            models[model_name] += 1
            in_t = _safe_int(entry.get("input_tokens"))
            cr_t = _safe_int(entry.get("cache_read_tokens"))
            out_t = _safe_int(entry.get("output_tokens"))
            input_tokens += in_t
            cache_read_tokens += cr_t
            output_tokens += out_t
            ctx = in_t + cr_t
            ctx_per_turn.append(ctx)
            # Skip cold-start Turn 1 when measuring mid-session KV-cache misses > 30k.
            if planner_turns > 1 and in_t > 30_000:
                miss_gt_30k.append(in_t)

            tcs = entry.get("tool_calls") or []
            if not isinstance(tcs, list):
                tcs = []
            generic_results: list[dict] = []
            j = i + 1
            while j < n and len(generic_results) < len(tcs):
                nxt = entries[j]
                nt = str(nxt.get("type") or "")
                if nt in ("PLANNER_RESPONSE", "USER_INPUT"):
                    break
                if nt == "GENERIC":
                    generic_results.append(nxt)
                j += 1

            for idx, tc in enumerate(tcs):
                if not isinstance(tc, dict):
                    continue
                tname = str(tc.get("name") or "")
                args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
                if tname == "read_file":
                    read_file_total += 1
                    raw_p = str(args.get("Path") or args.get("path") or args.get("file_path") or "")
                    np = _norm_path(raw_p)
                    if np:
                        read_files_only.add(np)
                        sl = args.get("StartLine") if "StartLine" in args else args.get("start_line")
                        el = args.get("EndLine") if "EndLine" in args else args.get("end_line")
                        bo = args.get("ByteOffset") if "ByteOffset" in args else args.get("byte_offset")
                        read_slices.add((np, sl, el, bo))
                elif tname == "edit_file":
                    edit_file_total += 1
                    if idx < len(generic_results):
                        rc = str(generic_results[idx].get("content") or "")
                        if _is_edit_error_text(rc):
                            edit_file_errors += 1
                elif tname == "manage_task":
                    act = str(args.get("Action") or args.get("action") or "unknown")
                    manage_task_counts[act] += 1
                elif tname == "invoke_subagent":
                    agent = str(
                        args.get("TypeName")
                        or args.get("AgentName")
                        or args.get("agentName")
                        or args.get("name")
                        or ""
                    ).lower()
                    if "judge" in agent:
                        judge_launches += 1

    total_in_ctx = input_tokens + cache_read_tokens
    total_tokens = total_in_ctx + output_tokens
    cache_hit_pct = round(100.0 * cache_read_tokens / total_in_ctx, 2) if total_in_ctx > 0 else 0.0
    avg_ctx_per_turn = round(total_in_ctx / planner_turns, 1) if planner_turns > 0 else 0.0
    peak_ctx = max(ctx_per_turn) if ctx_per_turn else 0
    read_unique_slices = len(read_slices)
    playbook_dup_brief_ids = len(playbook_bids) - len(set(playbook_bids))

    return {
        "lines": len(raw_lines),
        "parse_errors": parse_errors,
        "user_inputs": user_inputs,
        "planner_turns": planner_turns,
        "turns_per_request": round(planner_turns / user_inputs, 2) if user_inputs > 0 else 0.0,
        "models": dict(models),
        "input_tokens": input_tokens,
        "cache_read_tokens": cache_read_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "cache_hit_pct": cache_hit_pct,
        "avg_ctx_per_turn": avg_ctx_per_turn,
        "peak_ctx": peak_ctx,
        "cache_misses_gt_30k": {
            "count": len(miss_gt_30k),
            "uncached_sum": sum(miss_gt_30k),
            "max": max(miss_gt_30k) if miss_gt_30k else 0,
        },
        "checkpoints": checkpoints,
        "read_file_total": read_file_total,
        "read_file_unique_norm": read_unique_slices,
        "read_file_unique_files": len(read_files_only),
        "read_file_dupes": max(0, read_file_total - read_unique_slices),
        "edit_file_total": edit_file_total,
        "edit_file_errors": edit_file_errors,
        "manage_task_counts": dict(manage_task_counts),
        "judge_launches": judge_launches,
        "playbook_msgs": playbook_msgs,
        "playbook_chars": playbook_chars,
        "playbook_dup_brief_ids": playbook_dup_brief_ids,
        "playbook_broad_msgs": playbook_broad_msgs,
        "playbook_broad_chars": playbook_broad_chars,
        "search_web_blocks": search_web_blocks,
    }


def _compute_deltas(current: dict, baseline: dict) -> dict:
    deltas: dict = {}
    for k, cur_v in current.items():
        if k not in baseline:
            continue
        base_v = baseline[k]
        if isinstance(cur_v, (int, float)) and isinstance(base_v, (int, float)) and not isinstance(cur_v, bool) and not isinstance(base_v, bool):
            diff = cur_v - base_v
            deltas[k] = round(diff, 2) if isinstance(diff, float) else diff
        elif isinstance(cur_v, dict) and isinstance(base_v, dict):
            sub: dict = {}
            for sk, sv in cur_v.items():
                if sk in base_v and isinstance(sv, (int, float)) and isinstance(base_v[sk], (int, float)) and not isinstance(sv, bool) and not isinstance(base_v[sk], bool):
                    d = sv - base_v[sk]
                    sub[sk] = round(d, 2) if isinstance(d, float) else d
            if sub:
                deltas[k] = sub
    return deltas


def _format_table(metrics: dict, deltas: dict | None = None) -> str:
    lines = ["metric                         | value" + (" | delta" if deltas is not None else "")]
    lines.append("-" * (60 if deltas is not None else 44))
    for k, v in metrics.items():
        val_str = json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else str(v)
        if deltas is not None and k in deltas:
            dv = deltas[k]
            d_str = json.dumps(dv, ensure_ascii=False) if isinstance(dv, dict) else (f"+{dv}" if isinstance(dv, (int, float)) and dv > 0 else str(dv))
            lines.append(f"{k:<30} | {val_str} | {d_str}")
        else:
            lines.append(f"{k:<30} | {val_str}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze Antigravity transcript_full.jsonl metrics.")
    parser.add_argument("transcript", help="Path to transcript_full.jsonl")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")
    parser.add_argument("--compare", metavar="BASELINE_JSON", help="Compare against baseline metrics JSON file")
    args = parser.parse_args(argv)

    tpath = Path(args.transcript)
    if not tpath.is_file():
        print(f"Error: transcript not found: {tpath}", file=sys.stderr)
        return 1

    metrics = analyze_transcript(tpath)
    deltas: dict | None = None
    if args.compare:
        bpath = Path(args.compare)
        if not bpath.is_file():
            print(f"Error: baseline JSON not found: {bpath}", file=sys.stderr)
            return 1
        try:
            baseline = json.loads(bpath.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"Error: invalid baseline JSON ({bpath}): {exc}", file=sys.stderr)
            return 1
        if not isinstance(baseline, dict):
            print(f"Error: baseline JSON must be an object, got {type(baseline).__name__}", file=sys.stderr)
            return 1
        if isinstance(baseline.get("metrics"), dict) and "planner_turns" not in baseline:
            baseline = baseline["metrics"]
        deltas = _compute_deltas(metrics, baseline)

    if args.as_json:
        out = {**metrics, "deltas": deltas} if deltas is not None else metrics
        print(json.dumps(out, indent=2, ensure_ascii=False))
    else:
        print(_format_table(metrics, deltas))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
