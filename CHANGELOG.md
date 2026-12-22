# Changelog

All notable changes to **Forensic Audit Skills** are documented in this file.

## [Unreleased]

### Added
- **`skills/docs-first-planner` (`feature/55`):** Canonical pure-stdlib `scripts/safe_sanitize.py` (single source of truth for `POISON_RE`, ECMA-48/C1/Unicode stripping, and symlink/reparse checks), optional `references/golden_pipeline.json` schema validation in `scripts/security_gate.py`, deprecated-script cross-check (`tools/_deprecated/`, `scripts/_deprecated/`) in `docs_tool.py check`, bounded `DO NOT USE` brief injection (`<= 500 B`) in `docs_tool.py brief --hook`, and byte-lossless rollback + strict `max_bytes + 1` reads in `scripts/do_not_use.py`.
- **`mcp/context-compressor`:** `section="--grep:term1,term2@N"` (ctx_search for logs/big files): BM25-ranked hit lines (in-memory SQLite FTS5, porter) with +-N context and line numbers, hard-capped at <= 9,500 B; substring fallback without FTS5.
- **`docs_tool.py lookup`:** FTS5 porter stem matching for evidence rows and playbook lines (e.g. `caching` finds `cached`); stem-only hits rank below literal matches. In-memory index, nothing persisted.

### Removed
- **Breaking (pure Antigravity packaging):** Removed `.claude-plugin/plugin.json`, `hooks/claude-hooks.json`, `CLAUDE.md`, and Claude Code Plugin Marketplace install instructions from `README.md`, `SECURITY.md`, and `hooks/MODULE.md`.

### Fixed
- **`mcp/web-search`:** DuckDuckGo now answers HTTP 202 bot challenges (and the `ddgs` backends are rate-limited/blocked), so search returned nothing. Added a direct Bing HTML fallback tier (`_search_bing_fallback`, decodes `/ck/a` click links); errors from all tiers are reported.

### Changed
- **`mcp/web-search`:** search cascade order is now `ddgs` (primary) -> Bing HTML (`curl_cffi`) -> DuckDuckGo html (last resort), so a host network that cannot reach the DDG web IP no longer waits on the html endpoint first. Unit tests stay offline via an autouse fixture that disables the ddgs/Bing tiers unless a test overrides them.

## [1.0.0] - 2026-11-25

First complete release consolidating the core skills, progressive Skill-Tree, clean-room skill library, 3-harness lifecycle hooks, isolated subagents, and Dual-Channel MCP servers.

### Added
- **Five Core Skills & Progressive Skill-Tree (`skills/`):** `forensic-audit`, `forensic-security-audit`, `forensic-site-audit`, `docs-first-planner` (with `docs_tool.py`), and `first-principles-architect`, refactored into lean `SKILL.md` routers with on-demand `references/tree/` nodes around `l0-kernel-invariants.md`.
- **Three Isolated Subagents (`.agents/agents/`):** `forensic-executor`, `forensic-docs`, and read-only `blind-mcp-judge` supporting 2-wave parallel execution with zero Wave 1 file overlap.
- **3-Harness Lifecycle Hooks (`hooks/`):** `pre_tool_guard_hook.py`, `archive_block_hook.py`, `verification_gate_hook.py`, `stop_quality_hook.py`, and `playbook_brief_hook.py` supporting Antigravity, GitHub Copilot CLI, and Claude Code.
- **Zero-NPX Clean-Room Skill Library (`library/`, `scripts/sync_library.py`):** 14 SHA-pinned external domain skills across 6 categories (`visual`, `security`, `browser`, `office-docs`, `ai-ml`, `infra-db-ops`) plus `upgrade-skill`, screened with `POISON_RE`, tar-bomb/symlink/ZipSlip guards, and SPDX license verification on explicit SPDX entries (`--pin`, with explicit `--force` override).
- **Companion Dual-Channel MCP Servers (`mcp/`):**
  - `web-search` (`search_website`): DuckDuckGo + `ddgs`, 3-tier `curl_cffi`/CMP/SPA Playwright fetch, subprocess PDF extraction, SQLite WAL + RFC 9111 `ETag` cache, outline-first (`<= 1,200 B`) and `<= 9,500 B` batch slack budgets, fail-closed `403`/CAPTCHA handling, and 1-step `404` recovery.
  - `context-compressor` (`compress_context`): lossless multi-path compression (`<= 10,240 B`), Python/TS/JS AST `--signatures` & `--impact`, edit-safe `--raw-lines`/`--exact-symbol`/`--raw-section`, Positional Pipe-DSV, RFC 8259 JSON minification, and `skill-tree`/`library-tree` routing.
- **Cross-Harness Packaging & Security:** `gemini-extension.json`, scoped `.cursor/rules/forensic-audit.mdc`, `CLAUDE.md`, `GEMINI.md`, `CURSOR.md`, `EXAMPLES.md`, and `SECURITY.md`.
