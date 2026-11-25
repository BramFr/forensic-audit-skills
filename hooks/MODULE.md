---
summary: 3-harness lifecycle hooks (SessionStart, Pre/PostToolUse, PostInvocation, SubagentStop, Stop gate).
keywords: [hooks, verification-gate, pretooluse, stop-hook, tdd-guard]
depends_on: []
status: done
---
# hooks

## Purpose
Levert snelle lifecycle hooks voor Antigravity (`--antigravity` / `toolCall`), Copilot (`--copilot` / `toolArgs`) en Claude (`--claude`), geregistreerd in `hooks/hooks.json` en gesynchroniseerd naar `~/.copilot/hooks/` en `~/.gemini/config/`:
- `_hook_shared.py`: gedeelde payload-, harness-, shell-unwrapping- en project-scoped `.harness/state/`-ledgerhelpers (zorgt automatisch voor `.harness/.gitignore = "*\n"` en depth-6 submap-detectie; `14400s` TTL).
- `playbook_brief_hook.py` (`SessionStart`/`sessionStart`, `PreInvocation`): injecteert per-sessie een gededupliceerde `PLAYBOOK_BRIEF_PTR` / brief via `docs_tool.py brief --hook` (`injectSteps` of Copilot `additionalContext`).
- `archive_block_hook.py` (`PreToolUse`/`preToolUse`): hergebruikt `_hook_shared.py` en blokkeert toegang tot verouderde `docs/archive/`-paden uitsluitend via expliciete padvelden (`extract_path_strings`) en shell-commando's (`extract_shell_commands`), nooit via prose/prompt/content-velden (`query`, `prompt`, `Content`, `Replacement`).
- `pre_tool_guard_hook.py` (`PreToolUse`/`preToolUse`, `<10 ms`): hergebruikt `_hook_shared.py` en blokkeert destructieve shell-commando's, pad-toegang tot geheime bestanden (`.env`, `.ssh/id_*`, `.aws/credentials`, `*.pem`, `*.key`; behalve `.env.example/.template/.sample`) en opt-in testmutaties (`FORENSIC_TDD_GUARD=1` / `.tdd-guard`).
- `verification_gate_hook.py` (`PreToolUse`, `PostToolUse`, `PostInvocation`, `SubagentStop`): blokkeert ingebouwde `WebSearch` bij actieve `web-search` MCP; slaat first-seen `State 0` + `corrupt_files`/`unjudged_edits` op in `<project_root>/.harness/state/` (`14400s` TTL; slaat `.harness/`-paden over); valideert `.py` (`ast`), `.json`, `.toml` (`tomllib`), `.xml` (`ElementTree`), `.yaml`/`.yml` (`PyYAML` `_NoDupSafeLoader` + `_diff_yaml_nodes` tree-diff voor parent-key/sibling-reparenting met graceful fallback) en `.md` frontmatter, plus optionele PATH-linters (`ruff`, `yamllint`); meldt fouten via Copilot `additionalContext`, Claude `block` of Antigravity `PostInvocation` `injectSteps`; blokkeert `git commit`/`push` en `gh pr create/merge/ready` totdat `blind-mcp-judge` `PASS` (`SubagentStop`/`--mark-judged`) de ledger wist.
- `stop_quality_hook.py` (`Stop`/`agentStop`): hergebruikt `_hook_shared.py`, draait `docs_tool check` (indien `docs/index.md` aanwezig is) en optioneel `sync_harness_rules --check` (indien aanwezig), `ast.parse` + gerichte `pytest` op gewijzigde `.py`, en controleert `.harness/state/` verificatie-ledgers (ook in non-git mappen); laat `fullyIdle: False` en `stop_hook_active` door (`allow`/`{}`), en cap-beperkt retries in `.harness/state/stop_retry_<hash>.json` (`1800s` TTL; zelf-cap 1 blok/digest).

## Boundaries
- **Does**: Faalt veilig open (`{}` of `{"decision": "allow"}` + exit `0`) bij lege/ongeldige `stdin`; bewaart verificatie-ledgers, State-0 snapshots en stop-retry caches project-scoped in `<project_root>/.harness/state/` met `.harness/.gitignore` = `"*\n"`; `archive_block_hook.py`, `pre_tool_guard_hook.py` en `verification_gate_hook.py` scannen bij tool-payloads uitsluitend expliciete pad- en shell-velden en nooit `Content`/`Replacement`/`query`-tekst.
- **Does NOT do**: Voert geen netwerkcalls uit, wijzigt nooit `docs/` of projectbestanden buiten `.harness/` zelfstandig, en vervangt geen OS-container/VM-sandbox.
- **May depend on**: Python stdlib (`ast`, `hashlib`, `json`, `os`, `pathlib`, `posixpath`, `re`, `shlex`, `shutil`, `subprocess`, `sys`, `time`, `tomllib`, `xml.etree.ElementTree`), `skills/docs-first-planner/scripts/docs_tool.py`, optioneel lokaal `scripts/sync_harness_rules.py` (wanneer aanwezig), plus `PyYAML` (`yaml.SafeLoader`, met `.venv`-detectie en stdlib YAML-terugval) en optioneel `ruff` / `yamllint` op `PATH`. **Must not depend on**: `fastmcp`, `pydantic`, `curl_cffi`, `playwright`.

## Interfaces
```text
stdin JSON -> hooks/{playbook_brief_hook,archive_block_hook,pre_tool_guard_hook,verification_gate_hook,stop_quality_hook}.py [--antigravity|--copilot|--claude]
Antigravity: {"decision":"allow"|"deny"|"continue"} | PostInvocation {"injectSteps":[...],"terminationBehavior":"force_continue"} (rc 0)
Copilot:     {} | {"permissionDecision":"deny",...} | PostToolUse {"additionalContext":...} | agentStop {"decision":"block",...} | subagentStop (rc 0)
Claude:      {} + rc 0 on allow | PostToolUse {"decision":"block",...} (rc 0) | stderr + rc 2 on PreToolUse/Stop block
```

## Checks
- `Check: uv run --directory mcp/web-search pytest -o pythonpath=. ../../skills/docs-first-planner/tests/test_docs_tool.py -q --tb=short`
- `Check: uv run --directory mcp/context-compressor pytest ../../tests/test_verification_gate.py -q --tb=short`
