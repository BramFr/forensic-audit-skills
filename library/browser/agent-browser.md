# Agent-Browser CLI Contract

Clean-room operational guide for headless browser navigation, accessibility-ref snapshots, and state verification using `agent-browser`.

## LBYL Preconditions & Fallback
- **Binary Check:** Run `shutil.which("agent-browser")` and `agent-browser --version` first. Do NOT run `npx agent-browser` if uncached/uninstalled.
- **Fallback:** If missing, check for `playwright-cli` / Python `playwright`, or use `mcp/web-search` (`search_website`) for static HTML retrieval and report DOM interactivity as unverified.

## Core Command Lifecycle
#schema:step|command_pattern|purpose|guard
1. Open|`agent-browser open <url>`|Navigate to validated `http(s)` target|Confirm exit 0 and target URL
2. Snapshot|`agent-browser snapshot -i`|List interactive elements with compact `@eN` refs|Avoid dumping full raw HTML to stdout
3. Interact|`agent-browser click @e1` / `fill @e2 "val"`|Drive deterministic form/button interactions|Re-snapshot after navigation or DOM mutation
4. Assert|`agent-browser get text @e3` / `screenshot out.png`|Verify DOM text, console errors, and visual state|Confirm file non-empty and state changed
5. Close|`agent-browser close`|Terminate browser daemon cleanly|Run in `finally`/cleanup path
