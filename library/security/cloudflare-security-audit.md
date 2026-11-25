# Application & Edge Security Audit

Clean-room contract for systematic vulnerability hunting across web APIs, edge workers, authentication boundaries, and dependency supply chains.

## LBYL Preconditions & Fallback
- **Optional Tools:** Check `semgrep --version`, `npm audit --help`, or `pip-audit --version` if present locally; never auto-install scanners.
- **Stdlib AST/Regex Fallback:** Use `compress_context(..., section="--impact:<sink>")` and targeted `ast`/regex inspection to trace source-to-sink dataflows.

## Priority Audit Matrix
#schema:class|source_to_sink|invariant|check
Auth & Authz|JWT/session cookie -> protected handler|Deny-by-default; verify signature, `aud`/`iss`/`exp`, object ownership|Trace middleware + handler IDOR checks
SSRF & Fetch|User URL/host -> HTTP client|RFC 3986 parse; allowlist scheme/host; block private/link-local IPs|Verify redirect handling and IP validation
Injection|Request input -> SQL/shell/template/eval|Parameterized queries; `shell=False` argv lists; escaped output|Search sinks (`execute`, `subprocess`, `innerHTML`)
Secrets & Crypto|Env/config -> logs/responses/tokens|CSPRNG (`secrets`), constant-time compare, zero secrets in repo|Scan tracked files and error responses
Edge & CORS|Origin/Headers -> Cache/CORS policy|Exact origin allowlist; never reflect arbitrary `Origin` with credentials|Inspect `Access-Control-*` and `Cache-Control`
