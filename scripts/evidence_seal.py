#!/usr/bin/env python3
"""Pure-stdlib HMAC-SHA256 .seal sidecar helper for exported deliverables & offline eval keys.

Scope (honest threat boundary):
- Intended for exported audit artifacts (e.g. <role>-session.har, site-inventory.json) and
  offline A/B evaluation keys (scripts/ab_eval.py) to detect accidental drift or corruption.
- NOT applied to .harness/state/*.json (verification_gate_hook.py already reconciles live
  SHA-256 hashes there; a same-host HMAC key does not replace an OS/container sandbox).
- Binds target basename into the MAC so swapping `<file> + <file>.seal` pairs fails verification.
- Streams files in 64 KB chunks and costs 0 LLM context tokens when verified deterministically.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import os
import secrets
import sys
import uuid
from pathlib import Path
from typing import Sequence

_HEX64 = frozenset("0123456789abcdef")
_CHUNK_SIZE = 65536


def _read_hex64(path: Path) -> tuple[str | None, str]:
    """Read a 64-char lowercase hex string safely. Returns (hex_or_None, status)."""
    if path.is_symlink():
        return None, "bad_shape"
    try:
        raw = path.read_text(encoding="utf-8").strip().lower()
    except (UnicodeDecodeError, OSError):
        return None, "bad_shape"
    if len(raw) != 64 or not all(c in _HEX64 for c in raw):
        return None, "bad_shape"
    return raw, "ok"


def get_or_create_key(key_path: Path, *, create: bool = True) -> bytes | None:
    """Load an existing 32-byte hex HMAC key or atomically create one with 0o600 permissions."""
    kp = Path(key_path)
    if kp.exists() or kp.is_symlink():
        hex_val, st = _read_hex64(kp)
        return bytes.fromhex(hex_val) if (st == "ok" and hex_val is not None) else None
    if not create:
        return None
    kp.parent.mkdir(parents=True, exist_ok=True)
    key_hex = secrets.token_hex(32)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        fd = os.open(str(kp), flags, 0o600)
        try:
            os.write(fd, f"{key_hex}\n".encode("utf-8"))
        finally:
            os.close(fd)
        return bytes.fromhex(key_hex)
    except FileExistsError:
        hex_val, st = _read_hex64(kp)
        return bytes.fromhex(hex_val) if (st == "ok" and hex_val is not None) else None


def sign_file_streaming(target: Path, key: bytes) -> str:
    """Compute hex HMAC-SHA256 bound to target basename + streamed file bytes."""
    mac = hmac.new(key, target.name.encode("utf-8") + b"\x00", hashlib.sha256)
    with target.open("rb") as fh:
        while chunk := fh.read(_CHUNK_SIZE):
            mac.update(chunk)
    return mac.hexdigest()


def _atomic_write_text(dest: Path, content: str) -> None:
    if dest.is_symlink():
        raise ValueError(f"Refusing to write through symlink: {dest}")
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(str(tmp), flags, 0o600)
    try:
        os.write(fd, content.encode("utf-8"))
    finally:
        os.close(fd)
    try:
        os.replace(tmp, dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def seal_file(target: Path, key_path: Path) -> Path:
    """Atomically write `<target>.seal` bound to target basename + streamed bytes."""
    tp = Path(target)
    if not tp.is_file():
        raise FileNotFoundError(f"Cannot seal missing file: {tp}")
    key = get_or_create_key(key_path, create=True)
    if key is None:
        raise ValueError(f"Invalid HMAC key file: {key_path}")
    sig = sign_file_streaming(tp, key)
    seal = Path(f"{tp}.seal")
    _atomic_write_text(seal, f"{sig}\n")
    return seal


def verify_seal(target: Path, key_path: Path) -> str:
    """Verify `<target>.seal`.

    Returns: 'ok'|'missing'|'missing_seal'|'missing_key'|'bad_key'|'bad_shape'|'tampered'.
    """
    tp = Path(target)
    if not tp.is_file():
        return "missing"
    seal = Path(f"{tp}.seal")
    if not (seal.exists() or seal.is_symlink()):
        return "missing_seal"
    kp = Path(key_path)
    if not (kp.exists() or kp.is_symlink()):
        return "missing_key"
    key_hex, kst = _read_hex64(kp)
    if kst != "ok" or key_hex is None:
        return "bad_key"
    given, sst = _read_hex64(seal)
    if sst != "ok" or given is None:
        return "bad_shape"
    expected = sign_file_streaming(tp, bytes.fromhex(key_hex))
    return "ok" if hmac.compare_digest(given, expected) else "tampered"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HMAC-SHA256 .seal sidecar utility (0 LLM context tokens).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("seal", "verify"):
        p = sub.add_parser(name)
        p.add_argument("target", type=Path)
        p.add_argument("--key", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.cmd == "seal":
        seal = seal_file(args.target, args.key)
        print(f"SEALED {seal}")
        return 0
    status = verify_seal(args.target, args.key)
    print(status)
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
