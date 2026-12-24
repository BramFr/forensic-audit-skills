---
summary: 3-harness lifecycle hooks (SessionStart, Pre/PostToolUse, PostInvocation, Stop, SubagentStop).
keywords: [hooks, verification-gate, pretooluse, stop-hook, tdd-guard]
depends_on: []
status: done
---
# hooks

## Purpose
Provides fast lifecycle hooks for Antigravity (`--antigravity`, manifest in `hooks/antigravity-hooks.json`), GitHub Copilot CLI (`--copilot`), and Claude Code (`--claude`):
- `_hook_shared.py`: shared payload normalization, harness detection, shell-unwrapping, and project-scoped `.harness/state/` ledger helpers (automatically maintains `.harness/.gitignore = "*\n"` and depth-6 directory walk; `14400s` TTL).
- `playbook_brief_hook.py` (`SessionStart`/`sessionStart`, `PreInvocation`): injects a deduplicated per-session brief via `docs_tool.py brief --hook` (`injectSteps` for Antigravity, `additionalContext` for Copilot, `hookSpecificOutput` for Claude Code), and on Antigravity `SessionStart` idempotently syncs the baseline `GEMINI.md` into detected project folders (never modifying `~/.gemini/GEMINI.md` or non-project directories).
- `archive_block_hook.py` (`PreToolUse`/`preToolUse`): reuses `_hook_shared.py` to block access to stale `docs/archive/` paths via explicit path fields (`extract_path_strings`) and shell commands (`extract_shell_commands`), never prose/prompt/content fields (`query`, `prompt`, `Content`, `Replacement`).
- `pre_tool_dispatch.py` (`PreToolUse`, Antigravity single dispatcher in `hooks/antigravity-hooks.json`): parses stdin once and executes `archive_block_hook`, `pre_tool_guard_hook`, and `verification_gate_hook.check_pre_tool_use` in order (fail-closed on gate exceptions, fail-open on malformed/empty stdin), while recording lazy one-time advisory hints (`hints_<hash>.json`, popped in `PostInvocation` without `force_continue`).
- `pre_tool_guard_hook.py` (`PreToolUse`/`preToolUse`, `<10 ms`): reuses `_hook_shared.py` to block destructive shell commands, secret path reads/writes (`.env`, `.ssh/id_*`, `.aws/credentials`, `*.pem`, `*.key`; allowing `.env.example/.template/.sample`), unfiltered `>50 KB` reads on text/Godot files (`.gd`, `.gdshader`, `.tscn`, `.tres`), and opt-in TDD test mutations (`FORENSIC_TDD_GUARD=1` / `.tdd-guard`).
- `verification_gate_hook.py` (`PreToolUse`, `PostToolUse`, `PostInvocation`, `SubagentStop`): blocks built-in `WebSearch` when `web-search` MCP is configured; captures first-seen `State 0` + `corrupt_files`/`unjudged_edits` in `<project_root>/.harness/state/` (`14400s` TTL; skips `.harness/` paths); validates `.py` (`ast`), `.json`, `.toml` (`tomllib`), `.xml` (`ElementTree`), `.yaml`/`.yml` (`PyYAML` `_NoDupSafeLoader` + `_diff_yaml_nodes` tree diff with graceful stdlib fallback), and `.md` frontmatter, plus optional `PATH` linters (`ruff`, `yamllint`); reports errors via Copilot `additionalContext`, Claude `block`, or Antigravity `PostInvocation` `injectSteps`; and blocks `git commit`/`push` and `gh pr create/merge/ready` until `blind-mcp-judge` `PASS` (`SubagentStop`/`--mark-judged`) clears the ledger.
- `stop_quality_hook.py` (`Stop`/`agentStop`): reuses `_hook_shared.py`, runs `docs_tool check` (when `docs/index.md` exists), optional rule-sync check (when present locally), `ast.parse` + targeted `pytest` on changed `.py` files, and checks `.harness/state/` verification ledgers (even in non-git directories); skips when `fullyIdle: False` or `stop_hook_active`, and caps retries in `.harness/state/stop_retry_<hash>.json` (`1800s` TTL; 1 block per failure digest).

## Boundaries
- **Does**: Fails safe/open (`{}` or `{"decision": "allow"}` + exit `0`) on empty/invalid `stdin`; stores verification ledgers, `State 0` snapshots, and stop-retry caches project-scoped in `<project_root>/.harness/state/` with `.harness/.gitignore = "*\n"`; `archive_block_hook.py`, `pre_tool_guard_hook.py`, and `verification_gate_hook.py` inspect only explicit path and shell fields and never `Content`/`Replacement`/`query` prose.
- **Does NOT do**: Performs no network calls, never edits `docs/` or global `~/.gemini/GEMINI.md`, only writes project-local `GEMINI.md` (on Antigravity `SessionStart` in detected project folders) and `.harness/state/` ledgers, and does not replace OS-container/VM sandboxing.
- **May depend on**: Python stdlib (`ast`, `hashlib`, `json`, `os`, `pathlib`, `posixpath`, `re`, `shlex`, `shutil`, `subprocess`, `sys`, `tempfile`, `time`, `tomllib`, `xml.etree.ElementTree`), `skills/docs-first-planner/scripts/docs_tool.py`, optional local `scripts/sync_harness_rules.py`, plus `PyYAML` (`yaml.SafeLoader`, with `.venv` probing and stdlib YAML fallback) and optional `ruff` / `yamllint` on `PATH`. **Must not depend on**: `fastmcp`, `pydantic`, `curl_cffi`, `playwright`.

## Interfaces
```text
stdin JSON -> hooks/{playbook_brief_hook,pre_tool_dispatch,archive_block_hook,pre_tool_guard_hook,verification_gate_hook,stop_quality_hook}.py [--antigravity|--copilot|--claude]
Antigravity: {"decision":"allow"|"deny"|"continue"} | PostInvocation {"injectSteps":[...],"terminationBehavior":"force_continue"} (rc 0)
Copilot:     {} | {"permissionDecision":"deny",...} | PostToolUse {"additionalContext":...} | agentStop {"decision":"block",...} | subagentStop (rc 0)
Claude:      {} + rc 0 on allow | SessionStart {"hookSpecificOutput":...} | PostToolUse {"decision":"block",...} (rc 0) | stderr + rc 2 on PreToolUse/Stop block
```

## Checks
- `Check: uv run --directory mcp/web-search pytest -o pythonpath=. ../../skills/docs-first-planner/tests/test_docs_tool.py -q --tb=short`
- `Check: uv run --directory mcp/context-compressor pytest ../../tests/test_verification_gate.py -q --tb=short`
