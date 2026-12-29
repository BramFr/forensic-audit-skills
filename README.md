# Forensic Audit Skills

> Zero-trust verification, first-principles planning, and crawl-driven site & security audits for AI coding agents — backed by deterministic lifecycle hooks, isolated subagents, a clean-room skill library, and lossless MCP tools.

AI coding agents are built to be agreeable. Without hard verification boundaries, they compile code, get an HTTP 200, take a screenshot, and declare success — while assumptions, security gaps, broken persistence, and UX defects slip through.

**Forensic Audit Skills** replaces "looks good to me" with evidence-gated workflows across any domain or codebase.

| Without Forensic Audit Skills | With Forensic Audit Skills |
|---|---|
| `POST /save -> 200 OK` treated as proof | Verified `state_before != state_after` in DB, UI, logs, and HAR |
| Hardcoded selectors break on copy/UI edits | Runtime crawl via Accessibility Tree & backend schemas |
| Agent jumps straight into code on vague prompts | Risk-tiered (`Tier 0–3`) research & scoped Grill before editing |
| Self-approved edits & unverified claims | Deterministic hooks + read-only `blind-mcp-judge` gate before commit/push |
| Context bloat from loading huge docs & web pages | Progressive Skill-Tree + lossless `compress_context` & outline-first `search_website` |

---

## Quick Install

Works across **Google Antigravity**, **Gemini CLI**, **Cursor**, **GitHub Copilot CLI**, and any client supporting the open [Agent Skills](https://agentskills.io) (`SKILL.md`) format.

### Gemini CLI

```bash
gemini extensions install https://github.com/BramFr/forensic-audit-skills
```

Installs the skills together with [`gemini-extension.json`](gemini-extension.json) and [`GEMINI.md`](GEMINI.md).

### Cursor

Copy [`.cursor/rules/forensic-audit.mdc`](.cursor/rules/forensic-audit.mdc) (and optionally `skills/`) into your project. The rule uses scoped activation (`alwaysApply: false`, matching `docs/**`, `skills/**`, `mcp/**`, `hooks/**`, `.agents/**`) so unrelated folders pay zero token overhead. See [`CURSOR.md`](CURSOR.md).

### Any Agent Skills Client (Codex, Antigravity, OpenCode, etc.)

Install via the Agent Skills CLI or copy folders manually:

```bash
npx skills add BramFr/forensic-audit-skills
```

Or copy `skills/` (plus `.agents/agents/` and `hooks/` if your harness supports custom subagents and hooks) into your project's `.agents/` or global skills directory (for example `~/.claude/skills/` or `~/.gemini/skills/`).

### Companion MCP Servers (`web-search` & `context-compressor`)

Both MCP servers are optional but unlock keyless primary-source verification (`search_website`) and lossless progressive loading (`compress_context`). Sync their environments with `uv`:

```bash
uv sync --directory mcp/web-search
uv sync --directory mcp/context-compressor
```

Register them in your client's MCP configuration (`~/.claude.json`, `.cursor/mcp.json`, or `~/.gemini/config/mcp_config.json`):

```json
{
  "mcpServers": {
    "web-search": {
      "command": "uv",
      "args": ["run", "--directory", "/absolute/path/to/forensic-audit-skills/mcp/web-search", "python", "server.py"]
    },
    "context-compressor": {
      "command": "uv",
      "args": ["run", "--directory", "/absolute/path/to/forensic-audit-skills/mcp/context-compressor", "python", "server.py"]
    }
  }
}
```

Both servers also run directly as zero-overhead **Dual-Channel stdlib CLIs** (no `fastmcp`/`pydantic` startup cost on CLI calls):

```bash
python mcp/web-search/server.py "OWASP ASVS session management" -o 1
python mcp/context-compressor/server.py skill-tree
python mcp/context-compressor/server.py domain-tree
```

---

## What's Inside

### 1. Six Core Skills (Progressive Skill-Tree)

Each skill provides a compact `SKILL.md` router that loads detailed phase rules on demand via `compress_context` (`skill-tree` / `skill:<node>`) from `references/tree/` leaves (with `first-principles-architect` routing into `docs-first-planner` and `forensic-audit` tree leaves), keeping base context lean.

| Skill | Use it to | Addresses |
|---|---|---|
| [`forensic-audit`](skills/forensic-audit/SKILL.md) | Audit and fact-check AI outputs in any domain (code, plans, advice, specs, calculations, failures) | Fake green, silent assumptions, unverified claims, guesswork fixes |
| [`forensic-security-audit`](skills/forensic-security-audit/SKILL.md) | Scoped security review: map attack surface, test safely, prove exploitability, fix, and re-test | Security theater, leaked secrets, weak auth/authz, unsafe AI/agent boundaries |
| [`forensic-site-audit`](skills/forensic-site-audit/SKILL.md) | Crawl-driven E2E web audit against a live backend with HAR recordings, DB checks, and PNG inspection | Brittle selectors, mocked tests, untested routes, UX & accessibility defects |
| [`docs-first-planner`](skills/docs-first-planner/SKILL.md) | Risk-tiered (`Tier 0–3`) planning workflow (`Intake -> 0.5 Skill Check -> Research -> Audit -> Grill -> Plan -> Persist`) with [`docs_tool.py`](skills/docs-first-planner/scripts/docs_tool.py) & [`security_gate.py`](skills/docs-first-planner/scripts/security_gate.py) | Vibe coding, duplicate/conflicting plans, lost rationale |
| [`meta-skill-compiler`](skills/meta-skill-compiler/SKILL.md) | Rule-of-3 domain-skill compiler (`SKILL.md` + `rubric.md` + `verify.py` + `learnings.md`), `security_gate.py`, cross-client sync, and `audit-skills` sweep (auto-activated at Phase 0.5 of `docs-first-planner`) | Repeated low-quality workflows, unvalidated skills, stale skill sprawl |
| [`first-principles-architect`](skills/first-principles-architect/SKILL.md) | Domain-neutral 7-dimension (`D1–D7`) intake, systems analysis, and verified build loop without `./docs` tracking | Guessed parameters, hidden side effects, placebo options, leftover scaffolding |

### Compiled Domain Skills

- [`realtime-graphics-architect`](domain-skills/realtime-graphics-architect/SKILL.md) — Hidden domain skill in `domain-skills/realtime-graphics-architect/` (not visible in Antigravity `<skills>` auto-discovery; routed strictly via `docs-first-planner` -> `compress_context("domain:realtime-graphics-architect")`). 98-layer real-time graphics, shaders, PBR/NPR look-dev, VFX, game feel & GPU/CPU frametime architect (`verify.py` + `rubric.md`).

### 2. Three Isolated Subagents (`.agents/agents/`)

Non-trivial execution runs in two waves (`max 3` subagents) with strict role separation and zero file overlap in Wave 1:

| Subagent | Wave | Role & Guardrails |
|---|---|---|
| [`forensic-executor`](.agents/agents/forensic-executor/agent.md) | Wave 1 | Implements code, skill, and config changes; runs targeted verification in a sandboxed execution policy |
| [`forensic-docs`](.agents/agents/forensic-docs/agent.md) | Wave 1 | Persists local `./docs/` plans, evidence, and `docs/index.md` via `docs_tool.py` (never overlaps Wave 1 executor files) |
| [`blind-mcp-judge`](.agents/agents/blind-mcp-judge/agent.md) | Wave 2 | Read-only adversarial verifier (`model: pro`) with `web-search` & `context-compressor` MCP access and **zero write or shell tools** |

### 3. Deterministic Lifecycle Hooks (`hooks/`)

Cross-harness lifecycle hooks supporting **Antigravity** (`--antigravity`, [`hooks/antigravity-hooks.json`](hooks/antigravity-hooks.json)), **GitHub Copilot CLI** (`--copilot`), and **Claude Code** (`--claude`), with shared payload/ledger helpers in [`hooks/_hook_shared.py`](hooks/_hook_shared.py) and documented in [`hooks/MODULE.md`](hooks/MODULE.md):

| Hook | Lifecycle Event | Deterministic Guarantee |
|---|---|---|
| [`pre_tool_guard_hook.py`](hooks/pre_tool_guard_hook.py) | `PreToolUse` | Blocks destructive shell commands (`rm -rf`, `git push --force`, `git reset --hard`, `DROP`/`TRUNCATE`, pipe-to-shell), blocks path access to secret files (`.env`, SSH keys, `*.pem`/`*.key`), and enforces optional TDD test-mutation guards (`FORENSIC_TDD_GUARD=1` / `.tdd-guard`) |
| [`archive_block_hook.py`](hooks/archive_block_hook.py) | `PreToolUse` | Blocks tool file/command access to stale `docs/archive/` paths without triggering false positives on prose or search queries |
| [`verification_gate_hook.py`](hooks/verification_gate_hook.py) | `Pre/PostToolUse`, `PostInvocation`, `SubagentStop` (`--subagent-stop`) | Tracks first-seen `State 0` in local `.harness/state/`, validates `.py`/`.json`/`.toml`/`.xml`/`.yaml`/`.md` syntax & structure on every edit, routes web searches through `web-search` MCP when configured, and blocks `git commit`, `git push`, and `gh pr` until `blind-mcp-judge` returns `PASS` |
| [`stop_quality_hook.py`](hooks/stop_quality_hook.py) | `Stop` | Runs `docs_tool check` (when local `docs/index.md` exists), runs changed Python AST/test checks, and blocks stopping on unresolved `corrupt_files` or `unjudged_edits` (with retry loop caps) |
| [`playbook_brief_hook.py`](hooks/playbook_brief_hook.py) | `SessionStart`, `PreInvocation` | Injects deduplicated session briefs when local `./docs/playbook/` files exist |

### 4. Zero-NPX Clean-Room Skill Library (`library/`)

A curated catalog of **14 domain skill references across 6 categories** plus [`upgrade-skill`](library/upgrade-skill.md), pinned to exact upstream commit SHAs in [`library/registry.yaml`](library/registry.yaml) and verified offline by [`scripts/sync_library.py`](scripts/sync_library.py) — loaded on demand via `compress_context("library-tree")` without running `npx` or `npm` at runtime.

- **Categories:** `visual` (`ui-ux-pro-max-skill`, `impeccable`, `vercel-agent-skills`, `remotion-skills`) · `security` (`cloudflare-security-audit`, `trailofbits-skills`) · `browser` (`agent-browser`, `playwright-cli`) · `office-docs` (`anthropics-office-mcp`) · `ai-ml` (`huggingface-skills`) · `infra-db-ops` (`microsoft-azure-skills`, `supabase-postgres`, `devops-k8s-sec`, `sentry-debugging`)
- **Supply-chain hardening:** HTTPS GitHub allowlists, tar-bomb and symlink/ZipSlip rejection, `POISON_RE` prompt-injection screening, explicit SPDX license verification (`UNKNOWN-MIXED` skipped), and gated SHA pinning (`--pin`, with explicit `--force` override). See [`SECURITY.md`](SECURITY.md).

### 5. Companion Dual-Channel MCP Tools (`mcp/`)

| Server | Key Capabilities |
|---|---|
| [`mcp/web-search`](mcp/web-search/README.md) (`search_website`) | Keyless DuckDuckGo + `ddgs` search; 3-tier fetch (`curl_cffi` TLS impersonation, CMP consent unwrap, SPA-only Playwright fallback); isolated subprocess PDF-to-Markdown (`pymupdf`); fail-closed on `403`, CAPTCHA, and paywall stubs; 1-step `404`/`410` recovery; SQLite WAL + RFC 9111 `ETag` cache; outline-first (`<= 1,200 B` outlines, `<= 3,000 B` sections) and `<= 9,500 B` batch slack budgets |
| [`mcp/context-compressor`](mcp/context-compressor/README.md) (`compress_context`) | 100% lossless multi-path compression (`<= 10` paths/call, `<= 10,240 B` budget); Python/TS/JS AST `--signatures` and cross-file `--impact`; edit-safe `--raw-lines`, `--exact-symbol`, and `--raw-section`; Positional Pipe-DSV (`#schema:`) and RFC 8259 JSON minification; `skill-tree`, `library-tree`, and `domain-tree` (`domain:<name>`) routing |

---

## How It Works

### Evidence & Audit Discipline

1. **Zero-Trust & Dual-Anchor Selection:** Claims start as hypotheses. Audits select high-impact and high-uncertainty checkpoints with explicit checks and thresholds (no filler items).
2. **Evidence Classes:** Every conclusion separates what was executed, measured, sourced from primary documents, calculated, reasoned, or left for user verification (`claim > evidence` becomes unverified).
3. **Cache-First & Primary Sources:** Checks local evidence first, searches live via `search_website`, and opens the primary specification, law, standard, or documentation rather than relying on snippets.
4. **7-Step Root-Cause Diagnosis:** On failures, all skills follow **Discover → Quote (masked) → Origin Signal → Guard (preserve safety limits) → Hypotheses (≤ 3) → Fix → Confirm**.
5. **Closed-Loop Repair & Blind Review:** Non-trivial edits are verified structurally, tested against `state_before != state_after`, and audited by `blind-mcp-judge` before commit or push.

### Site Audit Standards (`forensic-site-audit`)

Routes, form fields, and buttons are discovered at runtime from the app, router/OpenAPI specs, and the Accessibility Tree — **zero hardcoded selectors**.

| Criterion | Default Measured Threshold |
|---|---|
| Target size (Fitts' Law) | `>= 44x44` CSS px |
| Text contrast | `>= 4.5:1` (`>= 3:1` for large text & UI components) |
| Layout | No overlap, horizontal overflow, or clipped text |
| Interaction states | Visible focus, hover, active, disabled, and loading states |
| Network & runtime health | Embedded HAR captured per role, zero console errors, SQL persistence verified |

**Requirements for live site audits:** a running app and backend, Playwright with Chromium, read access to the database for persistence checks, and credentials supplied via environment variables (never inline).

---

## Usage

Describe what you need — the matching skill triggers automatically:

```text
Audit this migration plan before I run it.
Fact-check this technical recommendation against primary sources.
Do a scoped security audit of src/auth/ and verify whether secrets or authz checks are safe.
Crawl the whole site, record HARs and screenshots, and show me what is broken.
Design a new notification pipeline — ask only the questions that change the outcome first.
```

- Default replies are **compact**. Ask for `"full report"` or `"show audit trail"` to inspect every checkpoint table and source trail.
- See [`EXAMPLES.md`](EXAMPLES.md) for concrete before/after examples, project context blocks, and domain-neutral failure diagnoses.

---

## Repository Layout

```text
forensic-audit-skills/
├── .agents/agents/             # Isolated subagents (forensic-executor, forensic-docs, blind-mcp-judge)
├── .cursor/rules/              # Scoped Cursor project rule (.mdc)
├── domain-skills/              # Hidden domain skills (routed via docs-first-planner & domain:<name>)
│   ├── index.md                # Domain skills manifest (domain-tree)
│   └── realtime-graphics-architect/ # 98-layer real-time graphics & performance domain skill
├── hooks/                      # 3-harness lifecycle hooks (Antigravity, Copilot CLI, Claude Code)
├── library/                    # Zero-NPX clean-room skill catalog (14 skills + registry.yaml)
├── mcp/
│   ├── context-compressor/     # compress_context MCP server + Dual-Channel stdlib CLI
│   └── web-search/             # search_website MCP server + Dual-Channel stdlib CLI
├── scripts/
│   └── sync_library.py         # Library registry validator & pinned upstream sync
├── skills/
│   ├── docs-first-planner/     # Tiered planner skill-tree + docs_tool.py + security_gate.py
│   ├── first-principles-architect/
│   ├── forensic-audit/
│   ├── forensic-security-audit/
│   ├── forensic-site-audit/
│   ├── meta-skill-compiler/    # Standalone router -> skill:planner/skill-compiler
│   └── (core skills only; compiled domain skills live under domain-skills/)
├── tests/                      # Library & verification-gate test suites
├── CURSOR.md                   # Cursor usage notes
├── EXAMPLES.md                 # Before/after examples & project context templates
├── GEMINI.md                   # Gemini / Antigravity behavioral guidelines
├── SECURITY.md                 # Threat model, disclosure policy & mitigations
├── CHANGELOG.md                # Release history
├── gemini-extension.json       # Gemini CLI extension manifest
└── LICENSE                     # MIT
```

> Local working directories such as `./docs/` (plans, playbooks, `web_evidence/`, `archive/`) and `.harness/` (runtime verification ledgers) are created locally during use and stay gitignored.

---

## Verification

Run the included validation and test suites locally (after syncing the `uv` environments above):

```bash
python -B scripts/sync_library.py --check --json
uv run --directory mcp/context-compressor pytest tests/test_server.py ../../tests/test_sync_library.py ../../tests/test_verification_gate.py -q
uv run --directory mcp/web-search pytest -o pythonpath=. tests/test_server.py ../../skills/docs-first-planner/tests/ -q
```

---

## Security & Tradeoffs

- **Security:** See [`SECURITY.md`](SECURITY.md) for the threat model (`OWASP ASI06` memory-poisoning quarantine, SSRF protection, isolated PDF extraction, path-scoped guards, and vulnerability reporting).
- **Tradeoff:** These skills optimize for **rigor over speed**. A full audit researches primary sources, tests live state transitions, and requires independent verification. For a trivial one-line edit, a quick manual check is faster.

## License

[MIT](LICENSE)
