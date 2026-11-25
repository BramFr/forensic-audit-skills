# `web-search` MCP Server (`search_website`)

> Single-tool MCP server for zero-trust primary-source verification (`🔎 SOURCED` and `🔍 SNIPPET`). No Google API key required.

## Why It Exists

`forensic-audit` requires two things on every audit point (Principle 4):

1. Search for primary sources (`🔍 SNIPPET`).
2. Open and read the actual standard, specification, datasheet or regulation (`🔎 SOURCED`) rather than relying on a search snippet.

Built-in agent web tools often truncate pages, fail on PDFs, or require paid search API keys. This MCP server exposes **one tool** (`search_website`) that handles both steps deterministically:

| Input (`query_or_url`) | Action | Output |
|---|---|---|
| Search query (anything not starting with `http://` or `https://`) | **2-tier search cascade**: (1) Direct DuckDuckGo HTML (`https://html.duckduckgo.com/html/`), checking strictly for `HTTP 200` without `anomaly-modal` / `cc=botnet` challenges; (2) automatic metasearch fallback via `ddgs` (`backend="auto"`, routed through a `curl_cffi` `primp.Client` shim for native OS DNS resolution), stripping ad redirects (`bing.com/aclick`, `duckduckgo.com/y.js`) and tracking parameters (`utm_*`, `fbclid`, `gclid`, `msockid`) | Top 10 organic results in lossless Positional Pipe-DSV (`#schema:idx\|title\|url\|snippet`, **-24.2% tokens**) |
| Web URL (`http://...` or `https://...`) | **Fail-closed 3-tier fetch**: (1) `curl_cffi` (`impersonate="chrome"`) for BoringSSL JA3/JA4 TLS + HTTP/2 fingerprints, (2) CMP/cookie-gate redirect unwrapping (`myprivacy.dpgmedia.nl`, JS `callbackUrl`, meta-refresh), (3) headless Chrome fallback via Playwright **solely on `HTTP 200` empty-static JS SPAs** (never on `>= 400`, `403`, CAPTCHA, Turnstile, or anti-bot gates); **`404`/`410` fail-fast + 1-step recovery** (returns after `1` HTTP attempt, searches `site:<host>` -> relaxed, opens top live replacement without caching the dead URL); extracts structured catalog items (JSON-LD, `__NEXT_DATA__`, DOM cards) in Pipe-DSV and clean readable text/tables | Full page content or outline-first (`u1#k`) in compact plain text + Pipe-DSV (**-22.4% to -79.3% tokens**, 0% information loss) |
| PDF URL (`Content-Type: application/pdf`, `.pdf`, or `%PDF-` header) | **Isolated child-subprocess parsing**: converts the PDF byte stream via `pymupdf` + `pymupdf4llm` inside a short-lived child Python process so `0 MB` of MuPDF RAM is retained in the parent server (`"pymupdf" not in sys.modules`), then caches the Markdown in SQLite WAL | Full document in clean plain text + tables (untruncated) |

If a page returns `HTTP 403`, CAPTCHA, Turnstile, login/paywall stub, or anti-bot gate, `search_website` **fails closed immediately** with an explicit `ERROR:` (no browser-bypass attempts) so the agent never mistakes a blocked page for `🔎 SOURCED`.

## Dual-Channel CLI & Lazy Imports

Every invocation with CLI arguments runs without importing `fastmcp`, `pydantic`, `pymupdf`, or scraper wheels on warm SQLite cache hits (`28.75 MB` WorkingSet / `18.44 MB` private bytes, `159 ms` vs. `182.20 MB` / `2,015 ms` baseline; cold cache misses on bare system Python automatically re-exec via `.venv` when present):

```bash
# Search and auto-open top primary source in 1 call
py -3.13 mcp/web-search/server.py "IETF RFC 9110 caching" -o 1

# Keyword-filtered page read (full filtered view, no outline)
py -3.13 mcp/web-search/server.py "https://www.rfc-editor.org/rfc/rfc9110.html" --no-outline -q "error condition"

# Outline-first -> fetch section u1#2 (or include ``` fenced code blocks via --code)
py -3.13 mcp/web-search/server.py "https://docs.python.org/3/library/argparse.html"
py -3.13 mcp/web-search/server.py "https://docs.python.org/3/library/argparse.html" -s "u1#2" --code
```

## Built-in Lossless Token Optimizations (`feature/07`–`feature/20` & `bugs/04`)

1. **1-Turn `auto_open_top` / `open:` Primary-Source Opening (`feature/19`)**: Ranks search results by primary-authority tier (`rfc-editor.org`, `ietf.org`, `iso.org`, `nist.gov`, `w3.org`, `owasp.org`, `.gov`, `.edu`, official docs) and opens the top $N$ primary sources inside the same tool call (`🔎 SOURCED` in 1 turn instead of 2).
2. **`<= 9,500 B` Batch Slack-Redistributed Budget (`feature/19`)**: Supports up to 10 queries/URLs per batch (`queries_or_urls=[...]`), redistributing unused byte slack from smaller items to larger primary sources and truncating only on clean paragraph boundaries (`\n\n`) (`46,695 B -> 9,275 B <= 9,500 B`, **-80.1% bytes**, `0` `>10,240 B` temp-file offloads).
3. **Persistent SQLite WAL + RFC 3986 + RFC 9111 `ETag` Cache (`feature/19`)**: Stores parsed pages in SQLite (`PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;`) keyed by RFC 3986 §6 normalized URIs and revalidates expired entries via `If-None-Match` / `If-Modified-Since` (`HTTP 304 Not Modified`, **100% network elimination on warm hits**).
4. **Session-Delta Block Re-Slicing (`feature/19`)**: Tracks SHA-256 block hashes per normalized URL within a session so a 2nd visit with a new `filter_query` omits the already-shown `## Page Headings Index` and previously returned blocks (**-11.4% bytes** on 2nd view).
5. **Compact Tool Schema `<= 3.1 KB` & `output_schema=None` (`feature/18`, `feature/20`)**: Registers `@mcp.tool(output_schema=None)` and keeps `search_website.json` at `3,051 B <= 3,100 B` (**-26.0%** vs. `4,124 B`) while preserving all `AliasChoices` and mandatory `./docs/index.md` `## Search keywords` rules.
6. **Filtered Page Scoping (`filter_query`)**: When `filter_query` matches blocks on a page, returns only `## Page Headings Index` + `## Filtered Matches` without re-appending the full unfiltered page underneath (**-72.5% tokens**).
7. **Positional Pipe-DSV (`#schema:`)**: Formats DuckDuckGo results (`#schema:idx|title|url|snippet`, **-24.2% tokens**) and extracted catalog/listing items (`#schema:title|price|url|details`).
8. **Pure Readable Text with Visible `<pre>` Code Preserved**: Strips `<script>`, `<style>`, `<svg>`, `<noscript>`, inline `[text](https://...)` URL targets, Sphinx `[#]`/`[¶]` permalinks, and Markdown formatting wrappers (`**`, ```` ``` ````) while preserving 100% of prose, tables, inline `<code>` values, and visible `<pre>` code blocks as plain text (**-22.4% to -64.7% tokens**; pass `include_code=True` if fenced ```` ``` ```` wrappers are desired).
9. **URL Tracking Parameter Stripping & Catalog Deduplication**: Strips `utm_*`, `fbclid`, `gclid`, `_trk*`, `hash`, `itmmeta`, `itmprp`, and `amdata` from extracted URLs and omits duplicate `trafilatura` footer text when `>= 5` structured catalog items are extracted (**-79.3% tokens** on catalog pages).

## Install & Register

### 1. Create the virtual environment (once)

```bash
uv sync --directory mcp/web-search
```

### 2. Add to your MCP config

Add `web-search` to `~/.gemini/config/mcp_config.json` (Antigravity / Gemini CLI), `.cursor/mcp.json` (Cursor), or `~/.claude.json` (Claude Code):

```json
{
  "mcpServers": {
    "web-search": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "/absolute/path/to/forensic-audit-skills/mcp/web-search",
        "python",
        "server.py"
      ]
    }
  }
}
```

*(On Windows, you can also point `command` directly to `mcp/web-search/.venv/Scripts/python.exe` with `args: [".../mcp/web-search/server.py"]` for zero-overhead startup.)*

## Verify

```bash
uv run --directory mcp/web-search flake8 server.py tests/test_server.py --max-line-length=100
uv run --directory mcp/web-search pytest -o pythonpath=. -v
```
