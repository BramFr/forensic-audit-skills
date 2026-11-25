---
summary: Dual-Channel (MCP + stdlib CLI) web-search met subprocess PDF-isolatie, fail-closed 403 & 404-herstel.
keywords: [mcp, cli, web-search, outline, pdf-isolation, rfc9111, 404-recovery]
depends_on: []
status: done
---
# mcp/web-search

## Purpose
Levert één Dual-Channel tool (`search_website` via FastMCP én stdlib CLI `python server.py <query_or_url> [-q ...] [-s ...] [-o N] [--no-outline] [--code]`) voor zero-trust primaire bronverificatie (`🔎 SOURCED` / `🔍 SNIPPET`). Warme SQLite-cachehits draaien volledig op Python stdlib + `sqlite3` zonder `fastmcp`/`pydantic`/scraper-imports; PDF-verwerking draait in een geïsoleerd kortlevend kindproces (`pymupdf` wordt nooit in het hoofdproces geladen); HTTP `403`/CAPTCHA faalt direct gesloten (geen browser-bypass) en HTTP `404`/`410` doet max 1 snelle HTTP-poging gevolgd door 1-staps DuckDuckGo-herstel (`site:<host>` -> relaxed).

## Boundaries
- **Does**: Biedt FastMCP `search_website` (`<= 3.100 B` schema, `output_schema=None`, exact 7 MCP-parameters) én directe stdlib CLI (met automatische `.venv` re-exec alleen bij cold-cache miss onder kale Python); bewaart pagina- en zoekresultaten in lokale SQLite WAL (`http_cache`, `search_cache`) met RFC 3986-normalisatie en RFC 9111 `ETag`/`If-None-Match` revalidatie; levert outline-first (`u1#k`, `<= 1.200 B` outline, `<= 3.000 B` secties), keyword-filtering, `<= 9.500 B` batch-budget en Pipe-DSV (`#schema:`); isoleert `pymupdf`/`pymupdf4llm` volledig in een kortlevend kindproces; gebruikt headless Chrome (`Tier 3`) uitsluitend voor lege `HTTP 200` JS-SPA's; failt gesloten op `403`/CAPTCHA/anti-bot en herstelt `404`/`410` in max 1 stap zonder dode URL's te cachen.
- **Does NOT do**: Omzeilt nooit CAPTCHA's, Turnstile, paywalls of `>= 400` anti-bot blokkades (geen browser-fallback op `>= 400`); leest geen lokale projectbestanden buiten expliciete `evidence_cache` wortels; importeert nooit `pymupdf` in het hoofdproces en laadt zware scrapers/MCP-modules niet op warme CLI-cachehits.
- **May depend on**: Python stdlib (`sqlite3`, `argparse`, `subprocess`, `urllib.parse`), `fastmcp`, `pydantic`, `curl_cffi`, `ddgs`, `primp`, `trafilatura`, `lxml`, `pymupdf` (alleen subprocess), `pymupdf4llm` (alleen subprocess), `playwright` (alleen lege `HTTP 200` SPA). **Must not depend on**: `mcp/context-compressor`.

## Interfaces
```python
@mcp.tool(output_schema=None)
def search_website(
    query_or_url: str = "",
    filter_query: str | None = None,
    include_code: bool = False,
    queries_or_urls: list[str] | None = None,
    auto_open_top: int = 0,
    section: str | None = None,
    outline: bool = True,
    ctx: Context | None = None,
) -> str: ...
```

## Checks
- `Check: .\mcp\web-search\.venv\Scripts\python.exe -m pytest mcp/web-search/tests -q --tb=short`
