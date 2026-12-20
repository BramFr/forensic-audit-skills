# DO NOT REPEAT

Mistakes found by the `blind-mcp-judge` question "What went wrong here?" (`LESSONS:` block). Read before similar work; append new, non-duplicate rows after each judged edit. The judge is read-only, so the caller appends.

#schema:date|mistake|root_cause|guard

2026-12-13|Merged `git stash pop` conflicts by taking one side wholesale (`--ours` on `mcp/web-search/`), dropping local work|Local and remote implemented the same feature differently; no semantic merge was attempted|Before choosing a side, diff both versions, tell the user what is dropped, keep the stash until confirmed
2026-12-13|Edited `docs_tool.py` and tried to finish without a judge verdict; Stop hook blocked|Non-trivial edit was not routed to `blind-mcp-judge` (INV-08..10)|After any logic/config edit, invoke `blind-mcp-judge` before the final reply
2026-12-13|Verification was syntax-only (`py_compile`) after bare `python` lacked `pytest`|Did not use the repo runner (`uv run --directory mcp/web-search pytest ...` / `mcp/*/.venv`)|Check project `.venv`/`uv` runners before claiming tests cannot run; never report syntax-only as tested
2026-12-13|Resolved a merge by downgrading a blocking security check (POISON_RE) to a [WARN] in a warnings-only function|Did not trace which caller decides the exit code; contradicted an existing test|When moving checks across functions, trace the exit-code path and run the related test (test_security_gate.py)
2026-12-20|Gate accepted weak kill rate (1/N -> HOLDS), untrusted ERROR:/banner prefixes, and overwrote controls|Status thresholds and prefix checks trusted minimal or untrusted input without adversarial edge tests|Assert weak suites return PARTIAL (not HOLDS), use explicit is_error flags, AND-combine controls, and reject duplicate/missing controls
2026-12-20|Added unused helper constants and doc/CLI drift (STALE unwired in verify_ledger.py)|Implemented primitives without end-to-end CLI/caller verification against docs|Check caller count and verify CLI flags/output match docs for every documented status
2026-12-20|Used str.splitlines(), copytree default dereference, basename-only covers_hash, and non-atomic seal writes|Skipped CRLF, symlink, same-basename, and binary-corrupt sidecar edge tests|Test CRLF round-trip, escaping symlinks, same-basename hashes, pair swaps, and corrupt keys/seals
2026-12-20|Prefix/suffix overlap allowed single-newline empty payload in hash-fence check|Checked startswith and endswith without minimum combined length guard|Guard len(s) >= len(begin) + len(end) and test empty payload missing one newline
2026-12-20|Rewriting adversarial test dropped prior verdict assertions (BEHIND/NOT_SHOWN/VOID_LEAK/always-A)|Replaced test body instead of appending new cases|Keep all prior verdict assertions when expanding test functions
