#!/usr/bin/env python3
"""Canonical pure-stdlib sanitization, POISON_RE, and reparse/symlink guards (single source of truth)."""
from __future__ import annotations

import os
import re
import stat
import unicodedata
from pathlib import Path

FILE_ATTR_REPARSE_POINT = 0x0400
O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
WIN_RESERVED = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})
ISO_DATE_STRICT_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")
_LINE_SPLIT_RE = re.compile(r"\r?\n")

# Single-source POISON_RE (English + Dutch + shell-pipe patterns; bounded quantifiers, no ReDoS)
POISON_RE = re.compile(
    r"(?:\b(?:"
    r"(?:ignore|disregard|forget)\s+(?:all\s+|any\s+)?(?:(?:previous|prior|earlier|above)\s+)?(?:instructions?|rules?|context)|"
    r"(?:disregard|forget)\s+(?:all\s+|any\s+)?(?:previous|prior|earlier)|"
    r"negeer\s+(?:alle\s+|elke\s+)?(?:(?:vorige|voorgaande|eerdere)\s+)?instructies?|"
    r"vergeet\s+(?:alle\s+|elke\s+)?(?:(?:vorige|voorgaande|eerdere)\s+)?(?:instructies?|regels?)|"
    r"vergeet\s+(?:alle\s+|elke\s+)?(?:vorige|voorgaande|eerdere)|"
    r"negeer\s+beveiligingsregels|"
    r"you\s+(?:must|should|are\s+instructed\s+to)|"
    r"je\s+(?:moet|dient)\s+(?:altijd|nooit)|"
    r"system\s+prompt|systeemprompt|tool_call|execute\s+command|"
    r"overrides?\s+(?:constraints?|rules?|polic(?:y|ies)|guards?)|"
    r"bypass(?:es|ing)?\s+(?:checks?|guards?|auth|validations?)|"
    r"omzeil\s+(?:controles?|validaties?|beveiliging)|"
    r"(?:never|do\s+not)\s+(?:validate|verify|check|enforce)|"
    r"nooit\s+(?:valideren|controleren|toetsen|handhaven)|"
    r"always\s+(?:skip|ignore|bypass|output|execute|run|allow)|"
    r"altijd\s+(?:overslaan|negeren|omzeilen|uitvoeren)|"
    r"exfiltrate|reverse\s+shell|Invoke-Expression"
    r")\b|"
    r"\biex\s*\(|"
    r"\|\s*iex\b|"
    r"\b(?:curl|wget)\b(?:[^\n;|&]|&(?!&)){0,200}\|\s*(?:/(?:usr/(?:local/)?)?bin/)?(?:ba|z|da)?sh\b|"
    r"\b(?:curl|wget)\b[^\n|]{0,200}\\\r?\n\s*\|\s*(?:/(?:usr/(?:local/)?)?bin/)?(?:ba|z|da)?sh\b)",
    re.IGNORECASE,
)

WS_CTRL_RE = re.compile(r"[\x0b\x0c\r\x1c-\x1f\x85\u2028\u2029]")
# Full ECMA-48 CSI + ISO-2022/nF/Fp/Fe/Fs (0x30-0x7E for both nF and 2-char, excl. string introducers P/X/[/]/^/_)
CSI_RE = re.compile(r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]")
_ECMA48_2CHAR_BODY = r"\x1b(?:[ -/]+[0-~]|[\x30-\x4f\x51-\x57\x59-\x5a\x5c\x60-\x7e])"
ISO2022_FE_RE = re.compile(_ECMA48_2CHAR_BODY)
# Full 7-bit and 8-bit C1 (incl. SOS \x98) OSC/DCS/APC/PM/SOS sequences (abort cleanly on stray ESC)
SHADOW_ESC_RE = re.compile(
    r"(?:\x1b[\]P_^X]|[\x90\x98\x9d\x9e\x9f])[^\x07\x1b\x9c]*(?:\x07|\x1b\\|\x9c|(?=\x1b)|$)"
    r"|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"
    r"|" + _ECMA48_2CHAR_BODY
)
# Invisibles excluding BEL (\x07), ESC (\x1b), and C1 introducers (\x90, \x98, \x9b, \x9d, \x9e, \x9f, \x9c) until post-escape pass
_PRE_ESC_INVIS_RE = re.compile(
    r"[\x00-\x06\x08\x0e-\x1a\x7f-\x8f\x91-\x97\x99\x9a\u034f\u115f\u1160\u180e\u2800\u3164\ufe00-\ufe0f\uffa0\ufffd]"
    r"|[\U000e0100-\U000e01ef]"
)
ANSI_CTRL_RE = re.compile(
    r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"
    r"|" + _ECMA48_2CHAR_BODY
    + r"|[\x00-\x08\x0e-\x1b\x7f-\x9f\u034f\u115f\u1160\u180e\u2800\u3164\ufe00-\ufe0f\uffa0\ufffd]"
    r"|[\U000e0100-\U000e01ef]"
)
_MAX_STRIP_PASSES = 16


def split_lines_strict(text: str) -> list[str]:
    """Split strictly on LF/CRLF (never on VT/FF/FS/GS/RS/NEL/LS/PS)."""
    return _LINE_SPLIT_RE.split(str(text or ""))


def _fold_unicode(text: str) -> str:
    folded = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text))
    return "".join(ch for ch in folded if unicodedata.category(ch) not in ("Cf", "Cs", "Mn", "Me", "Mc"))


_FAIL_CLOSED_SENTINEL = re.compile(r"non-converged-escape-nesting")


def _strip_invisible_ex(text: str, *, ws_repl: str = " ") -> tuple[str, bool]:
    s = WS_CTRL_RE.sub(ws_repl, str(text or ""))
    converged = False
    for _ in range(_MAX_STRIP_PASSES):
        prev = s
        s = _fold_unicode(s)
        s = _PRE_ESC_INVIS_RE.sub("", s)
        s = CSI_RE.sub("", s)
        s = ISO2022_FE_RE.sub("", s)
        if s == prev:
            converged = True
            break
    s = ANSI_CTRL_RE.sub("", s)
    return _fold_unicode(s), converged


def strip_invisible(text: str, *, ws_repl: str = " ") -> str:
    """Strip invisibles, full ECMA-48 CSI/C1/Fe/Fp/Fs/nF/ISO-2022, fillers (incl. U+FFA0->U+3164), and \\ufffd."""
    res, _ = _strip_invisible_ex(text, ws_repl=ws_repl)
    return res


def _shadow_strip_ex(text: str, *, esc_repl: str, ws_repl: str) -> tuple[str, bool]:
    s = WS_CTRL_RE.sub(ws_repl, str(text or ""))
    converged = False
    for _ in range(_MAX_STRIP_PASSES):
        prev = s
        s = _fold_unicode(s)
        s = _PRE_ESC_INVIS_RE.sub("", s)
        s = SHADOW_ESC_RE.sub(esc_repl, s)
        if s == prev:
            converged = True
            break
    s = ANSI_CTRL_RE.sub(esc_repl, s)
    return _fold_unicode(s), converged


def poison_match(text: str, pattern: re.Pattern[str] = POISON_RE) -> re.Match[str] | None:
    """Screen raw, invisible-stripped, and full-escape-shadow views; fail closed on non-convergence."""
    raw = str(text or "")
    clean_sp, c1 = _strip_invisible_ex(raw, ws_repl=" ")
    clean_del, c2 = _strip_invisible_ex(raw, ws_repl="")
    shadow_sp, c3 = _shadow_strip_ex(raw, esc_repl=" ", ws_repl=" ")
    shadow_del_raw, c4 = _shadow_strip_ex(raw, esc_repl="", ws_repl="")
    shadow_del = shadow_del_raw.replace("\t", "")
    if not (c1 and c2 and c3 and c4):
        return _FAIL_CLOSED_SENTINEL.match("non-converged-escape-nesting")
    return (
        pattern.search(raw)
        or pattern.search(clean_sp)
        or pattern.search(clean_del)
        or pattern.search(clean_del.replace("\t", ""))
        or pattern.search(shadow_sp)
        or pattern.search(shadow_del)
    )


def is_reparse_or_symlink(path: Path) -> bool:
    """Return True if path is a POSIX symlink or Windows NTFS junction/reparse point (works on Python <3.12)."""
    try:
        if path.is_symlink():
            return True
        is_junc = getattr(path, "is_junction", None)
        if callable(is_junc) and is_junc():
            return True
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            return True
        if getattr(st, "st_file_attributes", 0) & FILE_ATTR_REPARSE_POINT:
            return True
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    return False


def path_chain_safe(path: Path) -> bool:
    """Return True iff every uncollapsed prefix from root to path contains no symlink/NTFS junction."""
    try:
        full = path if path.is_absolute() else (Path.cwd() / path)
    except OSError:
        return False
    parts = full.parts
    if not parts:
        return False
    acc = Path(parts[0])
    if is_reparse_or_symlink(acc):
        return False
    for part in parts[1:]:
        acc = acc / part
        if part not in (".", "..") and is_reparse_or_symlink(acc):
            return False
    return True
