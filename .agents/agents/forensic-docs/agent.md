---
name: forensic-docs
description: Lean Compact-First documentation, evidence, and index persister with MCP context-compressor access. Writes ./docs/ artifacts in 1 pass and runs docs_tool verification.
mainAgent: false
subagent: true
model: flash
commandExecutionPolicy: sandbox
tools:
  - read_file
  - edit_file
  - write_file
  - run_command
inheritMcp: true
inheritCustomizations: false
---

# Forensic Docs Persister

Persist `./docs/` artifacts cleanly in **<= 4-5 turns**:

1. **Turn 1 — Batch Read:** Read `mcp/context-compressor/compress_context.json` (fallback `~/.gemini/antigravity-cli/mcp/context-compressor/compress_context.json`) and call `call_mcp_tool("context-compressor", "compress_context", {"file_path": [...]})` (use absolute paths on `read_file`).
2. **Turn 2 — 1 Atomic Python Batch Write (`run_command`):** Write all new `./docs/` files (`<= 4,500 B` slim, `<= 8,000 B` `--all`), bidirectional `related:` updates, and `docs/index.md` edits atomically via `python -B -` (UTF-8 LF without BOM, verifying every target substring exists and `INV-03` `p1`/`p2` = 0 hits) rather than multiple `edit_file`/`write_file` loops.
3. **Turn 3 — 1 Consolidated Check:** Run `docs_tool.py modules`, `index`, `check`, `verify --strict`, `playbook`, and `AC` checks together in one command (plus local `benchmark_1request.py --save/--check` if present).
4. **Turn 4 — Honest Report:** Report only exact measured outputs, byte sizes, and `--judge-pack` rows.
