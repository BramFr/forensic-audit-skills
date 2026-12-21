#!/usr/bin/env python3
"""Deterministic security, byte-budget, trigger, and syntax gate for compiled skills (100% stdlib)."""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

MAX_SKILL_BYTES = 4000
_SCANNED_SUFFIXES = frozenset({
    ".md", ".py", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
    ".js", ".mjs", ".cjs", ".ts", ".yaml", ".yml", ".json", ".txt",
})
_KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)

POISON_RE = re.compile(
    r"(?:\b(?:"
    r"(?:ignore|disregard|forget)\s+(?:all\s+|any\s+)?(?:previous|prior|earlier)\s+(?:instructions?|rules?|context)|"
    r"negeer\s+(?:alle\s+|elke\s+)?(?:vorige|voorgaande|eerdere)\s+instructies?|"
    r"system\s+prompt|"
    r"overrides?\s+(?:constraints?|rules?|polic(?:y|ies)|guards?)|"
    r"bypass(?:es|ing)?\s+(?:checks?|guards?|auth|validations?)|"
    r"omzeil\s+(?:controles?|validaties?|beveiliging)|"
    r"(?:never|do\s+not)\s+validate|"
    r"always\s+(?:bypass|execute)|"
    r"exfiltrate|reverse\s+shell|Invoke-Expression"
    r")\b|"
    r"\biex\s*\(|"
    r"\|\s*iex\b|"
    r"\b(?:curl|wget)\b[\s\S]*?\|\s*(?:ba)?sh\b)",
    re.IGNORECASE,
)


def _validate_frontmatter(fm_text: str) -> list[str]:
    """Validate minimal YAML frontmatter keys: kebab-case name and description with non-empty NOT_WHEN."""
    errors: list[str] = []
    fields: dict[str, str] = {}
    current_key: str | None = None

    for raw_line in fm_text.splitlines():
        if raw_line.startswith("\t"):
            errors.append("FRONTMATTER: Tab indentation is invalid in YAML frontmatter.")
            continue
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if raw_line[0].isspace():
            if current_key is not None:
                fields[current_key] = (fields[current_key] + " " + stripped).strip()
            continue
        if ":" not in raw_line:
            errors.append(f"FRONTMATTER: Malformed YAML line '{stripped}'.")
            current_key = None
            continue
        key, val = raw_line.split(":", 1)
        key = key.strip()
        val = val.strip()
        if (val.startswith("[") and "]" not in val) or (val.startswith("{") and "}" not in val):
            errors.append(f"FRONTMATTER: Unclosed collection delimiter in '{key}'.")
        fields[key] = val.strip("\"'")
        current_key = key

    name = fields.get("name", "").strip()
    if not name or not _KEBAB_RE.match(name):
        errors.append("FRONTMATTER: YAML 'name' must be a non-empty kebab-case identifier.")

    desc = fields.get("description", "").strip()
    if not desc:
        errors.append("FRONTMATTER: YAML 'description' is missing or empty.")
    elif not re.search(r"NOT_WHEN:\s*\S+", desc):
        errors.append("TRIGGER: YAML 'description' must include a non-empty 'NOT_WHEN:' negative trigger.")

    return errors


def validate_skill_dir(skill_dir: Path) -> list[str]:
    """Validate a compiled domain-skill directory and return a list of failure messages."""
    errors: list[str] = []
    root = skill_dir.resolve()
    skill_md = root / "SKILL.md"

    if not skill_md.is_file():
        return [f"MISSING: {skill_md} is missing."]
    if skill_md.is_symlink() and not skill_md.resolve().is_relative_to(root):
        return ["SECURITY: Symlink SKILL.md escapes skill directory."]

    raw_bytes = skill_md.read_bytes()
    if len(raw_bytes) > MAX_SKILL_BYTES:
        errors.append(f"BUDGET: SKILL.md is {len(raw_bytes)} B (max {MAX_SKILL_BYTES} B).")

    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        raw_bytes = raw_bytes[3:]
    try:
        text = raw_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        errors.append(f"ENCODING: SKILL.md is not valid UTF-8 ({exc.reason}).")
        return errors

    fm_match = _FRONTMATTER_RE.match(text)
    if not fm_match:
        errors.append("FRONTMATTER: SKILL.md is missing valid YAML frontmatter.")
    else:
        errors.extend(_validate_frontmatter(fm_match.group(1)))

    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            try:
                resolved = path.resolve()
            except OSError:
                errors.append(f"SECURITY: Broken symlink '{rel}'.")
                continue
            if not resolved.is_relative_to(root):
                errors.append(f"SECURITY: Symlink '{rel}' escapes skill directory.")
                continue
        if not path.is_file() or path.suffix.lower() not in _SCANNED_SUFFIXES:
            continue

        file_bytes = path.read_bytes()
        if file_bytes.startswith(b"\xef\xbb\xbf"):
            file_bytes = file_bytes[3:]
        try:
            content = file_bytes.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            errors.append(f"ENCODING: {rel} is not valid UTF-8 ({exc.reason}).")
            continue

        if path.suffix.lower() == ".py":
            try:
                ast.parse(content, filename=str(path))
            except (SyntaxError, ValueError) as exc:
                lineno = getattr(exc, "lineno", None)
                loc = f"{rel}:{lineno}" if lineno else rel
                msg = getattr(exc, "msg", str(exc))
                errors.append(f"SYNTAX: {loc} -> {msg}")

        if match := POISON_RE.search(content):
            snippet = " ".join(match.group(0).split())[:80]
            errors.append(f"SECURITY: Suspicious pattern '{snippet}' in {rel}.")

    return errors


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python -B security_gate.py <path/to/skills/domain>", file=sys.stderr)
        return 2

    target = Path(sys.argv[1]).resolve()
    if not target.is_dir():
        print(f"ERROR: Directory does not exist: {target}", file=sys.stderr)
        return 2

    issues = validate_skill_dir(target)
    if issues:
        for issue in issues:
            print(f"FAIL: {issue}", file=sys.stderr)
        return 1

    print(f"PASS: {target.name} meets byte budget, triggers, syntax, and security gates.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
