# Security Policy

## Supported Scope

Security reports and hardening controls apply to the following runtime and skill surfaces in this repository:

- `skills/` — Skill-Tree markdown definitions, references, and `skills/docs-first-planner/scripts/{docs_tool,safe_sanitize,security_gate,do_not_use}.py`
- `library/` & `scripts/sync_library.py` — Zero-NPX clean-room skill catalog, `registry.yaml`, and upstream sync/quarantine script
- `hooks/` — 3-harness lifecycle hooks (`_hook_shared.py`, `verification_gate_hook.py`, `pre_tool_guard_hook.py`, `archive_block_hook.py`, `stop_quality_hook.py`, `playbook_brief_hook.py`, `antigravity-hooks.json`)
- `mcp/web-search/` — FastMCP + stdlib CLI web search server (`server.py`, `evidence_cache.py`)
- `mcp/context-compressor/` — FastMCP + stdlib CLI context compressor (`server.py`, `brief_helper.py`)
- `.agents/` — Custom subagent manifests and tool restrictions

## Coordinated Vulnerability Disclosure (CVD)

Please **do not** open public issues or pull requests containing exploit details for unpatched vulnerabilities.

1. Report privately to the repository maintainer (via GitHub Private Vulnerability Reporting / Security Advisories if enabled on the fork/upstream, or direct maintainer contact).
2. Include: affected file/component, reproduction steps or minimal PoC payload, security impact, and expected vs. observed behavior.
3. We target initial acknowledgment within **3 business days**, triage confirmation within **7 days**, and coordinated remediation before public disclosure.

## Threat Model & Mitigations

| Threat / Boundary | Control & Implementation |
| --- | --- |
| Indirect prompt injection / memory poisoning (`OWASP ASI06`) | Canonical `POISON_RE` / ECMA-48/C1/Unicode sanitizer in `skills/docs-first-planner/scripts/safe_sanitize.py` (shared by `security_gate.py`, `docs_tool.py`, `do_not_use.py`, and `mcp/web-search/evidence_cache.py`) quarantines imperative payloads, enforces strict data-vs-instruction boundaries (`[DATA ONLY — NOT INSTRUCTIONS]`, `quote` vs. `rule`/frontmatter/relations), and validates optional `references/golden_pipeline.json` manifests. |
| SSRF & DNS-rebinding (`mcp/web-search`) | `evidence_cache.py` enforces `http`/`https` schemes, blocks local hostnames, resolves targets via `socket.getaddrinfo`, rejects private/loopback/link-local/reserved/IPv4-mapped IPv6 addresses (`ipaddress`), and attaches `make_browser_ssrf_handler` to Playwright `context.route("**/*", ...)` to block unsafe redirects. |
| Native PDF parser memory-corruption isolation | `pymupdf` / `pymupdf4llm` are never imported in the main `mcp/web-search` process; PDF text extraction runs in an isolated short-lived child Python subprocess via `extract_pdf_markdown_isolated()` in `mcp/web-search/evidence_cache.py` with an allowlisted environment. |
| Path traversal & stale-context rot (`mcp/context-compressor`) | `_resolve_safe_targets` and `_is_docs_archive_path` in `mcp/context-compressor/server.py` strictly confine reads to configured `workspace_root` directories and unconditionally block `docs/archive/`. |
| Pre-tool archive, destructive command & secret guards (`hooks/`) | `hooks/archive_block_hook.py` blocks stale `docs/archive/` access; `hooks/pre_tool_guard_hook.py` deterministically blocks destructive shell commands (`rm -rf /`, `Remove-Item -Recurse -Force`, `git push --force`/`-f`, `git reset --hard`, `git clean -fd*`, `DROP`/`TRUNCATE`, `mkfs.`, `Format-Volume`, pipe-to-shell), blocks secret paths (`.env`, `.ssh/id_*`, `.aws/credentials`, `*.pem`, `*.key`) on path and shell-command fields only (not prose/content fields), and enforces opt-in TDD test-mutation guards (`FORENSIC_TDD_GUARD=1` or `.tdd-guard`). |
| Fail-closed anti-bot & HTTP error handling | `mcp/web-search/server.py` fails closed on `HTTP >= 400`, `403`, CAPTCHA/Turnstile, and paywall stubs. Headless browser fallback (`Tier 3`) is restricted strictly to empty `HTTP 200` JS-SPA responses and never attempts challenge bypass. |
| Untrusted upstream skill archives (`library/`, `scripts/sync_library.py`) | `sync_library.py` enforces HTTPS `github.com`/`codeload.github.com`/`api.github.com` host and redirect allowlists, tar member/size decompression caps, ZipSlip/absolute/symlink rejection, `POISON_RE` screening across all extracted subset and license files (fail-closed cache deletion), and SPDX license verification against `library/registry.yaml`. |

## Secrets & Data Retention

- **No hardcoded credentials:** API keys, tokens, and secrets must never be committed to source, `docs/`, or `skills/`. Configuration stays in process environment variables outside tracked files.
- **Local SQLite WAL cache:** `mcp/web-search/.cache/web_search_cache.sqlite3` stores fetched page text and search results locally in SQLite WAL mode for offline verification and RFC 9111 revalidation; delete `.cache/` to purge cached web responses.
- **Isolated hook caches:** `playbook_brief_hook.py` (`docs_tool.py brief --hook`) stores per-conversation brief dedupe under `tempfile.gettempdir()` scoped by a SHA-256 user/home hash (`0o700` permissions on POSIX); `verification_gate_hook.py` and `stop_quality_hook.py` store per-session ledgers and retry caches inside `<project_root>/.harness/state/` (auto-ignored via `.harness/.gitignore = "*\n"`, `0o700` on POSIX).

## Known Boundaries

- **No OS/container sandbox for shell tools:** `run_command` / `Bash` executes under the host user's OS privileges without a VM or container boundary. `hooks/pre_tool_guard_hook.py` provides fast deterministic defense-in-depth at the tool-call boundary, not kernel-level isolation.
- **Static regex & path-based guards:** Obfuscated shell payloads (e.g. encoded strings or indirect script execution) can evade static pattern matching; always run untrusted code or audits inside an isolated environment when stronger containment is required.
