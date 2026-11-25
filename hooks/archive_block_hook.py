#!/usr/bin/env python3
"""Dual-harness static PreToolUse hook blocking path/shell access to docs/archive/ (<5 ms, zero YAML/file I/O)."""
from __future__ import annotations

import json
from pathlib import Path
import posixpath
import re
import sys

_HOOKS_DIR = str(Path(__file__).resolve().parent)
if _HOOKS_DIR not in sys.path:
    sys.path.insert(0, _HOOKS_DIR)
import _hook_shared as hs  # noqa: E402

_REASON = "Access to docs/archive/ is blocked to prevent stale side-quest context rot."
_ARCHIVE_RE = re.compile(r"(?<![A-Za-z0-9_-])docs/archive(?![A-Za-z0-9_-])", re.IGNORECASE)
_TOKEN_SPLIT_RE = re.compile(r"[\s\"'`=,;()<>\[\]{}]+")


def _has_normalized_archive(raw: str) -> bool:
    collapsed = re.sub(r"/+", "/", raw.replace("\\", "/"))
    if _ARCHIVE_RE.search(posixpath.normpath(collapsed)):
        return True
    return any(tok and _ARCHIVE_RE.search(posixpath.normpath(tok)) for tok in _TOKEN_SPLIT_RE.split(collapsed))


def _targets_archive(payload) -> bool:
    if not isinstance(payload, dict):
        return False
    return any(_has_normalized_archive(raw) for raw in hs.extract_path_strings(payload)) or any(
        _has_normalized_archive(cmd) for cmd in hs.extract_shell_commands(payload)
    )


def main() -> None:
    argv = sys.argv[1:]
    try:
        raw_stdin = sys.stdin.read()
    except Exception:
        hs.emit_pre_allow(hs.detect_harness(None, argv), hs.is_agy_runtime(None, argv))
    if not raw_stdin or not raw_stdin.strip():
        hs.emit_pre_allow(hs.detect_harness(None, argv), hs.is_agy_runtime(None, argv))
    try:
        payload = json.loads(raw_stdin)
    except Exception:
        hs.emit_pre_allow(hs.detect_harness(None, argv), hs.is_agy_runtime(None, argv))
    pl_dict = payload if isinstance(payload, dict) else None
    harness = hs.detect_harness(pl_dict, argv)
    norm_payload = hs.parse_json_strings(payload) if isinstance(payload, (dict, list)) else payload
    if _targets_archive(norm_payload):
        hs.emit_pre_deny(harness, _REASON)
    hs.emit_pre_allow(harness, hs.is_agy_runtime(pl_dict, argv))


if __name__ == "__main__":
    main()
