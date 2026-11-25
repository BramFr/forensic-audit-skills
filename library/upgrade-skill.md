# Upgrade-Skill Operational Workflow

Safe Zero-NPX workflow for refreshing any pinned entry in `library/registry.yaml` and its clean-room leaf without exposing the agent context to raw unscreened upstream payloads.

## Preconditions (LBYL)
- Confirm `git --version` and `python -B scripts/sync_library.py --check --json` exit `0` before starting.
- Never copy copyleft (`CC-BY-SA-4.0`) or `UNKNOWN-MIXED` prose verbatim; distill factual workflows and CLI signatures in clean-room form (`<= 2,650 B`).

## Step-by-Step Procedure
1. **Check upstream drift:**
   `python -B scripts/sync_library.py --check-upstream --all --json` (or `--id <id>`). Uses `git ls-remote` (fallback GitHub REST API) and compares against `pinned_sha`.
2. **Fetch & screen into quarantine cache:**
   `python -B scripts/sync_library.py --fetch --id <id> --ref <40hex> --json` (using `<40hex>` from Step 1 `upstream_sha`).
   - Enforces RFC 3986 HTTPS host allowlist (`github.com` / `codeload.github.com`).
   - Rejects path traversal (`..`), absolute paths, and symlinks during tar extraction into `.library_cache/<id>/`.
   - Scans all extracted text for `POISON_RE` (fail-closed exit `1` on hit) and checks root license files against `spdx`.
3. **Review diff & author clean-room leaf update:**
   Inspect `.library_cache/<id>/status.json` and relevant extracted files against the current `library/<cat>/<id>.md`. Update only verified facts, `#schema:` tables, and LBYL CLI flags (`<tool> --version` preconditions). Keep leaf `<= 2,650 B`, `_policy.md <= 800 B`, `<cat>/index.md <= 2,500 B`, `library/index.md <= 1,200 B`.
4. **Wave-2 Blind Judge Gate (mandatory pre-`--pin`):**
   Run read-only `blind-mcp-judge` (`pro`) inspecting `.library_cache/<id>/status.json` + `.library_cache/<id>/files/` against `library/<cat>/<id>.md`. Verify `0` verbatim `CC-BY-SA-4.0`/`UNKNOWN-MIXED` prose, `POISON_RE == 0`, leaf `<= 2,650 B`, and LBYL `--version` checks before pinning (`--pin` fails closed without matching `status.json`).
5. **Pin new SHA & validate invariants:**
   - `python -B scripts/sync_library.py --pin --id <id> --sha <40hex>`
   - `python -B scripts/sync_library.py --check --json`
   - Run `pytest mcp/context-compressor/tests tests/test_sync_library.py` and confirm `0` failures and `0` truncation.
6. **Clean temporary cache (optional):** Remove `.library_cache/` once pinned and verified (already gitignored).

## Verification Gate
- `Check: python -B scripts/sync_library.py --check --json -> exit 0`
- `Check: compress_context("library:<cat>/<id>") -> <= 10,240 B, 0 truncation`
