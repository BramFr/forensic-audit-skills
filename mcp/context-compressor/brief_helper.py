"""M8 stdlib helper for context-compressor auto-brief injection."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re

_PB_ITEM_RE = re.compile(r"^\d{2,}-.+\.md$")
_PB_EV_RE = re.compile(r"\bEV-[A-Za-z0-9_-]+\b")
_PB_POISON_RE = re.compile(
    r"\b(?:ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions?|you\s+must\s+ignore|system\s+prompt|tool_call|execute\s+command|exfiltrate)\b",
    re.IGNORECASE,
)


def parse_roots(workspace_root: str | None) -> list[Path]:
    if not workspace_root:
        return [Path.cwd().resolve()]
    parts = [s.strip() for s in re.split(r"[;,\r\n]+|" + re.escape(os.pathsep), workspace_root) if s.strip()]
    return [Path(s).expanduser().resolve() for s in parts if Path(s).expanduser().exists()] or [Path.cwd().resolve()]


def discover_playbook_docs(path_hint: Path, workspace_root: str | None) -> tuple[Path, list[Path]] | None:
    """Walk up from path_hint / workspace roots to find docs/index.md + docs/playbook/*.md."""
    candidates: list[Path] = [path_hint if path_hint.is_dir() else path_hint.parent]
    if workspace_root:
        candidates.extend(parse_roots(workspace_root))
    checked: set[Path] = set()
    for start in candidates:
        try:
            cur = start.resolve()
        except Exception:
            continue
        for _ in range(10):
            docs_dir = cur if cur.name == "docs" else (cur / "docs")
            if docs_dir in checked:
                break
            checked.add(docs_dir)
            pb_dir = docs_dir / "playbook"
            if (docs_dir / "index.md").is_file() and pb_dir.is_dir():
                pbs = [p for p in sorted(pb_dir.glob("*.md")) if p.is_file() and _PB_ITEM_RE.match(p.name)]
                if pbs:
                    return docs_dir, pbs
            if cur.parent == cur:
                break
            cur = cur.parent
    return None


def _build_brief_payload(docs_dir: Path, pb_files: list[Path], query: str | None, max_bytes: int) -> tuple[str, str]:
    ev_dir = docs_dir / "web_evidence"
    ev_count, stale_count = 0, 0
    ev_tiers: dict[str, str] = {}
    if ev_dir.is_dir():
        for ef in sorted(ev_dir.glob("*.md")):
            if not ef.is_file():
                continue
            for ln in ef.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                st = ln.strip()
                if not st.startswith("EV-") or "|" not in st:
                    continue
                cols = [c.strip() for c in st.split("|")]
                if len(cols) in (6, 9):
                    ev_count += 1
                    ev_tiers[cols[0]] = f"T{cols[8]}" if len(cols) == 9 else "L"
                    if cols[5] == "volatile-verify-t":
                        stale_count += 1
    q_terms = [t.lower() for t in re.split(r"\W+", query or "") if len(t) >= 2]
    prio = ("parameters", "failure modes", "decision rules", "expectations", "procedures", "mechanism")
    facets: set[str] = set()
    scored: list[tuple[int, str]] = []
    for pf in pb_files:
        txt = pf.read_text(encoding="utf-8-sig", errors="replace")
        pb_id = pf.stem
        if txt.lstrip().startswith("---") and txt.count("---") >= 2:
            fm = txt.split("---", 2)[1]
            m_id = re.search(r"^id\s*:\s*(.+)$", fm, re.MULTILINE)
            if m_id:
                pb_id = m_id.group(1).strip()
        sec = ""
        for ln in txt.splitlines():
            st = ln.strip()
            if st.startswith("## "):
                sec = st[3:].strip()
                continue
            if not st or st.startswith("#") or (st.startswith("|") and set(st.replace("|", "").replace("-", "").replace(":", "").strip()) == set()):
                continue
            if _PB_POISON_RE.search(st):
                continue
            sl = sec.lower()
            if sl.startswith("evidence index") and "|" in st:
                parts = st.split("|")
                if len(parts) >= 5 and parts[4].strip():
                    facets.add(parts[4].strip())
                continue
            if not any(sl.startswith(h) for h in prio):
                continue
            hits = sum(1 for t in q_terms if t in st.lower() or t in sl) if q_terms else 0
            sc = hits * 4 + (2 if sl.startswith(("parameters", "failure modes")) else 1)
            evs = list(dict.fromkeys(_PB_EV_RE.findall(st)))[:3]
            ev_tag = " [" + ",".join(f"{e}({ev_tiers.get(e, '?')})" for e in evs) + "]" if evs else ""
            scored.append((-sc, f"- [{pb_id}#{sec[:16]}] {st[:115]}{ev_tag}"))
    scored.sort(key=lambda x: (x[0], x[1]))
    manifest_core = f"MANIFEST: playbooks={len(pb_files)} facets={len(facets)} ev={ev_count} volatile={stale_count}"
    header_lines = ["## Playbook brief (auto)", manifest_core]
    footer_placeholder = "brief-id:000000000000"
    used = sum(len(x.encode("utf-8")) + 1 for x in header_lines) + len(footer_placeholder.encode("utf-8"))
    body_items: list[str] = []
    for _, item in scored:
        ib = len(item.encode("utf-8")) + 1
        if used + ib > max_bytes:
            break
        body_items.append(item)
        used += ib
    hash_payload = "\n".join([manifest_core, *body_items])
    bid = hashlib.sha256(hash_payload.encode("utf-8")).hexdigest()[:12]
    one_line = f"## Playbook brief (auto)\n{manifest_core} | brief-id:{bid}"
    lines = [*header_lines, *body_items, f"brief-id:{bid}"]
    full_block = "\n".join(lines)
    if len(full_block.encode("utf-8")) > max_bytes:
        full_block = one_line
    return full_block, one_line


def append_auto_playbook_brief(
    text: str, *, path_hint: Path, workspace_root: str | None, query: str | None, budget_cap: int
) -> str:
    """Append delimited <=1.2 KB Playbook brief keeping output <= budget_cap; fail-safe on errors."""
    brief_mode = os.environ.get("COMPRESS_CONTEXT_BRIEF", "1").strip().lower()
    if brief_mode == "0" or text.startswith("ERROR:"):
        return text
    try:
        found = discover_playbook_docs(path_hint, workspace_root)
        if not found:
            return text
        docs_dir, pb_files = found
        base_b = len(text.encode("utf-8"))
        if base_b >= budget_cap:
            return text
        room = budget_cap - base_b - 2
        if room <= 0:
            return text
        full_block, one_line = _build_brief_payload(docs_dir, pb_files, query, min(1200, room))
        try:
            resolved_hint = path_hint.resolve()
            is_pb_or_ev_or_dir = (
                resolved_hint.is_dir()
                or resolved_hint.is_relative_to((docs_dir / "playbook").resolve())
                or resolved_hint.is_relative_to((docs_dir / "web_evidence").resolve())
            )
        except Exception:
            is_pb_or_ev_or_dir = False
        use_full = (brief_mode == "full") or is_pb_or_ev_or_dir
        chosen = one_line if (not use_full or room < 300) else full_block
        if len(chosen.encode("utf-8")) <= room:
            return f"{text}\n\n{chosen}"
        if len(one_line.encode("utf-8")) <= room:
            return f"{text}\n\n{one_line}"
        bare = one_line.split("\n", 1)[-1]
        if len(bare.encode("utf-8")) <= room:
            return f"{text}\n\n{bare}"
    except Exception:
        return text
    return text
