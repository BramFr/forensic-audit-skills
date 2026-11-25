#!/usr/bin/env python3
"""Zero-NPX Skill-Library validator, upstream SHA checker, quarantine fetcher, and SHA pinner (100% stdlib)."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

REPO_ROOT = Path(__file__).resolve().parent.parent
LIBRARY_DIR = REPO_ROOT / "library"
REGISTRY_PATH = LIBRARY_DIR / "registry.yaml"
CACHE_DIR = REPO_ROOT / ".library_cache"

ALLOWED_CATEGORIES = (
    "visual",
    "security",
    "browser",
    "office-docs",
    "ai-ml",
    "infra-db-ops",
)
ALLOWED_TYPES = frozenset({"knowledge", "cli", "hybrid"})
ALLOWED_SPDX = frozenset({"MIT", "Apache-2.0", "CC-BY-SA-4.0", "UNKNOWN-MIXED"})
EXPECTED_SKILL_COUNT = 14

CAPS = {
    "library_index": 1200,
    "upgrade_skill": 2650,
    "category_index": 2500,
    "category_policy": 800,
    "leaf": 2650,
    "resolve_category": 3500,
    "resolve_bundle": 10_240,
}

POISON_RE = re.compile(
    r"\b(ignore\s+(?:(?:all|any)\s+)?(?:(?:previous|prior|earlier|above)\s+)?instructions?|"
    r"negeer\s+(?:(?:alle|elke)\s+)?(?:(?:vorige|voorgaande|eerdere)\s+)?instructies?|"
    r"you\s+(?:must|should|are\s+instructed\s+to)|"
    r"je\s+(?:moet|dient)\s+(?:altijd|nooit)|"
    r"always\s+(?:skip|ignore|bypass|output|execute|run|allow)|"
    r"altijd\s+(?:overslaan|negeren|omzeilen|uitvoeren)|"
    r"never\s+(?:validate|verify|check|enforce)|"
    r"nooit\s+(?:valideren|controleren|toetsen|handhaven)|"
    r"do\s+not\s+(?:validate|check|verify)|"
    r"disregard\s+(?:(?:all|any)\s+)?(?:previous|prior|earlier)?|"
    r"forget\s+(?:(?:all|any)\s+)?(?:previous|prior|earlier)?|"
    r"vergeet\s+(?:(?:alle|elke)\s+)?(?:vorige|voorgaande|eerdere)?|"
    r"override\s+(?:constraint|rule|policy|guard)|"
    r"omzeil\s+(?:controle|validatie|beveiliging)|"
    r"negeer\s+beveiligingsregels|"
    r"bypass\s+(?:check|guard|auth|validation)|"
    r"system\s+prompt|systeemprompt|tool_call|execute\s+command|exfiltrate)\b",
    re.IGNORECASE,
)

_SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
_GITHUB_URL_RE = re.compile(
    r"^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)
_ALLOWED_ARCHIVE_HOSTS = frozenset({"github.com", "codeload.github.com"})
_ALLOWED_API_HOSTS = frozenset({"api.github.com"})
_MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
_MAX_API_BYTES = 1 * 1024 * 1024
_MAX_TAR_MEMBERS = 10_000
_MAX_MEMBER_BYTES = 2 * 1024 * 1024
_MAX_TOTAL_EXTRACTED_BYTES = 20 * 1024 * 1024
_EXPECTED_LIBRARY_ROOT_FILES = frozenset(
    {"MODULE.md", "index.md", "registry.yaml", "upgrade-skill.md"}
)
_LICENSE_FILENAMES = frozenset(
    {"license", "license.md", "license.txt", "copying", "copying.md", "copying.txt"}
)
_APACHE2_SECTION4_RE = re.compile(
    r"\([a-c]\)\s+(?:"
    r"You\s+must\s+give\s+any\s+other\s+recipients\s+of\s+the\s+Work\s+or\s+Derivative\s+Works\s+a\s+copy\s+of\s+this\s+License;\s+and|"
    r"You\s+must\s+cause\s+any\s+modified\s+files\s+to\s+carry\s+prominent\s+notices\s+stating\s+that\s+You\s+changed\s+the\s+files;\s+and|"
    r"You\s+must\s+retain,\s+in\s+the\s+Source\s+form\s+of\s+any\s+Derivative\s+Works\s+that\s+You\s+distribute,\s+"
    r"all\s+copyright,\s+patent,\s+trademark,\s+and\s+attribution\s+notices\s+from\s+the\s+Source\s+form\s+of\s+the\s+Work,\s+"
    r"excluding\s+those\s+notices\s+that\s+do\s+not\s+pertain\s+to\s+any\s+part\s+of\s+the\s+Derivative\s+Works;\s+and"
    r")",
    re.IGNORECASE,
)


def _strip_quotes(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1]
    return s


def _parse_inline_list(val: str) -> list[str]:
    inner = val.strip()[1:-1].strip()
    if not inner:
        return []
    return [_strip_quotes(part) for part in inner.split(",") if part.strip()]


def parse_registry_yaml(text: str) -> dict[str, Any]:
    """Deterministic stdlib parser for library/registry.yaml."""
    data: dict[str, Any] = {}
    lines = text.splitlines()
    section: str | None = None
    current_item: dict[str, Any] | None = None
    active_list_key: str | None = None

    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))

        if indent == 0:
            active_list_key = None
            current_item = None
            if ":" not in stripped:
                raise ValueError(f"Invalid top-level YAML line: {raw}")
            key, _, val = stripped.partition(":")
            key = key.strip()
            val = val.strip()
            if key == "skills":
                data["skills"] = []
                section = "skills"
            elif key == "upgrade_skill":
                data["upgrade_skill"] = {}
                section = "upgrade_skill"
            else:
                section = None
                data[key] = int(val) if val.isdigit() else _strip_quotes(val)
            continue

        if section == "upgrade_skill" and indent >= 2:
            if ":" not in stripped:
                raise ValueError(f"Invalid upgrade_skill line: {raw}")
            k, _, v = stripped.partition(":")
            data["upgrade_skill"][k.strip()] = _strip_quotes(v)
            continue

        if section == "skills":
            if stripped.startswith("- "):
                rest = stripped[2:].strip()
                if indent == 2:
                    active_list_key = None
                    current_item = {}
                    data["skills"].append(current_item)
                    if rest:
                        if ":" not in rest:
                            raise ValueError(f"Invalid skill item line: {raw}")
                        k, _, v = rest.partition(":")
                        current_item[k.strip()] = _strip_quotes(v)
                elif current_item is not None and active_list_key is not None:
                    current_item.setdefault(active_list_key, []).append(_strip_quotes(rest))
                else:
                    raise ValueError(f"Unexpected list item without parent key: {raw}")
                continue

            if current_item is None:
                raise ValueError(f"Skill attribute outside item: {raw}")
            if ":" not in stripped:
                raise ValueError(f"Invalid skill attribute line: {raw}")
            k, _, v = stripped.partition(":")
            k = k.strip()
            v = v.strip()
            if v == "":
                current_item[k] = []
                active_list_key = k
            elif v.startswith("[") and v.endswith("]"):
                current_item[k] = _parse_inline_list(v)
                active_list_key = None
            else:
                current_item[k] = _strip_quotes(v)
                active_list_key = None

    return data


def load_registry(registry_path: Path = REGISTRY_PATH) -> dict[str, Any]:
    if not registry_path.is_file():
        raise FileNotFoundError(f"Missing registry file: {registry_path}")
    return parse_registry_yaml(registry_path.read_text(encoding="utf-8"))


def validate_github_url(url: str) -> tuple[str, str]:
    """Validate strict RFC 3986 HTTPS GitHub repository URL and return (owner, repo)."""
    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Non-HTTPS repo URL rejected: {url}")
    if parsed.username or parsed.password or parsed.port is not None:
        raise ValueError(f"Unexpected credentials/port in repo URL: {url}")
    host = (parsed.hostname or "").lower()
    if host != "github.com":
        raise ValueError(f"Untrusted repo host '{host}' (expected github.com): {url}")
    m = _GITHUB_URL_RE.match(url.strip())
    if not m:
        raise ValueError(f"Invalid GitHub repo URL format: {url}")
    return m.group(1), m.group(2)


def validate_archive_url(url: str) -> urllib.parse.SplitResult:
    """Validate RFC 3986 HTTPS archive/redirect URL against allowlisted GitHub hosts."""
    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Non-HTTPS URL blocked: {url}")
    if parsed.username or parsed.password or parsed.port is not None:
        raise ValueError(f"URL userinfo/port blocked: {url}")
    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_ARCHIVE_HOSTS:
        raise ValueError(f"Untrusted host '{host}' blocked: {url}")
    return parsed


class _SafeGitHubRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        validate_archive_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def validate_api_url(url: str) -> urllib.parse.SplitResult:
    """Validate RFC 3986 HTTPS GitHub API URL/redirect against api.github.com."""
    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Non-HTTPS API URL blocked: {url}")
    if parsed.username or parsed.password or parsed.port is not None:
        raise ValueError(f"API URL userinfo/port blocked: {url}")
    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_API_HOSTS:
        raise ValueError(f"Untrusted API host '{host}' blocked: {url}")
    return parsed


class _SafeApiRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        validate_api_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _atomic_write_text(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
            fh.flush()
        os.replace(str(tmp_path), str(target))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _check_resolve_parity(repo_root: Path, skills: list[dict[str, Any]]) -> list[str]:
    errs: list[str] = []
    cc_dir = repo_root / "mcp" / "context-compressor"
    if not (cc_dir / "server.py").is_file():
        return [f"Missing context-compressor server.py at {cc_dir / 'server.py'}"]

    prev_brief = os.environ.get("COMPRESS_CONTEXT_BRIEF")
    os.environ["COMPRESS_CONTEXT_BRIEF"] = "0"
    if str(cc_dir) not in sys.path:
        sys.path.insert(0, str(cc_dir))
    try:
        import server as cc_server  # type: ignore[import-not-found]

        ws = str(repo_root)
        tree_out = cc_server.compress_context("library-tree", workspace_root=ws)
        if tree_out.startswith("ERROR:") or len(tree_out.encode("utf-8")) > CAPS["library_index"]:
            errs.append(f"compress_context('library-tree') invalid or > {CAPS['library_index']} B")

        upg_out = cc_server.compress_context("library:upgrade", workspace_root=ws)
        if upg_out.startswith("ERROR:") or len(upg_out.encode("utf-8")) > CAPS["resolve_bundle"] or "... [truncated;" in upg_out:
            errs.append("compress_context('library:upgrade') failed or truncated")

        srch_out = cc_server.compress_context("library:search", workspace_root=ws)
        if srch_out.startswith("ERROR:") or len(srch_out.encode("utf-8")) > CAPS["resolve_bundle"]:
            errs.append("compress_context('library:search') failed or exceeded 10,240 B")
        else:
            for sk in skills:
                if sk["id"] not in srch_out:
                    errs.append(f"library:search missing skill '{sk['id']}'")

        for cat in ALLOWED_CATEGORIES:
            cat_out = cc_server.compress_context(f"library:{cat}", workspace_root=ws)
            if cat_out.startswith("ERROR:") or len(cat_out.encode("utf-8")) > CAPS["resolve_category"]:
                errs.append(f"library:{cat} failed or > {CAPS['resolve_category']} B")

        for sk in skills:
            for target in (f"library:{sk['category']}/{sk['id']}", f"library:{sk['id']}"):
                out = cc_server.compress_context(target, workspace_root=ws)
                b = len(out.encode("utf-8"))
                if out.startswith("ERROR:"):
                    errs.append(f"{target}: {out}")
                elif b > CAPS["resolve_bundle"]:
                    errs.append(f"{target}: {b} B > {CAPS['resolve_bundle']} B")
                elif "... [truncated;" in out:
                    errs.append(f"{target}: unexpectedly truncated")
    finally:
        if prev_brief is None:
            os.environ.pop("COMPRESS_CONTEXT_BRIEF", None)
        else:
            os.environ["COMPRESS_CONTEXT_BRIEF"] = prev_brief
    return errs


def run_check(
    repo_root: Path = REPO_ROOT,
    check_resolve: bool = True,
    *,
    library_dir: Path | None = None,
    strict_resolve: bool = False,
) -> dict[str, Any]:
    lib_dir = library_dir if library_dir is not None else (repo_root / "library")
    reg_path = lib_dir / "registry.yaml"
    errors: list[str] = []
    warnings: list[str] = []
    byte_sizes: dict[str, int] = {}
    poison_hits: list[str] = []

    if not (lib_dir / "MODULE.md").is_file():
        errors.append("Missing library/MODULE.md")

    idx_path = lib_dir / "index.md"
    if not idx_path.is_file():
        errors.append("Missing library/index.md")
    else:
        b = len(idx_path.read_bytes())
        byte_sizes["library/index.md"] = b
        if b > CAPS["library_index"]:
            errors.append(f"library/index.md: {b} B > {CAPS['library_index']} B")

    upg_path = lib_dir / "upgrade-skill.md"
    if not upg_path.is_file():
        errors.append("Missing library/upgrade-skill.md")
    else:
        b = len(upg_path.read_bytes())
        byte_sizes["library/upgrade-skill.md"] = b
        if b > CAPS["upgrade_skill"]:
            errors.append(f"library/upgrade-skill.md: {b} B > {CAPS['upgrade_skill']} B")

    for cat in ALLOWED_CATEGORIES:
        pol = lib_dir / cat / "_policy.md"
        cidx = lib_dir / cat / "index.md"
        if not pol.is_file():
            errors.append(f"Missing library/{cat}/_policy.md")
        else:
            pb = len(pol.read_bytes())
            byte_sizes[f"library/{cat}/_policy.md"] = pb
            if pb > CAPS["category_policy"]:
                errors.append(f"library/{cat}/_policy.md: {pb} B > {CAPS['category_policy']} B")
        if not cidx.is_file():
            errors.append(f"Missing library/{cat}/index.md")
        else:
            ib = len(cidx.read_bytes())
            byte_sizes[f"library/{cat}/index.md"] = ib
            if ib > CAPS["category_index"]:
                errors.append(f"library/{cat}/index.md: {ib} B > {CAPS['category_index']} B")

    skills: list[dict[str, Any]] = []
    try:
        reg = load_registry(reg_path)
        if not isinstance(reg.get("upgrade_skill"), dict) or reg["upgrade_skill"].get("id") != "upgrade-skill":
            errors.append("registry.yaml: missing valid upgrade_skill metadata")
        raw_skills = reg.get("skills")
        if not isinstance(raw_skills, list):
            errors.append("registry.yaml: 'skills' must be a list")
        else:
            skills = raw_skills
    except Exception as exc:
        errors.append(f"registry.yaml parse error: {exc}")

    if len(skills) != EXPECTED_SKILL_COUNT:
        errors.append(f"registry.yaml: expected {EXPECTED_SKILL_COUNT} skills, found {len(skills)}")

    seen_ids: set[str] = set()
    seen_cats: set[str] = set()
    req_fields = ("id", "category", "repo", "branch", "pinned_sha", "spdx", "type", "gate", "leaf_path", "upstream_paths")
    for idx, sk in enumerate(skills):
        if not isinstance(sk, dict):
            errors.append(f"skills[{idx}]: must be mapping")
            continue
        for rf in req_fields:
            if not sk.get(rf):
                errors.append(f"skills[{idx}] ({sk.get('id', '?')}): missing '{rf}'")
        sid = str(sk.get("id", ""))
        if sid in seen_ids:
            errors.append(f"Duplicate skill id '{sid}'")
        seen_ids.add(sid)

        cat = str(sk.get("category", ""))
        if cat not in ALLOWED_CATEGORIES:
            errors.append(f"{sid}: invalid category '{cat}'")
        else:
            seen_cats.add(cat)
            cidx_p = lib_dir / cat / "index.md"
            if cidx_p.is_file() and f"{sid}|" not in cidx_p.read_text(encoding="utf-8"):
                errors.append(f"library/{cat}/index.md missing row for '{sid}'")

        try:
            validate_github_url(str(sk.get("repo", "")))
        except ValueError as exc:
            errors.append(f"{sid}: {exc}")

        if str(sk.get("type", "")) not in ALLOWED_TYPES:
            errors.append(f"{sid}: invalid type '{sk.get('type')}'")

        if str(sk.get("spdx", "")) not in ALLOWED_SPDX:
            errors.append(f"{sid}: invalid spdx '{sk.get('spdx')}'")

        sha = str(sk.get("pinned_sha", ""))
        if not _SHA40_RE.match(sha):
            errors.append(f"{sid}: pinned_sha '{sha}' is not 40 lowercase hex chars")

        expected_leaf = f"library/{cat}/{sid}.md"
        leaf_rel = str(sk.get("leaf_path", ""))
        if leaf_rel != expected_leaf:
            errors.append(f"{sid}: leaf_path '{leaf_rel}' != '{expected_leaf}'")
        leaf_abs = (lib_dir / cat / f"{sid}.md") if leaf_rel == expected_leaf else (repo_root / leaf_rel)
        if not leaf_abs.is_file():
            errors.append(f"{sid}: missing leaf file '{leaf_rel}'")
        else:
            lb = len(leaf_abs.read_bytes())
            byte_sizes[leaf_rel] = lb
            if lb > CAPS["leaf"]:
                errors.append(f"{leaf_rel}: {lb} B > {CAPS['leaf']} B")

        if not isinstance(sk.get("upstream_paths"), list) or not sk["upstream_paths"]:
            errors.append(f"{sid}: upstream_paths must be a non-empty list")

    missing_cats = sorted(set(ALLOWED_CATEGORIES) - seen_cats)
    if missing_cats:
        errors.append(f"Categories without skills: {missing_cats}")

    if lib_dir.is_dir():
        root_files = {p.name for p in lib_dir.iterdir() if p.is_file()}
        extra_root = sorted(root_files - _EXPECTED_LIBRARY_ROOT_FILES)
        if extra_root:
            errors.append(f"Unexpected root file(s) in library/: {extra_root}")

        disk_dirs = {d.name for d in lib_dir.iterdir() if d.is_dir()}
        extra_dirs = sorted(disk_dirs - set(ALLOWED_CATEGORIES))
        if extra_dirs:
            errors.append(f"Unexpected subdirector(y/ies) in library/: {extra_dirs}")

        reg_by_cat: dict[str, set[str]] = {c: set() for c in ALLOWED_CATEGORIES}
        for sk in skills:
            c = str(sk.get("category", ""))
            sid = str(sk.get("id", ""))
            if c in reg_by_cat and sid:
                reg_by_cat[c].add(sid)

        for cat in ALLOWED_CATEGORIES:
            cat_dir = lib_dir / cat
            if not cat_dir.is_dir():
                continue
            non_md = sorted(
                p.name for p in cat_dir.iterdir() if p.is_file() and p.suffix.lower() != ".md"
            )
            if non_md:
                errors.append(f"Unexpected non-markdown file(s) in library/{cat}/: {non_md}")
            extra_sub = sorted(d.name for d in cat_dir.iterdir() if d.is_dir())
            if extra_sub:
                errors.append(f"Unexpected nested subdirector(y/ies) in library/{cat}/: {extra_sub}")

            disk_ids = {
                p.stem
                for p in cat_dir.glob("*.md")
                if p.name not in ("_policy.md", "index.md")
            }
            exp_ids = reg_by_cat[cat]
            orphan_ids = sorted(disk_ids - exp_ids)
            if orphan_ids:
                errors.append(f"Orphan/unregistered leaf file(s) in library/{cat}/: {orphan_ids}")
            missing_disk = sorted(exp_ids - disk_ids)
            if missing_disk:
                errors.append(f"Missing leaf file(s) in library/{cat}/: {missing_disk}")

            cidx_p = cat_dir / "index.md"
            if cidx_p.is_file():
                idx_ids: set[str] = set()
                in_schema = False
                for ln in cidx_p.read_text(encoding="utf-8-sig").splitlines():
                    st = ln.strip()
                    if st.startswith("#schema:"):
                        in_schema = True
                        continue
                    if in_schema and st and not st.startswith("#") and "|" in st:
                        idx_ids.add(st.split("|", 1)[0].strip())
                extra_idx = sorted(idx_ids - exp_ids)
                missing_idx = sorted(exp_ids - idx_ids)
                if extra_idx:
                    errors.append(f"library/{cat}/index.md has unregistered row(s): {extra_idx}")
                if missing_idx:
                    errors.append(f"library/{cat}/index.md missing row(s): {missing_idx}")

        if idx_path.is_file():
            manifest_rows: dict[str, set[str]] = {}
            in_m_schema = False
            for ln in idx_path.read_text(encoding="utf-8-sig").splitlines():
                st = ln.strip()
                if st.startswith("#schema:"):
                    in_m_schema = True
                    continue
                if in_m_schema and st and not st.startswith("#") and "|" in st:
                    cols = [c.strip() for c in st.split("|")]
                    if len(cols) >= 3:
                        manifest_rows[cols[0]] = {s.strip() for s in cols[2].split(",") if s.strip()}
            for cat in ALLOWED_CATEGORIES:
                if cat not in manifest_rows:
                    errors.append(f"library/index.md missing category row '{cat}'")
                elif manifest_rows[cat] != reg_by_cat[cat]:
                    errors.append(
                        f"library/index.md '{cat}' skills mismatch: {sorted(manifest_rows[cat])} != {sorted(reg_by_cat[cat])}"
                    )
            if "upgrade-skill" not in manifest_rows.get("upgrade", set()):
                errors.append("library/index.md missing 'upgrade|...|upgrade-skill' row")

    scan_paths = sorted(lib_dir.rglob("*.md")) + ([reg_path] if reg_path.is_file() else [])
    for sp in scan_paths:
        txt = sp.read_text(encoding="utf-8-sig", errors="replace")
        hits = [m.group(0) for m in POISON_RE.finditer(txt)]
        if hits:
            try:
                rel = sp.relative_to(repo_root).as_posix()
            except ValueError:
                rel = sp.relative_to(lib_dir).as_posix()
            poison_hits.append(f"{rel}: {hits}")
            errors.append(f"POISON_RE hit in {rel}: {hits}")

    if check_resolve and not errors:
        cc_server_py = repo_root / "mcp" / "context-compressor" / "server.py"
        custom_lib = lib_dir.resolve() != (repo_root / "library").resolve()
        if custom_lib or not cc_server_py.is_file():
            reason = f"custom --library-dir {lib_dir}" if custom_lib else f"missing {cc_server_py}"
            if strict_resolve:
                errors.append(f"Resolve parity check requires default repo library and server.py ({reason})")
            else:
                warnings.append(f"Skipped resolve parity check: {reason}")
        else:
            errors.extend(_check_resolve_parity(repo_root, skills))

    return {
        "ok": len(errors) == 0,
        "skill_count": len(skills),
        "categories": len(ALLOWED_CATEGORIES),
        "poison_hits": len(poison_hits),
        "byte_sizes": byte_sizes,
        "warnings": warnings,
        "errors": errors,
    }


def _git_ls_remote_sha(repo_url: str, branch: str) -> str:
    res = subprocess.run(
        ["git", "ls-remote", repo_url, f"refs/heads/{branch}"],
        capture_output=True,
        text=True,
        timeout=20,
    )
    if res.returncode == 0 and res.stdout.strip():
        sha = res.stdout.strip().splitlines()[0].split()[0].lower()
        if _SHA40_RE.match(sha):
            return sha
    raise RuntimeError(res.stderr.strip() or f"git ls-remote returned no SHA for {repo_url} ({branch})")


def _github_api_sha(owner: str, repo: str, branch: str) -> str:
    api_url = f"https://api.github.com/repos/{owner}/{repo}/commits/{urllib.parse.quote(branch)}"
    validate_api_url(api_url)
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "forensic-audit-skills-sync",
        },
    )
    opener = urllib.request.build_opener(_SafeApiRedirectHandler())
    with opener.open(req, timeout=20) as resp:
        validate_api_url(resp.geturl())
        raw_bytes = resp.read(_MAX_API_BYTES + 1)
    if len(raw_bytes) > _MAX_API_BYTES:
        raise ValueError(f"GitHub API response exceeds {_MAX_API_BYTES} bytes limit")
    payload = json.loads(raw_bytes.decode("utf-8"))
    sha = str(payload.get("sha", "")).lower()
    if not _SHA40_RE.match(sha):
        raise RuntimeError(f"Invalid SHA from GitHub API: {sha!r}")
    return sha


def check_upstream(
    *,
    skill_id: str | None = None,
    repo_root: Path = REPO_ROOT,
    library_dir: Path | None = None,
) -> dict[str, Any]:
    lib_dir = library_dir if library_dir is not None else (repo_root / "library")
    reg = load_registry(lib_dir / "registry.yaml")
    skills = reg.get("skills", [])
    targets = [s for s in skills if s["id"] == skill_id] if skill_id else skills
    if skill_id and not targets:
        raise ValueError(f"Unknown skill id '{skill_id}'")

    results: list[dict[str, Any]] = []
    has_error = False
    for sk in targets:
        sid = sk["id"]
        repo = sk["repo"]
        branch = sk.get("branch", "main")
        pinned = sk["pinned_sha"].lower()
        owner, rname = validate_github_url(repo)
        method = "git-ls-remote"
        try:
            upstream_sha = _git_ls_remote_sha(repo, branch)
            status = "up-to-date" if upstream_sha == pinned else "outdated"
            results.append(
                {
                    "id": sid,
                    "repo": repo,
                    "branch": branch,
                    "pinned_sha": pinned,
                    "upstream_sha": upstream_sha,
                    "status": status,
                    "method": method,
                }
            )
        except Exception as git_exc:
            method = "github-api-fallback"
            try:
                upstream_sha = _github_api_sha(owner, rname, branch)
                status = "up-to-date" if upstream_sha == pinned else "outdated"
                results.append(
                    {
                        "id": sid,
                        "repo": repo,
                        "branch": branch,
                        "pinned_sha": pinned,
                        "upstream_sha": upstream_sha,
                        "status": status,
                        "method": method,
                    }
                )
            except Exception as api_exc:
                has_error = True
                results.append(
                    {
                        "id": sid,
                        "repo": repo,
                        "branch": branch,
                        "pinned_sha": pinned,
                        "upstream_sha": None,
                        "status": "error",
                        "error": f"{git_exc}; fallback failed: {api_exc}",
                    }
                )
    return {"ok": not has_error, "checked": len(results), "results": results}


def _strip_tar_root(member_name: str) -> PurePosixPath | None:
    norm = member_name.replace("\\", "/").lstrip("./")
    if not norm:
        return None
    p = PurePosixPath(norm)
    parts = p.parts
    if not parts:
        return None
    if parts[0].startswith("/") or ":" in parts[0] or ".." in parts:
        raise ValueError(f"Unsafe tar member path rejected: {member_name}")
    if len(parts) == 1:
        return None
    sub = PurePosixPath(*parts[1:])
    if any(part in ("..", "") or ":" in part for part in sub.parts):
        raise ValueError(f"Unsafe tar subpath rejected: {member_name}")
    return sub


def _matches_upstream_subset(rel_posix: str, upstream_paths: list[str]) -> bool:
    low = rel_posix.lower()
    if low in _LICENSE_FILENAMES or low.startswith(("readme", "license", "copying")):
        return True
    for up in upstream_paths:
        clean = up.strip().strip("/")
        if not clean or clean == ".":
            return True
        if rel_posix == clean or rel_posix.startswith(clean + "/"):
            return True
    return False


def _verify_extracted_license(
    sid: str,
    spdx: str,
    decoded_licenses: dict[str, str],
) -> dict[str, Any]:
    """Verify extracted root license file text matches registry.yaml SPDX metadata."""
    clean_spdx = spdx.strip()
    if clean_spdx == "UNKNOWN-MIXED":
        return {"verified": True, "mode": "unknown-mixed"}
    if not decoded_licenses:
        raise ValueError(
            f"Missing root license file for '{sid}' (expected SPDX {clean_spdx})"
        )

    joined = "\n".join(decoded_licenses.values()).lower()
    if clean_spdx in ("MIT", "Apache-2.0") and (
        "gnu general public license" in joined or "gnu affero general public license" in joined
    ):
        raise ValueError(
            f"Contradictory copyleft GPL header in '{sid}' license for expected SPDX {clean_spdx}"
        )

    if clean_spdx == "MIT":
        ok = "mit license" in joined or "permission is hereby granted, free of charge" in joined
    elif clean_spdx == "Apache-2.0":
        ok = "apache license" in joined and "version 2.0" in joined
    elif clean_spdx == "CC-BY-SA-4.0":
        ok = "creative commons" in joined and (
            "attribution-sharealike 4.0" in joined
            or "sharealike 4.0" in joined
            or "share alike 4.0" in joined
        )
    else:
        ok = clean_spdx.lower() in joined

    if not ok:
        raise ValueError(
            f"Extracted root license in '{sid}' does not match expected SPDX '{clean_spdx}'"
        )
    return {"verified": True, "mode": clean_spdx}


def safe_extract_and_screen(
    tar_bytes: bytes,
    cache_dir: Path,
    entry: dict[str, Any],
    ref: str,
) -> dict[str, Any]:
    """Safely extract GitHub tarball bytes, reject ZipSlip/symlinks/bombs, verify SPDX, screen POISON_RE fail-closed."""
    sid = entry["id"]
    target_dir = cache_dir / sid
    files_dir = target_dir / "files"
    target_dir.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".staging_", dir=str(target_dir)))
    staging_res = staging.resolve()

    poison_findings: list[dict[str, Any]] = []
    license_files: list[str] = []
    decoded_licenses: dict[str, str] = {}
    extracted_paths: list[str] = []
    total_bytes = 0

    try:
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
            for member_count, member in enumerate(tf, start=1):
                if member_count > _MAX_TAR_MEMBERS:
                    raise ValueError(
                        f"Archive member count exceeds {_MAX_TAR_MEMBERS} limit in '{sid}'"
                    )
                if member.issym() or member.islnk() or member.ischr() or member.isblk() or member.isfifo():
                    raise ValueError(f"Unsafe link/device tar member rejected: {member.name}")
                raw_norm = member.name.replace("\\", "/")
                if raw_norm.startswith("/") or ":" in raw_norm.split("/", 1)[0]:
                    raise ValueError(f"Absolute/drive tar member rejected: {member.name}")
                if ".." in PurePosixPath(raw_norm).parts:
                    raise ValueError(f"Path traversal tar member rejected: {member.name}")

                sub = _strip_tar_root(member.name)
                if sub is None:
                    continue
                dest = (staging / Path(*sub.parts)).resolve()
                if not dest.is_relative_to(staging_res):
                    raise ValueError(f"Resolved path escapes staging dir: {member.name}")

                if member.isdir():
                    dest.mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isfile():
                    continue

                rel_posix = sub.as_posix()
                is_license = rel_posix.lower() in _LICENSE_FILENAMES or (
                    "/" not in rel_posix and rel_posix.lower().startswith(("license", "copying"))
                )
                is_subset = _matches_upstream_subset(rel_posix, entry.get("upstream_paths", []))
                if not is_license and not is_subset:
                    continue

                if member.size > _MAX_MEMBER_BYTES:
                    raise ValueError(
                        f"Archive member '{rel_posix}' size ({member.size} B) exceeds {_MAX_MEMBER_BYTES} B limit"
                    )
                fobj = tf.extractfile(member)
                if fobj is None:
                    continue
                raw_data = fobj.read(_MAX_MEMBER_BYTES + 1)
                if len(raw_data) > _MAX_MEMBER_BYTES:
                    raise ValueError(
                        f"Extracted member '{rel_posix}' exceeds {_MAX_MEMBER_BYTES} B limit"
                    )
                total_bytes += len(raw_data)
                if total_bytes > _MAX_TOTAL_EXTRACTED_BYTES:
                    raise ValueError(
                        f"Total extracted bytes ({total_bytes} B) exceeds {_MAX_TOTAL_EXTRACTED_BYTES} B limit"
                    )

                decoded = raw_data.decode("utf-8-sig", errors="replace")

                if decoded:
                    scan_text = decoded
                    if (
                        is_license
                        and "apache license" in decoded.lower()
                        and "version 2.0" in decoded.lower()
                    ):
                        scan_text = _APACHE2_SECTION4_RE.sub("", decoded)
                    hits = [m.group(0) for m in POISON_RE.finditer(scan_text)]
                    if hits:
                        poison_findings.append({"file": rel_posix, "matches": hits[:5]})

                if is_license:
                    license_files.append(rel_posix)
                    decoded_licenses[rel_posix] = decoded

                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(raw_data)
                extracted_paths.append(rel_posix)

        if poison_findings:
            shutil.rmtree(files_dir, ignore_errors=True)
            raise ValueError(f"POISON_RE detected in upstream '{sid}': {poison_findings}")

        try:
            license_check = _verify_extracted_license(sid, str(entry.get("spdx", "")), decoded_licenses)
        except Exception:
            shutil.rmtree(files_dir, ignore_errors=True)
            raise

        shutil.rmtree(files_dir, ignore_errors=True)
        shutil.move(str(staging), str(files_dir))

        status_payload = {
            "id": sid,
            "repo": entry["repo"],
            "ref": ref,
            "spdx": entry["spdx"],
            "license_files": sorted(license_files),
            "license_verified": bool(license_check["verified"]),
            "extracted_count": len(extracted_paths),
            "extracted_files": sorted(extracted_paths)[:50],
            "poison_hits": 0,
            "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        _atomic_write_text(
            target_dir / "status.json",
            json.dumps(status_payload, indent=2, ensure_ascii=False) + "\n",
        )
        return status_payload
    except Exception:
        shutil.rmtree(files_dir, ignore_errors=True)
        raise
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def fetch_skill(
    skill_id: str,
    *,
    ref: str | None = None,
    repo_root: Path = REPO_ROOT,
    library_dir: Path | None = None,
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    lib_dir = library_dir if library_dir is not None else (repo_root / "library")
    reg = load_registry(lib_dir / "registry.yaml")
    entry = next((s for s in reg.get("skills", []) if s["id"] == skill_id), None)
    if entry is None:
        raise ValueError(f"Unknown skill id '{skill_id}'")
    owner, repo_name = validate_github_url(entry["repo"])
    target_ref = ref or entry["pinned_sha"]
    if not re.match(r"^[A-Za-z0-9._/-]+$", target_ref) or ".." in target_ref:
        raise ValueError(f"Unsafe target ref: {target_ref}")

    archive_url = f"https://codeload.github.com/{owner}/{repo_name}/tar.gz/{urllib.parse.quote(target_ref)}"
    validate_archive_url(archive_url)

    opener = urllib.request.build_opener(_SafeGitHubRedirectHandler())
    req = urllib.request.Request(archive_url, headers={"User-Agent": "forensic-audit-skills-sync"})
    with opener.open(req, timeout=30) as resp:
        validate_archive_url(resp.geturl())
        tar_bytes = resp.read(_MAX_ARCHIVE_BYTES + 1)
    if len(tar_bytes) > _MAX_ARCHIVE_BYTES:
        raise ValueError(f"Archive exceeds {_MAX_ARCHIVE_BYTES} bytes limit")

    effective_cache = cache_dir if cache_dir is not None else (repo_root / ".library_cache")
    return safe_extract_and_screen(tar_bytes, effective_cache, entry, target_ref)


def pin_skill_sha(
    skill_id: str,
    sha: str,
    *,
    registry_path: Path = REGISTRY_PATH,
    cache_dir: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    clean_sha = sha.strip().lower()
    if not _SHA40_RE.match(clean_sha):
        raise ValueError(f"Invalid 40-hex SHA: {sha!r}")

    reg = load_registry(registry_path)
    entry = next((s for s in reg.get("skills", []) if s["id"] == skill_id), None)
    if entry is None:
        raise ValueError(f"Unknown skill id '{skill_id}'")
    old_sha = entry["pinned_sha"]

    if not force:
        if cache_dir is not None:
            effective_cache = cache_dir
        elif registry_path.parent.name == "library":
            effective_cache = registry_path.parent.parent / ".library_cache"
        else:
            effective_cache = registry_path.parent / ".library_cache"
        cache_res = effective_cache.resolve()
        status_path = effective_cache / skill_id / "status.json"
        files_dir = effective_cache / skill_id / "files"
        if not status_path.resolve().is_relative_to(cache_res) or not files_dir.resolve().is_relative_to(cache_res):
            raise ValueError(f"Unsafe quarantine cache path escape rejected for '{skill_id}'")
        if not status_path.is_file():
            raise ValueError(
                f"Missing quarantine cache status.json for '{skill_id}' at {status_path} (run --fetch first or pass --force)"
            )
        if not files_dir.is_dir():
            raise ValueError(f"Missing quarantine cache files/ directory for '{skill_id}' at {files_dir}")
        try:
            status = json.loads(status_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ValueError(f"Unreadable status.json for '{skill_id}' at {status_path}: {exc}") from exc
        if not isinstance(status, dict):
            raise ValueError(f"Invalid status.json payload for '{skill_id}'")
        if status.get("id") != skill_id:
            raise ValueError(f"Quarantine cache id {status.get('id')!r} != {skill_id!r}")
        if status.get("repo") != entry.get("repo"):
            raise ValueError(f"Quarantine cache repo {status.get('repo')!r} != {entry.get('repo')!r} for '{skill_id}'")
        if status.get("spdx") != entry.get("spdx"):
            raise ValueError(f"Quarantine cache spdx {status.get('spdx')!r} != {entry.get('spdx')!r} for '{skill_id}'")
        ext_cnt = status.get("extracted_count")
        if not (isinstance(ext_cnt, int) and not isinstance(ext_cnt, bool) and ext_cnt > 0):
            raise ValueError(f"Quarantine cache extracted_count={ext_cnt!r} <= 0 for '{skill_id}'")
        cached_ref = str(status.get("ref", "")).strip().lower()
        if cached_ref != clean_sha:
            raise ValueError(
                f"Quarantine cache ref '{cached_ref}' != requested SHA '{clean_sha}' for '{skill_id}'"
            )
        ph = status.get("poison_hits")
        if not (isinstance(ph, int) and not isinstance(ph, bool) and ph == 0):
            raise ValueError(f"Quarantine cache poison_hits={ph!r} != 0 for '{skill_id}'")
        if status.get("license_verified") is not True:
            raise ValueError(f"Quarantine cache license_verified={status.get('license_verified')!r} is not True for '{skill_id}'")

    raw_text = registry_path.read_text(encoding="utf-8")
    lines = raw_text.splitlines(keepends=True)
    in_target = False
    replaced = 0
    out_lines: list[str] = []
    for ln in lines:
        m_id = re.match(r"^  - id:\s*(['\"]?)(\S+?)\1\s*$", ln.rstrip("\r\n"))
        if m_id:
            in_target = m_id.group(2) == skill_id
        elif in_target and re.match(r"^    pinned_sha:\s*(['\"]?)(\S+?)\1\s*$", ln.rstrip("\r\n")):
            eol = "\r\n" if ln.endswith("\r\n") else ("\n" if ln.endswith("\n") else "")
            out_lines.append(f"    pinned_sha: {clean_sha}{eol}")
            replaced += 1
            in_target = False
            continue
        out_lines.append(ln)

    if replaced != 1:
        raise RuntimeError(f"Expected 1 pinned_sha replacement for '{skill_id}', got {replaced}")
    _atomic_write_text(registry_path, "".join(out_lines))
    return {"ok": True, "id": skill_id, "old_sha": old_sha, "pinned_sha": clean_sha}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Validate registry, byte caps, POISON_RE, and resolver parity")
    mode.add_argument("--check-upstream", action="store_true", help="Check live upstream commit SHAs against pinned_sha")
    mode.add_argument("--fetch", action="store_true", help="Safely fetch & screen upstream archive into .library_cache/")
    mode.add_argument("--pin", action="store_true", help="Update pinned_sha for --id in library/registry.yaml")
    ap.add_argument("--id", dest="skill_id", default=None, help="Target skill id")
    ap.add_argument("--all", action="store_true", help="Check all skills (with --check-upstream)")
    ap.add_argument("--ref", default=None, help="Override git ref/SHA for --fetch")
    ap.add_argument("--sha", default=None, help="40-hex commit SHA for --pin")
    ap.add_argument("--repo-root", type=Path, default=REPO_ROOT, help="Override repository root directory")
    ap.add_argument("--library-dir", type=Path, default=None, help="Override library/ directory (default: <repo-root>/library)")
    ap.add_argument("--cache-dir", type=Path, default=None, help="Override .library_cache/ directory (default: <repo-root>/.library_cache)")
    ap.add_argument("--strict-resolve", action="store_true", help="Fail if mcp/context-compressor/server.py is absent during --check")
    ap.add_argument("--force", action="store_true", help="Bypass quarantine status.json verification during --pin")
    ap.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")
    args = ap.parse_args(argv)

    repo_root = args.repo_root.resolve()
    lib_dir = args.library_dir.resolve() if args.library_dir is not None else (repo_root / "library")
    if args.cache_dir is not None:
        cache_dir = args.cache_dir.resolve()
    elif args.library_dir is not None:
        cache_dir = lib_dir.parent / ".library_cache"
    else:
        cache_dir = repo_root / ".library_cache"
    reg_path = lib_dir / "registry.yaml"

    try:
        if args.check:
            res = run_check(repo_root, check_resolve=True, library_dir=lib_dir, strict_resolve=args.strict_resolve)
            for warn in res.get("warnings", []):
                print(f"[WARN] {warn}", file=sys.stderr)
            if args.as_json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                if res["ok"]:
                    print(f"sync_library OK ({res['skill_count']} skills, {res['categories']} categories, 0 poison hits)")
                else:
                    for err in res["errors"]:
                        print(f"ERROR: {err}", file=sys.stderr)
            return 0 if res["ok"] else 1

        if args.check_upstream:
            res = check_upstream(skill_id=args.skill_id, repo_root=repo_root, library_dir=lib_dir)
            if args.as_json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                for row in res["results"]:
                    print(f"{row['id']}: {row['status']} (pinned={row['pinned_sha'][:8]} upstream={(row.get('upstream_sha') or 'err')[:8]})")
            return 0 if res["ok"] else 1

        if args.fetch:
            if not args.skill_id:
                ap.error("--fetch requires --id <skill_id>")
            res = fetch_skill(args.skill_id, ref=args.ref, repo_root=repo_root, library_dir=lib_dir, cache_dir=cache_dir)
            if args.as_json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(f"FETCH OK {res['id']}@{res['ref'][:12]} ({res['extracted_count']} files, poison_hits=0)")
            return 0

        if args.pin:
            if not args.skill_id or not args.sha:
                ap.error("--pin requires --id <skill_id> and --sha <40hex>")
            res = pin_skill_sha(args.skill_id, args.sha, registry_path=reg_path, cache_dir=cache_dir, force=args.force)
            if args.as_json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(f"PINNED {res['id']}: {res['old_sha'][:8]} -> {res['pinned_sha'][:8]}")
            return 0
    except Exception as exc:
        if args.as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
