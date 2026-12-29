import contextlib
import gzip
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import parse_qs, parse_qsl, unquote, urlencode, urljoin, urlparse, urlsplit, urlunsplit

_SELF_DIR = str(Path(__file__).resolve().parent)
if _SELF_DIR not in sys.path:
    sys.path.insert(0, _SELF_DIR)
import evidence_cache  # noqa: E402

if not (__name__ == "__main__" and len(sys.argv) > 1):
    with contextlib.redirect_stdout(sys.stderr):
        from fastmcp import Context, FastMCP
        from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator
else:
    FastMCP, Context, BaseModel, AliasChoices, ConfigDict, Field, model_validator = (
        evidence_cache.cli_mcp_stubs()
    )

mcp = FastMCP("web-search")

_MAX_CACHE_ENTRIES = 128
_SESSION_SENT_BLOCKS: dict[str, set[str]] = {}
_SKIP_MEM_CACHE: set[tuple[str, int]] = set()
_SQLITE_CONNS: dict[str, sqlite3.Connection] = {}
_PRIMP_SWAP_LOCK = threading.Lock()
_ORIG_PRIMP_CLIENT: Any = None


def _get_sqlite_conn() -> sqlite3.Connection | None:
    db_path_str = os.environ.get(
        "WEB_SEARCH_CACHE_DB",
        str(Path(__file__).resolve().parent / ".cache" / "web_search_cache.sqlite3"),
    )
    with evidence_cache.DB_LOCK:
        conn = _SQLITE_CONNS.get(db_path_str)
        if conn is not None:
            return conn
        try:
            db_path = Path(db_path_str)
            db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(db_path), timeout=5.0, check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS http_cache ("
                "norm_url TEXT NOT NULL, include_code INTEGER NOT NULL, markdown_body TEXT, "
                "etag TEXT, last_modified TEXT, fetched_at REAL, expires_at REAL, "
                "PRIMARY KEY (norm_url, include_code))"
            )
            cols_info = conn.execute("PRAGMA table_info(http_cache)").fetchall()
            pk_cols = [row for row in cols_info if row[5] > 0]
            if len(pk_cols) == 1:
                conn.execute("ALTER TABLE http_cache RENAME TO http_cache_legacy")
                conn.execute(
                    "CREATE TABLE http_cache ("
                    "norm_url TEXT NOT NULL, include_code INTEGER NOT NULL, markdown_body TEXT, "
                    "etag TEXT, last_modified TEXT, fetched_at REAL, expires_at REAL, "
                    "PRIMARY KEY (norm_url, include_code))"
                )
                conn.execute(
                    "INSERT OR REPLACE INTO http_cache "
                    "(norm_url, include_code, markdown_body, etag, last_modified, fetched_at, expires_at) "
                    "SELECT norm_url, COALESCE(include_code, 0), markdown_body, etag, last_modified, fetched_at, expires_at "
                    "FROM http_cache_legacy"
                )
                conn.execute("DROP TABLE http_cache_legacy")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS search_cache ("
                "norm_query TEXT PRIMARY KEY, output TEXT, fetched_at REAL, expires_at REAL)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS html_cache ("
                "norm_url TEXT PRIMARY KEY, sanitized_html BLOB, fetched_at REAL, expires_at REAL)"
            )
            conn.commit()
            _SQLITE_CONNS[db_path_str] = conn
            return conn
        except Exception:
            return None


class _CacheDict(dict):
    def __init__(self, table: str) -> None:
        super().__init__()
        self._table = table

    def clear(self) -> None:
        with evidence_cache.CACHE_LOCK:
            super().clear()
            if self._table == "http_cache":
                _SESSION_SENT_BLOCKS.clear()
                _SKIP_MEM_CACHE.clear()
        conn = _get_sqlite_conn()
        if conn is not None:
            with evidence_cache.DB_LOCK, contextlib.suppress(Exception):
                conn.execute(f"DELETE FROM {self._table}")
                if self._table == "http_cache":
                    conn.execute("DELETE FROM html_cache")
                conn.commit()


_SEARCH_CACHE: dict[str, str] = _CacheDict("search_cache")
_URL_CACHE: dict[tuple[str, str, bool], str] = _CacheDict("http_cache")

DEFAULT_HEADERS = {
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "application/pdf,*/*;q=0.8"
    ),
    "Accept-Language": "nl-NL,nl;q=0.9,en-US;q=0.8,en;q=0.7",
}

DEFAULT_COOKIES = {
    "SOCS": "CAISHAgBEhJnd3NfMjAyMzA4MTUtMF9SQzIaAm5sIAEaBgiAo_CmBg",
}

IMPERSONATE_PROFILES: tuple[str, ...] = (
    "chrome",
    "safari260",
    "safari184",
    "firefox144",
    "safari184_ios",
)

_SESSIONS: dict[str, Any] = {}

# Phase-1 batch warm-up threads use evidence_cache.TLS.warm and evidence_cache.stdout_guard().
_PARALLEL_DEADLINE_S = 45.0


DDG_HTML_URL = "https://html.duckduckgo.com/html/"

_JS_CALLBACK_RE = re.compile(
    r"decodeURIComponent\(\s*['\"](https?%3A%2F%2F[^'\"]+)['\"]\s*\)"
)
_META_REFRESH_RE = re.compile(
    r'<meta[^>]+http-equiv=["\']?refresh["\']?[^>]+content=["\']?\d+\s*;\s*url=([^"\'>\s]+)',
    re.IGNORECASE,
)
_ANTIBOT_PATTERNS = re.compile(
    r"(something went wrong on our end|pardon our interruption|"
    r"error page\s*\|\s*ebay|sorry voor de onderbreking|"
    r"attention required!\s*\|\s*cloudflare|just a moment\.\.\.|"
    r"verify you are human|access denied|cc=botnet|anomaly-modal|"
    r"splashui/captcha|enable javascript and cookies to continue|"
    r"cookies must be enabled|enable cookies for|please enable cookies|"
    r"__identity_pow_cookie_check|/_pow/solve)",
    re.IGNORECASE,
)
_HARD_PAYWALL_STUB_RE = re.compile(
    r"(digital codes premium|utilize the section level printing controls|"
    r"premium toolbar|purchase this standard|buy this standard|"
    r"access through your institution|purchase pdf|institutional login|"
    r"get full access to this (?:article|standard)|full text is available to subscribers|"
    r"koop deze norm|bestel deze norm|koop het volledige artikel|"
    r"toegang via uw instelling|instellingslogin|koop pdf|alleen voor abonnees|"
    r"diese norm kaufen|norm bestellen|volltext kaufen|zugang über ihre institution|"
    r"institutioneller zugang|pdf kaufen|nur für abonnenten|"
    r"acheter cette norme|commander cette norme|acheter l['’]article|acheter le pdf|"
    r"accès via votre institution|connexion institutionnelle|réservé aux abonnés|"
    r"texte intégral disponible aux abonnés)",
    re.IGNORECASE,
)
_SOFT_PAYWALL_STUB_RE = re.compile(
    r"(subscribe to read the full|sign in to read full article|"
    r"access to full text requires|"
    r"abonneer om het volledige|log in om het volledige|"
    r"abonnieren sie.*vollständigen|anmelden um den vollständigen|"
    r"abonnez-vous pour lire l['’]intégralité|connectez-vous pour lire)",
    re.IGNORECASE,
)


def _is_paywall_or_stub_text(text: str, raw_len: int = 0) -> bool:
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    if len(cleaned) <= 2500 and _HARD_PAYWALL_STUB_RE.search(cleaned):
        return True
    if _SOFT_PAYWALL_STUB_RE.search(cleaned):
        kept: list[str] = []
        for ln in cleaned.splitlines():
            if not _SOFT_PAYWALL_STUB_RE.search(ln):
                kept.append(ln)
            else:
                non_cta = [s for s in re.split(r"(?<=[.!?])\s+", ln) if not _SOFT_PAYWALL_STUB_RE.search(s)]
                if non_cta:
                    kept.append(" ".join(non_cta))
        if len("\n".join(kept).strip()) <= 450:
            return True
    # Language-neutral structural guard: large HTML shell yielding tiny stub with zero sentence-like paragraphs
    if raw_len >= 5000 and len(cleaned) <= 280:
        has_sentence = any(
            not ln.strip().startswith(("#", "|", "-", "*", ">"))
            and ln.count("|") < 2
            and len(ln.split()) >= 8
            and re.search(r"[.!?。]$", ln.strip())
            for ln in cleaned.splitlines()
            if ln.strip()
        )
        if not has_sentence:
            return True
    return False
_UI_NOISE_RE = re.compile(
    r"(Nieuw venster of tabblad|Opent in nieuw venster of tabblad|"
    r"Bewaren in Mijn Favorieten|drosnopseG)",
    re.IGNORECASE,
)
_BOILERPLATE_LINE_RE = re.compile(
    r"^(?:Copy|Copied!|Ask AI|Report incorrect code|Edit this page|On this page|"
    r"Was this page helpful\?|Skip to main content)$",
    re.IGNORECASE,
)
_FINANCING_FOOTNOTE_RE = re.compile(
    r"^\s*(?:\*{1,4}|[⁰¹²³⁴⁵⁶⁷⁸⁹ᵂ]+)\s*.*"
    r"(?:Ratenfinanzierung|Sollzinssatz|Jahreszins|Finanzierungspartner|"
    r"Einkaufscoupon|Widerrufsrecht|Widerrufs-\s*bzw\.\s*Umtauschrecht|"
    r"Mindesteinkaufswert|vorbehaltlich Kreditwürdigkeitsprüfung|"
    r"Gesetzliche Rechte \(Widerrufsrecht|Apple Music)",
    re.IGNORECASE,
)
_DOM_PRICE_RE = re.compile(
    r"(?:(?:EUR|USD|GBP|€|\$)\s*\d[\d.,]*(?:\s*VB)?|\d[\d.,]*\s*(?:€|EUR\b)(?:\s*VB)?)",
    re.IGNORECASE,
)
_KLEINANZEIGEN_LD_NOISE_RE = re.compile(
    r'\{[^{}]*"creditText"\s*:\s*"Kleinanzeigen"[^{}]*\}'
)
_BOX_BORDER_CHARS = frozenset("┌┐└┘├┤┬┴┼─│═║╔╗╚╝╠╣╦╩╬ ")
_ASCII_BOX_LINE_RE = re.compile(r"^\+[-=+]{3,}\+$")
_TRACKING_PARAMS_EXACT = frozenset(
    {
        "fbclid",
        "gclid",
        "msockid",
        "amdata",
        "hash",
        "itmmeta",
        "itmprp",
        "epid",
        "mkcid",
        "mkrid",
        "campid",
        "toolid",
        "mkevt",
        "spm",
    }
)
_TRACKING_PARAM_PREFIXES = ("utm_", "_trk")
_STOPWORDS = frozenset(
    {
        "de",
        "het",
        "een",
        "en",
        "van",
        "in",
        "op",
        "voor",
        "met",
        "te",
        "om",
        "naar",
        "bij",
        "of",
        "the",
        "and",
        "for",
        "with",
        "in",
        "on",
        "to",
        "of",
    }
)
_TIER1_AUTHORITY_DOMAINS = (
    "ietf.org",
    "rfc-editor.org",
    "iso.org",
    "nen.nl",
    "iec.ch",
    "w3.org",
    "whatwg.org",
    "owasp.org",
    "nist.gov",
    "aclanthology.org",
    "doi.org",
    "docs.python.org",
    "sqlite.org",
    "modelcontextprotocol.io",
    "antigravity.google",
    "ncbi.nlm.nih.gov",
    "ema.europa.eu",
    "eur-lex.europa.eu",
    "wetten.overheid.nl",
    "who.int",
    "europa.eu",
    "cen.eu",
    "unece.org",
)
_TIER2_AUTHORITY_DOMAINS = (
    "arxiv.org",
    "readthedocs.io",
    "github.com",
    "gitlab.com",
    "microsoft.com",
    "google.com",
    "anthropic.com",
    "openai.com",
    "mozilla.org",
    "postgresql.org",
    "niso.org",
)
_IMMUTABLE_STD_DOMAINS = (
    "rfc-editor.org",
    "datatracker.ietf.org",
    "ietf.org",
    "arxiv.org",
    "doi.org",
    "w3.org",
    "iso.org",
    "niso.org",
)


_D_QUERY_OR_URL = (
    "Search query (4-6 core English terms; 1-step relax on 0 hits; exact RFC 3986 host), 'open: <query>', http(s) URL, 'https://... <keywords>', or ' || '-items. Check ./docs/web_evidence/ & ./docs/reference/ + '## Search keywords' in ./docs/index.md first."
)

_D_FILTER_QUERY = (
    "Keyword filter or 1+ regexes: re:/pat/ or re:/pat1/ | re:/pat2/ (<=10 KB; scans href/mailto/tel/JSON-LD/DOM; site: fallback on 0 hits)."
)

_D_INCLUDE_CODE = (
    'Keep multi-line code blocks (<pre>, ```) when fetching an http(s) URL (default False keeps inline <code> only).'
)

_D_QUERIES_OR_URLS = (
    'Batch list of up to 10 search queries or http(s) URLs executed in one call with shared SQLite WAL cache and URL deduplication.'
)

_D_AUTO_OPEN_TOP = (
    "Number of top authoritative primary URLs (0-3) to auto-open after a DuckDuckGo search (or prefix 'open: ')."
)

_D_SECTION = (
    "One section: 'u1#3' (outline id), 'r2#1' (result idx 2) or '#3' with url (<=3 KB). Fetch one more section= if a fact is missing."
)

_D_OUTLINE = (
    'False restores the legacy full fetch (no outline).'
)


class SearchWebsiteInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query_or_url: str = Field(
        default="",
        validation_alias=AliasChoices("query_or_url", "query", "url", "q"),
        description=_D_QUERY_OR_URL,
    )
    queries_or_urls: list[str] | None = Field(
        default=None,
        description=_D_QUERIES_OR_URLS,
    )
    filter_query: str | None = Field(
        default=None,
        validation_alias=AliasChoices("filter_query", "filter", "keywords"),
        description=_D_FILTER_QUERY,
    )
    include_code: bool = Field(
        default=False,
        description=_D_INCLUDE_CODE,
    )
    auto_open_top: int = Field(
        default=0,
        ge=0,
        le=3,
        validation_alias=AliasChoices("auto_open_top", "auto_open"),
        description=_D_AUTO_OPEN_TOP,
    )
    section: str | None = Field(
        default=None,
        description=_D_SECTION,
    )
    outline: bool = Field(
        default=True,
        description=_D_OUTLINE,
    )

    @model_validator(mode="after")
    def _must_not_be_empty(self) -> "SearchWebsiteInput":
        has_single = bool(self.query_or_url and self.query_or_url.strip())
        has_section = bool(self.section and self.section.strip())
        cleaned_batch = [
            item.strip()
            for item in (self.queries_or_urls or [])
            if isinstance(item, str) and item.strip()
        ]
        if not has_single and not cleaned_batch and not has_section:
            raise ValueError("query_or_url must not be empty")
        self.queries_or_urls = cleaned_batch if cleaned_batch else None
        return self


def _is_antibot_or_error_page(
    status_code: int, html_text: str, final_url: str = ""
) -> bool:
    """Detect HTTP error status codes and HTTP 200 WAF/anti-bot interstitials."""
    if status_code >= 400:
        return True
    if not html_text or not html_text.strip():
        return True
    lowered_url = final_url.lower()
    if "splashui/challenge" in lowered_url or "splashui/captcha" in lowered_url:
        return True
    if len(html_text) < 40000 and _ANTIBOT_PATTERNS.search(html_text):
        return True
    return False


def _unwrap_consent_redirect(current_url: str, html_text: str) -> str | None:
    """Detect DPG Media / CMP JavaScript callbackUrl or meta-refresh redirect."""
    if not html_text:
        return None
    js_match = _JS_CALLBACK_RE.search(html_text)
    if js_match:
        return unquote(js_match.group(1))

    parsed = urlparse(current_url)
    if any(
        host in parsed.netloc.lower()
        for host in ("myprivacy.", "consent.", "privacygate")
    ):
        qs = parse_qs(parsed.query)
        for key in ("callbackUrl", "redirectUri", "continue"):
            if key in qs and qs[key]:
                target = unquote(qs[key][0])
                if target.startswith("http://") or target.startswith("https://"):
                    return target

    if len(html_text) < 16384:
        meta_match = _META_REFRESH_RE.search(html_text)
        if meta_match:
            return urljoin(current_url, meta_match.group(1).strip("'\""))
    return None


def _get_or_create_session(profile: str) -> Any:
    if "_SCRAPER_DEPS_LOADED" not in globals():
        evidence_cache.load_scraper_deps(globals())
    store = _SESSIONS
    if getattr(evidence_cache.TLS, "warm", False):
        store = evidence_cache.TLS.__dict__.setdefault("sessions", {})
    session = store.get(profile)
    if session is None:
        session = curl_requests.Session(impersonate=profile)
        session.cookies.update(DEFAULT_COOKIES)
        store[profile] = session
    return session


_POISON_BANNER = evidence_cache.POISON_BANNER
_assert_safe_url = evidence_cache.assert_safe_url
_screen_live_markdown = evidence_cache.screen_live_markdown
_parse_cache_control = evidence_cache.parse_cache_control


def _http_get(
    url: str,
    timeout: float = 30.0,
    extra_headers: dict[str, str] | None = None,
) -> Any:
    """Fetch URL with SSRF checks; fail closed on HTTP >= 400 or anti-bot gates."""
    _assert_safe_url(url)
    if "_SCRAPER_DEPS_LOADED" not in globals():
        evidence_cache.load_scraper_deps(globals())
    last_exc: Exception | None = None
    base_hdrs = {**DEFAULT_HEADERS, **(extra_headers or {})}

    def _safe_session_get(sess: Any, target_url: str, hdrs: dict[str, str]) -> Any:
        cur_url = target_url
        for _ in range(10):
            _assert_safe_url(cur_url)
            resp_hop = sess.get(
                cur_url,
                headers=hdrs,
                allow_redirects=False,
                timeout=timeout,
            )
            status = getattr(resp_hop, "status_code", 200)
            loc = resp_hop.headers.get("location") if hasattr(resp_hop, "headers") else None
            if status in (301, 302, 303, 307, 308) and loc:
                cur_url = urljoin(cur_url, str(loc).strip())
                _assert_safe_url(cur_url)
                continue
            final_hop_url = str(getattr(resp_hop, "url", cur_url) or cur_url)
            if final_hop_url and final_hop_url != cur_url:
                _assert_safe_url(final_hop_url)
            return resp_hop
        raise RuntimeError(f"Too many redirects fetching URL '{target_url}'")

    for profile in IMPERSONATE_PROFILES:
        session = _get_or_create_session(profile)
        try:
            resp = _safe_session_get(session, url, base_hdrs)
        except ValueError:
            raise
        except Exception as exc:
            exc_msg = str(exc)
            if "61" in exc_msg or "content encoding" in exc_msg.lower():
                identity_headers = {
                    **base_hdrs,
                    "Accept-Encoding": "identity",
                }
                try:
                    resp = _safe_session_get(session, url, identity_headers)
                except ValueError:
                    raise
                except Exception:
                    try:
                        raw_session = curl_requests.Session(
                            impersonate=profile,
                            curl_options={CurlOpt.HTTP_CONTENT_DECODING: 0},
                        )
                        raw_session.cookies.update(DEFAULT_COOKIES)
                        resp = _safe_session_get(raw_session, url, identity_headers)
                    except ValueError:
                        raise
                    except Exception as retry_exc:
                        last_exc = retry_exc
                        continue
            else:
                last_exc = exc
                continue

        if resp.status_code == 304 or resp.status_code >= 400:
            return resp

        content_type = resp.headers.get("content-type", "")
        is_html = "html" in content_type.lower() or not content_type
        if is_html:
            final_url = str(getattr(resp, "url", url))
            callback_url = _unwrap_consent_redirect(final_url, resp.text)
            if callback_url and callback_url != final_url:
                _assert_safe_url(callback_url)
                resp = _safe_session_get(session, callback_url, base_hdrs)
                if resp.status_code >= 400:
                    return resp

        final_url = str(getattr(resp, "url", url))
        if final_url:
            _assert_safe_url(final_url)
        if is_html and _is_antibot_or_error_page(
            resp.status_code, resp.text, final_url
        ):
            return resp
        return resp

    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"Failed to fetch URL '{url}'")


def _http_post(
    url: str, data: dict[str, str], timeout: float = 20.0
) -> Any:
    if "_SCRAPER_DEPS_LOADED" not in globals():
        evidence_cache.load_scraper_deps(globals())
    headers = {**DEFAULT_HEADERS, "Referer": "https://html.duckduckgo.com/"}
    session = curl_requests.Session(impersonate="chrome")
    return session.post(
        url,
        data=data,
        headers=headers,
        allow_redirects=True,
        timeout=timeout,
    )


def _fetch_html_via_browser(url: str, timeout: float = 25.0) -> str | None:
    """Tier 3 fallback: render JS-only SPAs on HTTP 200 via local headless Chrome."""
    _assert_safe_url(url)
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(
                channel="chrome",
                headless=True,
                args=["--disable-blink-features=AutomationControlled"],
            )
            try:
                probe_page = browser.new_page()
                native_ua = probe_page.evaluate("navigator.userAgent").replace(
                    "HeadlessChrome", "Chrome"
                )
                probe_page.close()

                context = browser.new_context(
                    locale="nl-NL",
                    user_agent=native_ua,
                )
                blocked_nav: list[str] = []
                context.route("**/*", evidence_cache.make_browser_ssrf_handler(blocked_nav))
                page = context.new_page()
                resp = page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=int(timeout * 1000),
                )
                if blocked_nav:
                    raise ValueError(f"Blocked SSRF browser redirect: {blocked_nav[0]}")
                page.wait_for_timeout(1200)
                for selector in (
                    "button:has-text('Akkoord')",
                    "button:has-text('Accepteren')",
                    "button:has-text('Accept all')",
                    "button:has-text('Accept')",
                ):
                    try:
                        loc = page.locator(selector).first
                        if loc.is_visible(timeout=400):
                            loc.click(timeout=1000)
                            page.wait_for_timeout(800)
                            break
                    except Exception:
                        pass
                if blocked_nav:
                    raise ValueError(f"Blocked SSRF browser redirect: {blocked_nav[0]}")
                if getattr(page, "url", ""):
                    _assert_safe_url(str(page.url))
                html_content = page.content()
                status_code = resp.status if resp is not None else 200
                if _is_antibot_or_error_page(
                    status_code, html_content, page.url
                ):
                    return None
                return html_content
            finally:
                browser.close()
    except ValueError:
        raise
    except Exception:
        return None


def _is_url(value: str) -> bool:
    lowered = value.lower()
    return lowered.startswith("http://") or lowered.startswith("https://")


def _split_url_and_filter(
    query_or_url: str, filter_query: str | None = None
) -> tuple[str, str | None]:
    """Split inline 'https://... <filter terms>' and combine with explicit filter_query."""
    stripped = query_or_url.strip()
    explicit_filter = (filter_query or "").strip()
    if _is_url(stripped):
        parts = stripped.split(None, 1)
        url_part = parts[0]
        inline_filter = parts[1].strip() if len(parts) > 1 else ""
        if (
            inline_filter
            and explicit_filter
            and _parse_regex_queries(inline_filter) is not None
            and _parse_regex_queries(explicit_filter) is not None
        ):
            combined = f"{inline_filter} | {explicit_filter}"
        else:
            combined = " ".join(
                f for f in (inline_filter, explicit_filter) if f
            ).strip()
        return url_part, (combined or None)
    return stripped, (explicit_filter or None)


def _is_pdf(url: str, content_type: str, content: bytes) -> bool:
    if "application/pdf" in content_type.lower():
        return True
    if content.startswith(b"%PDF-"):
        return True
    clean_url = url.split("?", 1)[0].split("#", 1)[0].lower()
    return clean_url.endswith(".pdf")


class _CurlPrimpClient:
    """Drop-in replacement for primp.Client using curl_cffi and OS native DNS."""

    def __init__(
        self, proxy: str | None = None, timeout: int | None = 10, **kwargs: Any
    ) -> None:
        if "_SCRAPER_DEPS_LOADED" not in globals():
            evidence_cache.load_scraper_deps(globals())
        self._timeout = float(timeout or 10)
        self._session = curl_requests.Session(
            impersonate="chrome",
            proxy=proxy,
            timeout=self._timeout,
        )

    def headers_update(self, headers: Mapping[str, str] | None) -> None:
        if headers:
            self._session.headers.update(dict(headers))

    def set_cookies(self, url: str, cookies: Mapping[str, str] | None) -> None:
        if cookies:
            self._session.cookies.update(dict(cookies))

    def request(self, method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        return self._session.request(method, url, *args, **kwargs)


def _is_ad_url(href: str) -> bool:
    lowered = href.strip().lower()
    return (
        not lowered.startswith(("http://", "https://"))
        or "bing.com/aclick" in lowered
        or "duckduckgo.com/y.js" in lowered
    )


def _is_ddg_anomaly(status_code: int, html_text: str) -> bool:
    if status_code != 200:
        return True
    return "anomaly-modal" in html_text or "cc=botnet" in html_text


def _clean_tracking_url(url: str) -> str:
    """Strip tracking query params."""
    if not url or "?" not in url:
        return url
    try:
        parts = urlsplit(url)
        if not parts.query:
            return url
        kept = [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if k.lower() not in _TRACKING_PARAMS_EXACT
            and not k.lower().startswith(_TRACKING_PARAM_PREFIXES)
        ]
        return urlunsplit(
            (
                parts.scheme,
                parts.netloc,
                parts.path,
                urlencode(kept, doseq=True),
                parts.fragment,
            )
        )
    except Exception:
        return url


_UNRESERVED_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
)
_PCT_ENCODED_RE = re.compile(r"%([0-9A-Fa-f]{2})")


def _normalize_pct_encoding(val: str) -> str:
    def _repl(m: re.Match[str]) -> str:
        hex_str = m.group(1).upper()
        byte_val = int(hex_str, 16)
        if byte_val < 128 and chr(byte_val) in _UNRESERVED_CHARS:
            return chr(byte_val)
        return f"%{hex_str}"

    return _PCT_ENCODED_RE.sub(_repl, val)


def _normalize_cache_url(url: str) -> str:
    """Normalize HTTP(S) URI per RFC 3986 Section 6."""
    cleaned = _clean_tracking_url((url or "").strip())
    if not cleaned:
        return ""
    try:
        parts = urlsplit(cleaned)
        scheme = parts.scheme.lower()
        hostname = (parts.hostname or "").lower()
        port = parts.port
        if (scheme == "http" and port == 80) or (
            scheme == "https" and port == 443
        ):
            port = None
        if hostname:
            if ":" in hostname and not hostname.startswith("["):
                host_part = f"[{hostname}]"
            else:
                host_part = hostname
            netloc = f"{host_part}:{port}" if port else host_part
            if parts.username is not None:
                userinfo = parts.username
                if parts.password is not None:
                    userinfo += f":{parts.password}"
                netloc = f"{userinfo}@{netloc}"
        else:
            netloc = parts.netloc.lower()

        path = _normalize_pct_encoding(parts.path or "/")
        if not path:
            path = "/"
        elif path != "/" and path.endswith("/"):
            path = path.rstrip("/") or "/"

        query = _normalize_pct_encoding(parts.query)
        return urlunsplit((scheme, netloc, path, query, ""))
    except Exception:
        return cleaned


def _normalize_filter_key(filter_query: str | None) -> str:
    """Normalize filter_query into sorted unique lowercase tokens for order-independent cache keys."""
    rqs = _parse_regex_queries(filter_query)
    if rqs is not None:
        return "re:" + "|".join(f"{fl}:{pat}" for fl, pat in rqs)
    tokens = [
        t
        for t in re.split(r"\W+", (filter_query or "").lower())
        if t
    ]
    return " ".join(sorted(set(tokens)))


def _escape_dsv_field(val: str, is_url: bool = False) -> str:
    """Escape a field for Positional Pipe-DSV (#schema:)."""
    cleaned = " ".join(str(val or "").splitlines()).strip()
    if is_url:
        return cleaned.replace("|", "%7C")
    return cleaned.replace("|", r"\|")


def _clean_ddgs_snippet(text: str, max_bytes: int = 380) -> str:
    """Deduplicate multi-card ddgs snippets within max_bytes."""
    cleaned = " ".join(str(text or "").split()).strip()
    if not cleaned:
        return ""
    if max_bytes <= 200 and " | " in cleaned:
        segments = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+|\s+\|\s+", cleaned)
            if s.strip()
        ]
    else:
        segments = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+", cleaned)
            if s.strip()
        ]
    deduped: list[str] = []
    seen_lower: set[str] = set()
    for seg in segments:
        key = seg.casefold()
        if key not in seen_lower:
            seen_lower.add(key)
            deduped.append(seg)
    if not deduped:
        return cleaned
    kept: list[str] = []
    sep = " | " if (max_bytes <= 200 and " | " in cleaned) else " "
    for idx, seg in enumerate(deduped):
        candidate = f"{sep.join(kept)}{sep}{seg}" if kept else seg
        if len(candidate.encode("utf-8")) <= max_bytes or idx == 0:
            kept.append(seg)
            if len(candidate.encode("utf-8")) >= max_bytes:
                break
        else:
            break
    return sep.join(kept)


def _rank_primary_authority_urls(results: list[Any]) -> list[str]:
    """Rank candidate URLs by primary authority tier (Tier 1 standards/gov/edu, Tier 2 official docs/preprints/code, Tier 3 other)."""
    scored: list[tuple[int, int, str]] = []
    seen_norm: set[str] = set()
    for idx, item in enumerate(results):
        raw_url = (
            (item.get("href") or item.get("url") or "")
            if isinstance(item, dict)
            else str(item or "")
        ).strip()
        if not _is_url(raw_url) or _is_ad_url(raw_url):
            continue
        norm = _normalize_cache_url(raw_url)
        if not norm or norm in seen_norm:
            continue
        seen_norm.add(norm)
        host = (urlparse(raw_url).hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        tier = 3
        is_official_tld = host.endswith((".gov", ".mil", ".edu")) or bool(
            re.search(r"\.(?:gov|mil|edu|gouv)\.[a-z]{2}$", host)
        )
        if (
            is_official_tld
            or any(
                host == d or host.endswith("." + d)
                for d in _TIER1_AUTHORITY_DOMAINS
            )
        ):
            tier = 1
        elif (
            host.startswith("docs.")
            or ".docs." in host
            or any(
                host == d or host.endswith("." + d)
                for d in _TIER2_AUTHORITY_DOMAINS
            )
        ):
            tier = 2
        scored.append((tier, idx, raw_url))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [x[2] for x in scored]


def _clean_ddg_href(raw_href: str) -> str:
    href = raw_href.strip()
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        qs = parse_qs(parsed.query)
        if "uddg" in qs and qs["uddg"]:
            return _clean_tracking_url(unquote(qs["uddg"][0]))
    return _clean_tracking_url(href)


def _parse_ddg_html(
    html_text: str, max_results: int = 10
) -> list[dict[str, Any]]:
    if "_SCRAPER_DEPS_LOADED" not in globals():
        evidence_cache.load_scraper_deps(globals())
    tree = lxml_html.fromstring(html_text)
    results: list[dict[str, Any]] = []
    for div in tree.xpath('//div[contains(@class, "result__body")]'):
        title_el = div.xpath('.//a[contains(@class, "result__a")]')
        if not title_el:
            continue
        snippet_el = div.xpath('.//*[contains(@class, "result__snippet")]')
        raw_href = title_el[0].get("href", "")
        cleaned_href = _clean_ddg_href(raw_href)
        if _is_ad_url(cleaned_href):
            continue
        results.append(
            {
                "title": _clean_ddgs_snippet(
                    " ".join(title_el[0].text_content().split()), max_bytes=160
                ),
                "href": cleaned_href,
                "body": _clean_ddgs_snippet(
                    " ".join(snippet_el[0].text_content().split())
                    if snippet_el
                    else "",
                    max_bytes=380,
                ),
            }
        )
        if len(results) >= max_results:
            break
    return results


def _decode_bing_href(raw_href: str) -> str:
    """Resolve Bing /ck/a click-tracking links (u=a1<base64url>) to the target URL."""
    parsed = urlparse(raw_href)
    host = (parsed.hostname or "").lower()
    if (host == "bing.com" or host.endswith(".bing.com")) and parsed.path.startswith("/ck/"):
        token = (parse_qs(parsed.query).get("u") or [""])[0]
        if token.startswith("a1"):
            import base64

            payload = token[2:]
            payload += "=" * (-len(payload) % 4)
            with contextlib.suppress(Exception):
                decoded = base64.urlsafe_b64decode(payload).decode("utf-8")
                if urlparse(decoded).scheme in {"http", "https"}:
                    return _clean_tracking_url(decoded)
        return ""
    return _clean_tracking_url(raw_href)


def _parse_bing_html(
    html_text: str, max_results: int = 10
) -> list[dict[str, Any]]:
    if "_SCRAPER_DEPS_LOADED" not in globals():
        evidence_cache.load_scraper_deps(globals())
    tree = lxml_html.fromstring(html_text)
    results: list[dict[str, Any]] = []
    for li in tree.xpath('//li[contains(@class, "b_algo")]'):
        link = li.xpath(".//h2/a")
        if not link:
            continue
        href = _decode_bing_href((link[0].get("href") or "").strip())
        if not href or _is_ad_url(href):
            continue
        snippet = li.xpath('.//div[contains(@class, "b_caption")]//p')
        results.append(
            {
                "title": _clean_ddgs_snippet(
                    " ".join(link[0].text_content().split()), max_bytes=160
                ),
                "href": href,
                "body": _clean_ddgs_snippet(
                    " ".join(snippet[0].text_content().split()) if snippet else "",
                    max_bytes=380,
                ),
            }
        )
        if len(results) >= max_results:
            break
    return results


def _search_bing_fallback(
    query: str, max_results: int = 10
) -> list[dict[str, Any]]:
    """Tier 2 fallback: direct Bing HTML via curl_cffi (independent of DDG bot checks)."""
    if "_SCRAPER_DEPS_LOADED" not in globals():
        evidence_cache.load_scraper_deps(globals())
    resp = curl_requests.get(
        "https://www.bing.com/search?" + urlencode({"q": query, "setlang": "en"}),
        headers=DEFAULT_HEADERS,
        impersonate="chrome",
        timeout=15,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Bing HTTP {resp.status_code}")
    return _parse_bing_html(resp.text, max_results=max_results)


_SEARCH_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "how", "what", "when", "where", "who",
    "why", "are", "was", "were", "will", "can", "could", "should", "not", "but", "into", "onto",
    "about", "your", "our", "use", "using", "via", "over", "under", "more", "less", "best", "new",
})


_TECH_2CHAR_TOKENS = frozenset({
    "go", "js", "ts", "ai", "os", "io", "db", "ui", "ux", "3d", "2d", "gi", "rt", "aa", "vr", "ar", "ml",
})


def _query_terms(query: str) -> list[str]:
    terms: list[str] = []
    seen: set[str] = set()
    for raw in re.findall(r"[a-z0-9_]+", query.lower()):
        if "_" in raw and len(raw) >= 3 and raw not in seen:
            seen.add(raw)
            terms.append(raw)
        for tok in raw.split("_"):
            if (len(tok) >= 3 or tok in _TECH_2CHAR_TOKENS) and tok not in _SEARCH_STOPWORDS and tok not in seen:
                seen.add(tok)
                terms.append(tok)
    return terms


_DECOY_HOST_RE = re.compile(
    r"(?:^|\.)(?:telegraaf\.nl|ad\.nl|zhihu\.com|hls\.harvard\.edu|tilburguniversity\.edu)$",
    re.IGNORECASE,
)


def _item_term_hits(item: dict[str, Any], terms: list[str]) -> int:
    hay = f"{item.get('title', '')} {item.get('href', '')} {item.get('body', '')}".lower()
    hits = 0
    for t in terms:
        if "_" in t or len(t) <= 3:
            pat = rf"(?<![a-z0-9_]){re.escape(t)}(?![a-z0-9_])"
        else:
            pat = rf"(?<![a-z0-9]){re.escape(t)}(?:s|es|ed|ing)?(?![a-z0-9])"
        if re.search(pat, hay):
            hits += 1
    return hits


def _is_decoy_result(item: dict[str, Any], hits: int) -> bool:
    href = str(item.get("href") or "").lower()
    host = (urlparse(href).hostname or "").lower()
    if "/r/rule34" in href and hits <= 1:
        return True
    return bool(_DECOY_HOST_RE.search(host) and hits <= 1)


def _filter_decoy_search_results(query: str, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Lightweight tier guard: drop known decoy SERPs and all-0-overlap >=5-term anti-bot pages."""
    terms = _query_terms(query)
    if len(terms) < 3 or not results:
        return results
    kept: list[dict[str, Any]] = []
    any_hit = False
    for item in results:
        hits = _item_term_hits(item, terms)
        if _is_decoy_result(item, hits):
            continue
        if hits >= 1:
            any_hit = True
        kept.append(item)
    if not kept:
        return []
    if len(terms) >= 5 and not any_hit:
        return []
    return kept


def _filter_relevant_search_results(query: str, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop decoy/1-hit homepage SERPs: require >=2 distinct word-boundary hits on >=4-term queries."""
    terms = _query_terms(query)
    if len(terms) < 3 or not results:
        return results
    min_hits = 2 if len(terms) >= 4 else 1
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for idx, item in enumerate(results):
        hits = _item_term_hits(item, terms)
        if _is_decoy_result(item, hits):
            continue
        if hits >= min_hits:
            scored.append((hits, -idx, item))
    if not scored:
        return []
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    return [s[2] for s in scored]


def _search_ddgs_fallback(
    query: str, max_results: int = 10
) -> list[dict[str, Any]]:
    """Tier 1 metasearch via native ddgs (region=us-en, bing/yahoo/ddg) with locked CurlPrimpClient fallback."""
    global _ORIG_PRIMP_CLIENT
    if "_SCRAPER_DEPS_LOADED" not in globals():
        evidence_cache.load_scraper_deps(globals())

    def _run_ddgs(q: str, use_curl: bool) -> list[dict[str, Any]]:
        global _ORIG_PRIMP_CLIENT
        with _PRIMP_SWAP_LOCK:
            cur_client = getattr(primp, "Client", None)
            if _ORIG_PRIMP_CLIENT is None and cur_client is not None and cur_client is not _CurlPrimpClient:
                _ORIG_PRIMP_CLIENT = cur_client
            if _ORIG_PRIMP_CLIENT is not None:
                primp.Client = _CurlPrimpClient if use_curl else _ORIG_PRIMP_CLIENT
            try:
                with evidence_cache.stdout_guard():
                    raw = DDGS().text(
                        q, region="us-en", max_results=max_results * 2, backend="bing,yahoo,duckduckgo"
                    )
            except DDGSException as exc:
                if str(exc).strip() == "No results found.":
                    return []
                raise
            finally:
                if _ORIG_PRIMP_CLIENT is not None:
                    primp.Client = _ORIG_PRIMP_CLIENT
        items: list[dict[str, Any]] = []
        for item in raw or []:
            href = _clean_tracking_url((item.get("href") or "").strip())
            if _is_ad_url(href):
                continue
            items.append(
                {
                    "title": _clean_ddgs_snippet(
                        (item.get("title") or "Untitled").strip(), max_bytes=160
                    ),
                    "href": href,
                    "body": _clean_ddgs_snippet(
                        (item.get("body") or "").strip(), max_bytes=380
                    ),
                }
            )
            if len(items) >= max_results * 2:
                break
        return items

    queries = [query]
    terms = _query_terms(query)
    if len(terms) > 6:
        queries.append(" ".join(terms[:6]))

    last_exc: Exception | None = None
    any_clean = False
    for q in queries:
        for use_curl in (False, True):
            try:
                raw_items = _run_ddgs(q, use_curl=use_curl)
                any_clean = True
                last_exc = None
                cand = _filter_relevant_search_results(q, raw_items)
            except Exception as exc:
                last_exc = exc
                continue
            if cand:
                return cand[:max_results]
    if not any_clean and last_exc is not None:
        raise last_exc
    return []


def _extract_json_ld_items(
    tree: Any, base_url: str, max_items: int = 20
) -> list[str]:
    """Layer A: Extract Schema.org Product, Offer and ItemList entries from JSON-LD scripts."""
    items_dsv: list[str] = []
    seen_titles: set[str] = set()

    def _format_product(obj: dict[str, Any]) -> str | None:
        name = " ".join(str(obj.get("name") or "").split())
        if not name:
            return None
        raw_url = obj.get("url") or ""
        offers = obj.get("offers")
        if isinstance(offers, list) and offers:
            offers = offers[0]
        if not raw_url and isinstance(offers, dict):
            raw_url = offers.get("url") or ""
        item_url = (
            _clean_tracking_url(urljoin(base_url, str(raw_url)))
            if raw_url
            else ""
        )

        price_str = ""
        if isinstance(offers, dict):
            price = offers.get("price")
            if price is None:
                price = offers.get("lowPrice")
            currency = offers.get("priceCurrency") or "EUR"
            avail = str(offers.get("availability") or "").rsplit("/", 1)[-1]
            if price is not None:
                if (
                    not item_url
                    and str(price) in ("1", "1.0", "1.00")
                    and not obj.get("description")
                ):
                    return None
                price_str = f"{currency} {price}"
                if avail:
                    price_str += f" ({avail})"

        rating_str = ""
        agg = obj.get("aggregateRating")
        if isinstance(agg, dict):
            rv = agg.get("ratingValue")
            rc = agg.get("reviewCount") or agg.get("ratingCount")
            if rv:
                rating_str = f"Rating: {rv}" + (
                    f" ({rc} reviews)" if rc else ""
                )

        desc = " ".join(str(obj.get("description") or "").split())
        if len(desc) > 180:
            desc = desc[:177] + "..."

        norm_key = name.lower()
        if norm_key in seen_titles:
            return None
        seen_titles.add(norm_key)

        details_parts: list[str] = []
        if rating_str:
            details_parts.append(rating_str)
        if desc and desc.lower() != name.lower():
            details_parts.append(desc)
        details = " — ".join(details_parts)
        return (
            f"{_escape_dsv_field(name)}|"
            f"{_escape_dsv_field(price_str)}|"
            f"{_escape_dsv_field(item_url, is_url=True)}|"
            f"{_escape_dsv_field(details)}"
        )

    def _walk_ld(node: Any) -> None:
        if len(items_dsv) >= max_items:
            return
        if isinstance(node, list):
            for el in node:
                _walk_ld(el)
        elif isinstance(node, dict):
            t_raw = node.get("@type")
            types = (
                [str(x) for x in t_raw]
                if isinstance(t_raw, list)
                else [str(t_raw or "")]
            )
            if any(
                t in ("Product", "Offer", "IndividualProduct") for t in types
            ):
                formatted = _format_product(node)
                if formatted:
                    items_dsv.append(formatted)
            elif "ListItem" in types and isinstance(node.get("item"), dict):
                _walk_ld(node["item"])
            else:
                for k in (
                    "itemListElement",
                    "@graph",
                    "mainEntity",
                    "hasVariant",
                ):
                    if k in node:
                        _walk_ld(node[k])

    for raw in tree.xpath("//script[@type='application/ld+json']/text()"):
        try:
            data = json.loads(raw.strip())
            _walk_ld(data)
        except Exception:
            continue
    return items_dsv


def _extract_hydration_items(
    tree: Any, base_url: str, max_items: int = 20
) -> list[str]:
    """Layer B: Extract listing/product items from Next.js __NEXT_DATA__ or SSR state JSON."""
    items_dsv: list[str] = []
    seen_titles: set[str] = set()

    def _format_candidate(d: dict[str, Any]) -> str | None:
        title = d.get("title") or d.get("name") or d.get("headline")
        if not isinstance(title, str) or len(title.strip()) < 3:
            return None
        title = " ".join(title.split())

        price_val = ""
        pi = d.get("priceInfo") or d.get("price") or d.get("offers")
        if isinstance(pi, dict):
            cents = pi.get("priceCents")
            ptype = pi.get("priceType")
            if cents is not None:
                price_val = f"EUR {cents / 100:.2f}"
            elif pi.get("price") is not None:
                price_val = f"{pi.get('currency', 'EUR')} {pi.get('price')}"
            elif ptype:
                price_val = str(ptype)
        elif isinstance(pi, (int, float, str)) and str(pi).strip():
            price_val = str(pi).strip()

        title_lower = title.lower()
        if price_val in ("", "0", "0.00", "EUR 0.00", "EUR 0") and any(
            kw in title_lower
            for kw in ("gezocht", "wij kopen", "hoogste inkoop")
        ):
            return None

        raw_url = (
            d.get("vipUrl")
            or d.get("url")
            or d.get("href")
            or d.get("seoUrl")
            or ""
        )
        item_url = (
            _clean_tracking_url(urljoin(base_url, raw_url))
            if isinstance(raw_url, str) and raw_url
            else ""
        )

        desc_raw = (
            d.get("description")
            or d.get("categorySpecificDescription")
            or d.get("summary")
            or ""
        )
        desc = " ".join(str(desc_raw).split()) if isinstance(desc_raw, str) else ""
        if len(desc) > 180:
            desc = desc[:177] + "..."

        city = ""
        if isinstance(d.get("location"), dict):
            city = str(
                d["location"].get("cityName")
                or d["location"].get("countryName")
                or ""
            ).strip()

        if not (price_val or item_url):
            return None
        if not price_val and not d.get("itemId") and not d.get("vipUrl"):
            return None

        norm_key = f"{title.lower()}|{item_url}"
        if norm_key in seen_titles:
            return None
        seen_titles.add(norm_key)

        details_parts = [p for p in (city, desc) if p]
        details = " — ".join(details_parts)
        return (
            f"{_escape_dsv_field(title)}|"
            f"{_escape_dsv_field(price_val)}|"
            f"{_escape_dsv_field(item_url, is_url=True)}|"
            f"{_escape_dsv_field(details)}"
        )

    def _walk_json(node: Any) -> None:
        if len(items_dsv) >= max_items:
            return
        if isinstance(node, list):
            for el in node:
                _walk_json(el)
        elif isinstance(node, dict):
            line = _format_candidate(node)
            if line:
                items_dsv.append(line)
            for v in node.values():
                if isinstance(v, (dict, list)):
                    _walk_json(v)

    for raw in tree.xpath(
        "//script[@id='__NEXT_DATA__' or contains(@id, 'STATE')]/text()"
    ):
        try:
            data = json.loads(raw.strip())
            _walk_json(data)
        except Exception:
            continue
    return items_dsv


def _extract_dom_cards(
    tree: Any, base_url: str, max_items: int = 20
) -> list[str]:
    """Layer C: Extract repeating product/result cards from generic semantic DOM structures."""
    items_dsv: list[str] = []
    seen_titles: set[str] = set()
    xpath_cards = (
        "//li[contains(@class, 's-card') or contains(@class, 's-item') "
        "or contains(@class, 'Listing') or contains(@class, 'product') "
        "or contains(@class, 'result')]"
        " | //div[contains(@class, 's-card') or contains(@class, 'product-card') "
        "or contains(@class, 'search-result')]"
    )
    cards = tree.xpath(xpath_cards)
    if not cards:
        article_nodes = tree.xpath("//article")
        if len(article_nodes) >= 2:
            cards = article_nodes
    for card in cards:
        if len(items_dsv) >= max_items:
            break
        for bad_el in card.xpath(
            ".//script | .//style | .//svg | .//noscript"
        ):
            parent = bad_el.getparent()
            if parent is not None:
                parent.remove(bad_el)

        title_nodes = card.xpath(
            ".//*[contains(@class, 's-card__title') or contains(@class, 's-item__title') "
            "or contains(@class, 'title') or self::h2 or self::h3 or self::h4]"
        )
        title = ""
        for tn in title_nodes:
            t_cand = _UI_NOISE_RE.sub(
                "", " ".join(tn.text_content().split())
            ).strip()
            if len(t_cand) >= 5 and t_cand.lower() not in (
                "shop on ebay",
                "vergelijken",
                "brand new",
                "nieuw (anders) | zakelijk",
                "tweedehands | zakelijk",
            ):
                title = t_cand
                break
        if not title:
            continue

        href = ""
        for a in card.xpath(".//a[@href]"):
            h = (a.get("href") or "").strip()
            if h and not h.lower().startswith(
                ("#", "javascript:", "mailto:", "tel:")
            ):
                href = _clean_tracking_url(urljoin(base_url, h))
                break
        if "itm/123456" in href:
            continue

        price_str = ""
        for pnode in card.xpath(
            ".//*[contains(@class, 'price') or contains(@id, 'price')]"
        ):
            p_text = " ".join(pnode.text_content().split())
            pm = _DOM_PRICE_RE.search(p_text)
            if pm:
                price_str = pm.group(0).strip()
                break

        raw_card_text = _KLEINANZEIGEN_LD_NOISE_RE.sub(
            " ", card.text_content()
        )
        full_text = _UI_NOISE_RE.sub(
            " ", " ".join(raw_card_text.split())
        ).strip()
        details = full_text.replace(title, "", 1).strip(" -|·,")
        if not details and not href:
            continue
        if not price_str:
            price_match = _DOM_PRICE_RE.search(details)
            price_str = price_match.group(0).strip() if price_match else ""

        if len(details) > 220:
            details = details[:217] + "..."

        norm_title = title.lower()
        if price_str in ("", "0", "0 €", "EUR 0.00", "EUR 0") and (
            norm_title.startswith(("gezocht", "suche "))
            or "wij kopen" in norm_title
            or "hoogste inkoop" in norm_title
        ):
            continue
        if norm_title in seen_titles:
            continue
        seen_titles.add(norm_title)

        items_dsv.append(
            f"{_escape_dsv_field(title)}|"
            f"{_escape_dsv_field(price_str)}|"
            f"{_escape_dsv_field(href, is_url=True)}|"
            f"{_escape_dsv_field(details)}"
        )
    return items_dsv


def _format_structured_items(
    items: list[Any], heading: str = "## Extracted Items"
) -> str:
    """Format extracted catalog/product items in Positional Pipe-DSV (#schema:title|price|url|details)."""
    if not items:
        return ""
    rows = [f"{heading} ({len(items)})", "#schema:title|price|url|details"]
    for item in items:
        if isinstance(item, dict):
            t = _escape_dsv_field(item.get("title", ""))
            p = _escape_dsv_field(item.get("price", ""))
            u = _escape_dsv_field(
                _clean_tracking_url(str(item.get("url", ""))), is_url=True
            )
            d = _escape_dsv_field(item.get("details", ""))
            rows.append(f"{t}|{p}|{u}|{d}")
        else:
            rows.append(str(item))
    return "\n".join(rows)


def _extract_portal_headlines(html_text: str, base_url: str) -> str:
    """Extract structured headlines and links from portal/overview pages."""
    if "_SCRAPER_DEPS_LOADED" not in globals():
        evidence_cache.load_scraper_deps(globals())
    try:
        tree = lxml_html.fromstring(html_text)
    except Exception:
        return ""

    seen: set[str] = set()
    items: list[str] = []
    xpath_query = (
        '//a[contains(@class, "headline") '
        "or ancestor::h1 or ancestor::h2 or ancestor::h3 "
        "or ancestor::article//a]"
    )
    for node in tree.xpath(xpath_query):
        text = " ".join(node.text_content().split())
        href = (node.get("href") or "").strip()
        if (
            len(text) < 12
            or not href
            or href.startswith("#")
            or href.startswith("javascript:")
        ):
            continue
        full_url = _clean_tracking_url(urljoin(base_url, href))
        key = f"{text}|{full_url}"
        if key in seen:
            continue
        seen.add(key)
        items.append(f"- [{text}]({full_url})")
    return "\n".join(items)


def _is_box_drawing_line(stripped: str) -> bool:
    """Detect pure Unicode/ASCII box-drawing lines without touching Markdown tables."""
    if not stripped:
        return False
    if _ASCII_BOX_LINE_RE.match(stripped):
        return True
    if any(ch in _BOX_BORDER_CHARS - {" "} for ch in stripped):
        if all(ch in _BOX_BORDER_CHARS for ch in stripped):
            return True
        if stripped.startswith(
            ("┌", "└", "├", "│", "╔", "╚", "║")
        ) and stripped.endswith(("┐", "┘", "┤", "│", "╗", "╝", "║")):
            return True
    return False


def _clean_plain_text_body(text: str, include_code: bool = False) -> str:
    """Clean extracted HTML/PDF body text: strip permalinks, inline link URLs, formatting, UI buttons & code fences."""
    if not text:
        return ""
    working = text
    if not include_code:
        working = re.sub(r"`([^`\n]+)`", r"\1", working)

    out_lines: list[str] = []
    in_fenced_code = False
    last_non_empty_stripped = ""
    for raw_line in working.splitlines():
        if "itm/123456" in raw_line:
            continue
        stripped_raw = raw_line.strip()
        if stripped_raw.startswith(("```", "~~~")):
            if include_code:
                in_fenced_code = not in_fenced_code
                out_lines.append(raw_line.rstrip())
            continue
        if in_fenced_code:
            out_lines.append(raw_line.rstrip())
            continue
        if _FINANCING_FOOTNOTE_RE.match(stripped_raw):
            continue

        line = _UI_NOISE_RE.sub("", raw_line)
        line = re.sub(
            r"\[(?:#|¶|permalink)\]\([^)]*\)", "", line, flags=re.IGNORECASE
        )
        if line.lstrip().startswith("#"):
            line = re.sub(r"\s*[#¶]+\s*$", "", line)
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
        line = re.sub(r"\*\*([^*]+)\*\*", r"\1", line)
        line = re.sub(r"__([^_]+)__", r"\1", line)

        s = line.strip()
        if _BOILERPLATE_LINE_RE.match(s):
            continue
        if _FINANCING_FOOTNOTE_RE.match(s):
            continue
        if _is_box_drawing_line(s):
            continue
        if re.search(r"(?:\.\s*){4,}\d+\s*$", s):
            continue
        if re.search(r"Standards Track\s+\[Page \d+\]", s, re.I):
            continue
        if s:
            if s == last_non_empty_stripped:
                continue
            last_non_empty_stripped = s
        out_lines.append(line.rstrip())

    cleaned = "\n".join(out_lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _extract_main_markdown(
    html_text: str, url: str, include_code: bool = False
) -> str:
    """Extract readable body via trafilatura keeping <pre> blocks."""
    if "_SCRAPER_DEPS_LOADED" not in globals():
        evidence_cache.load_scraper_deps(globals())
    prune_xpath = ["//script", "//style", "//svg", "//noscript", "//iframe"]
    extracted = trafilatura.extract(
        html_text,
        url=url,
        output_format="markdown",
        include_tables=True,
        include_links=False,
        include_formatting=False,
        favor_recall=True,
        prune_xpath=prune_xpath,
    )
    body = (extracted or "").strip()
    if body or "<pre" in html_text.lower():
        try:
            tree = lxml_html.fromstring(html_text)
            for bad in tree.xpath("//script | //style | //svg | //noscript | //iframe"):
                parent = bad.getparent()
                if parent is not None:
                    parent.remove(bad)
            heading_map: dict[str, str] = {}
            for level, tag in (("#", "h1"), ("##", "h2"), ("###", "h3")):
                for h_node in tree.xpath(f"//{tag}"):
                    h_txt = " ".join(h_node.text_content().split())
                    h_txt = re.sub(r"\s*[#¶]+\s*$", "", h_txt).strip()
                    if h_txt and h_txt not in heading_map:
                        heading_map[h_txt] = f"{level} {h_txt}"
            if heading_map and body:
                restored_lines: list[str] = []
                for line in body.splitlines():
                    s_line = re.sub(
                        r"\s*[#¶]+\s*$", "", line.strip()
                    ).strip()
                    if s_line in heading_map:
                        restored_lines.append("")
                        restored_lines.append(heading_map[s_line])
                        restored_lines.append("")
                    else:
                        restored_lines.append(line)
                body = "\n".join(restored_lines)

            for pre in tree.xpath("//article//pre | //main//pre | //body//pre | //pre"):
                pre_txt = pre.text_content().strip()
                if not pre_txt:
                    continue
                first_line = next(
                    (l.strip() for l in pre_txt.splitlines() if l.strip()), ""
                )
                if pre_txt in body:
                    if include_code and f"```\n{pre_txt}\n```" not in body:
                        body = body.replace(
                            pre_txt, f"```\n{pre_txt}\n```", 1
                        )
                elif not first_line or first_line not in body:
                    if include_code:
                        body = f"{body}\n\n```\n{pre_txt}\n```".strip()
                    else:
                        body = f"{body}\n\n{pre_txt}".strip()
        except Exception:
            pass
    return _clean_plain_text_body(body, include_code=include_code)


def _html_to_markdown(
    html_text: str,
    url: str,
    filter_query: str | None = None,
    include_code: bool = False,
) -> str | None:
    if "_SCRAPER_DEPS_LOADED" not in globals():
        evidence_cache.load_scraper_deps(globals())
    cleaned_body = _extract_main_markdown(
        html_text, url, include_code=include_code
    )

    structured_items: list[str] = []
    from_fallback_dom = False
    try:
        tree = lxml_html.fromstring(html_text)
        ld_items = _extract_json_ld_items(tree, url)
        hyd_items = _extract_hydration_items(tree, url)
        dom_items = _extract_dom_cards(tree, url)
        if len(ld_items) >= 2 and len(ld_items) >= len(hyd_items):
            structured_items = ld_items
        elif hyd_items:
            structured_items = hyd_items
        elif ld_items:
            structured_items = ld_items
        else:
            structured_items = dom_items
            from_fallback_dom = True
    except Exception:
        structured_items = []

    priced_count = sum(
        1
        for item in structured_items
        if len(item.split("|")) >= 2 and bool(item.split("|")[1].strip())
    )
    if (
        from_fallback_dom
        and priced_count == 0
        and len(cleaned_body) >= 400
    ):
        structured_items = []

    sections: list[str] = []
    if structured_items:
        sections.append(_format_structured_items(structured_items))

    if (
        len(html_text) > 30000
        and len(cleaned_body) < 4000
        and not structured_items
    ):
        headlines = _extract_portal_headlines(html_text, url)
        if headlines:
            sections.append(headlines)

    skip_duplicate_body = False
    if len(structured_items) >= 5 and priced_count >= 2:
        if not filter_query:
            skip_duplicate_body = True
        else:
            raw_terms = [
                t.lower()
                for t in re.split(r"\W+", filter_query)
                if len(t) >= 2 and t.lower() not in _STOPWORDS
            ] or [filter_query.strip().lower()]
            if any(
                any(term in item.lower() for term in raw_terms)
                for item in structured_items
            ):
                skip_duplicate_body = True

    if cleaned_body and not skip_duplicate_body:
        sections.append(cleaned_body)

    combined = "\n\n".join(s for s in sections if s).strip()
    if not combined:
        return None
    if len(combined) < 600 and _ANTIBOT_PATTERNS.search(combined):
        return None
    return combined


def _apply_content_filter(
    markdown_body: str,
    url: str,
    filter_query: str,
    max_blocks: int = 40,
    max_headings: int = 25,
    max_bytes: int | None = None,
    skip_site_fallback: bool = False,
) -> str:
    """Filter Markdown blocks by query within max_bytes and track session deltas."""
    raw_terms = [
        t.lower()
        for t in re.split(r"\W+", filter_query)
        if len(t) >= 2 and t.lower() not in _STOPWORDS
    ]
    if not raw_terms:
        raw_terms = [filter_query.strip().lower()]

    headings: list[str] = []
    for line in markdown_body.splitlines():
        s = line.strip()
        if s.startswith("#") and not s.startswith("#schema:"):
            if max_headings < 25 and not s.startswith(("# ", "## ", "### ")):
                continue
            clean_h = re.sub(
                r"\[(?:#|¶|permalink)\]\([^)]*\)", "", s, flags=re.IGNORECASE
            ).strip()
            clean_h = re.sub(r"\s*[#¶]+\s*$", "", clean_h).strip()
            if clean_h and clean_h not in headings and len(headings) < max_headings:
                headings.append(clean_h)

    blocks: list[str] = []
    for chunk in re.split(r"\n\s*\n", markdown_body):
        c = chunk.strip()
        if not c:
            continue
        if "#schema:" in c or c.startswith("## Extracted Items"):
            for row in c.splitlines():
                rs = row.strip()
                if rs and not rs.startswith("#"):
                    blocks.append(rs)
        elif "\n" in c and not c.startswith(("```", "|")):
            for row in c.splitlines():
                rs = row.strip()
                if rs and not rs.startswith("#"):
                    blocks.append(rs)
        elif not c.startswith("#"):
            blocks.append(c)

    scored: list[tuple[int, int, str]] = []
    for idx, block in enumerate(blocks):
        if block.startswith("#") and "\n" not in block:
            continue
        lowered = block.lower()
        hits = sum(1 for term in raw_terms if term in lowered)
        if hits > 0:
            scored.append((hits, -idx, block))

    norm_url = _normalize_cache_url(url)
    prior_sent = _SESSION_SENT_BLOCKS.get(norm_url)
    toc = (
        "## Page Headings Index\n" + "\n".join(headings) + "\n\n"
        if headings and prior_sent is None
        else ""
    )

    if scored:
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        candidates = [item[2] for item in scored[:max_blocks]]
        delta_notice = ""
        if prior_sent is not None:
            new_cands = [
                b
                for b in candidates
                if hashlib.sha1(b.encode("utf-8")).hexdigest()[:16] not in prior_sent
            ]
            if new_cands:
                omitted_n = len(candidates) - len(new_cands)
                candidates = new_cands
                delta_notice = f"\n\n<!-- +{omitted_n} already-shown blocks & ToC omitted for this URL in current session -->"
            else:
                delta_notice = "\n\n<!-- +0 already-shown blocks & ToC omitted for this URL in current session -->"

        if max_bytes is not None and max_bytes > 0 and candidates:
            if toc and len(toc.encode("utf-8")) > max_bytes // 4:
                max_h = 3 if max_bytes <= 1200 else 8
                short_h = headings[: min(len(headings), max_h)]
                toc = "## Page Headings Index\n" + "\n".join(short_h) + "\n\n"
            selected: list[str] = [candidates[0]]
            overhead = len(toc.encode("utf-8")) + len(delta_notice.encode("utf-8")) + 120
            for blk in candidates[1:]:
                trial = "\n\n".join(selected + [blk])
                if overhead + len(trial.encode("utf-8")) <= max_bytes:
                    selected.append(blk)
                else:
                    break
        else:
            selected = candidates

        sent_set = _SESSION_SENT_BLOCKS.setdefault(norm_url, set())
        for blk in selected:
            sent_set.add(hashlib.sha1(blk.encode("utf-8")).hexdigest()[:16])

        filter_block = (
            f"## Filtered Matches ({len(selected)} of {len(blocks)} blocks matching `{filter_query}`)\n\n"
            + "\n\n".join(selected)
            + delta_notice
        )
        return f"{toc}{filter_block}"

    parsed = urlparse(url)
    domain = parsed.netloc.lower()
    if domain.startswith("www."):
        domain = domain[4:]
    if skip_site_fallback:
        fallback_block = (
            f"## Filtered Matches for `{filter_query}` (0 direct matches on page; escalating)"
        )
        return f"{toc}{fallback_block}"
    site_fallback = (
        _search_duckduckgo(f"site:{domain} {filter_query}")
        if domain
        else ""
    )
    fallback_block = (
        f"## Filtered Matches for `{filter_query}` (0 direct matches on page; `site:{domain}` fallback below)\n\n"
        f"{site_fallback}"
    )
    summary_excerpt = markdown_body[:2500].strip()
    if summary_excerpt:
        return f"{toc}{fallback_block}\n\n---\n\n{summary_excerpt}"
    return f"{toc}{fallback_block}"


_REGEX_PIPE_SPLIT_RE = re.compile(r"\s+\|\s+(?=(?:re|regex):)", re.IGNORECASE)
_MAX_HTML_CHARS = 512 * 1024
_MAX_REGEX_LEN = 200
_MAX_REGEX_MATCHES = 40


def _remove_preserving_tail(node: Any) -> None:
    parent = node.getparent()
    if parent is None:
        return
    tail = node.tail
    if tail:
        prev = node.getprevious()
        if prev is not None:
            prev.tail = (prev.tail or "") + tail
        else:
            parent.text = (parent.text or "") + tail
    parent.remove(node)


def _sanitize_html_blob(html_text: str) -> bytes:
    """Strip noise via lxml DOM (keeping JSON-LD, __NEXT_DATA__ & .tail text) and gzip."""
    if not html_text:
        return b""
    cleaned_in = re.sub(
        r"^\ufeff?(?:\s*<\?xml[^?]*\?>\s*)?", "", html_text, flags=re.IGNORECASE
    )
    try:
        from lxml import etree, html as lxml_html
        tree = lxml_html.fromstring(cleaned_in)
        for bad in tree.xpath("//style | //svg | //noscript | //template | //comment()"):
            _remove_preserving_tail(bad)
        for sc in tree.xpath("//script"):
            st = (sc.get("type") or "").split(";", 1)[0].strip().lower()
            if st != "application/ld+json" and (sc.get("id") or "").strip() != "__NEXT_DATA__":
                _remove_preserving_tail(sc)
        cleaned = etree.tostring(tree, encoding="unicode", method="html")
        if len(cleaned) > _MAX_HTML_CHARS:
            cleaned = cleaned[:_MAX_HTML_CHARS]
        return gzip.compress(cleaned.encode("utf-8"), compresslevel=6)
    except Exception:
        return b""


def _load_html_blob(blob: bytes | None) -> str:
    if not blob:
        return ""
    try:
        return gzip.decompress(bytes(blob)).decode("utf-8", errors="ignore")
    except Exception:
        return ""


def _parse_regex_queries(filter_query: str | None) -> list[tuple[str, str]] | None:
    """Parse 1+ regex specs: re:/pat/[im], regex:pat, or 're:/p1/ | re:/p2/'."""
    if not filter_query:
        return None
    raw = filter_query.strip()
    if not raw.lower().startswith(("re:", "regex:")):
        return None
    out: list[tuple[str, str]] = []
    for part in _REGEX_PIPE_SPLIT_RE.split(raw):
        p = part.strip()
        low = p.lower()
        if low.startswith("re:/"):
            end = p.rfind("/")
            if end <= 4:
                return None
            pat, flags = p[4:end], p[end + 1:]
            if not pat or not re.fullmatch(r"[im]*", flags) or re.search(r"(?<!\\)/", pat):
                return None
            out.append((flags, pat))
        elif low.startswith(("re:", "regex:")):
            pat = p.split(":", 1)[1].strip()
            if not pat:
                return None
            out.append(("i", pat))
        else:
            return None
    return out or None


def _is_unsafe_regex(pattern: str) -> bool:
    if len(re.findall(r"(?<!\\)(?:[+*]|\{\d+,?\d*\})", pattern)) > 8:
        return True
    # Block numbered/named backreferences and repeated unbounded wildcards.
    if re.search(r"(?<!\\)(?:\\\\)*\\[1-9]|\(\?P=[A-Za-z_]\w*\)", pattern):
        return True
    unbounded_atom = (
        r"(?:(?<!\\)(?:\\\\)*\.|\[(?:\\s\\S|\\S\\s|\\w\\W|\\W\\w|\\d\\D|\\D\\d)\])"
        r"(?:[*+]|\{\d+,\})"
    )
    if re.search(rf"{unbounded_atom}.*{unbounded_atom}", pattern, re.DOTALL):
        return True
    if re.search(r"\{[0-9]{3,}", pattern):
        return True
    stack: list[list[bool]] = []
    in_cls = False
    i, n = 0, len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "[" and not in_cls:
            in_cls = True
        elif ch == "]" and in_cls:
            in_cls = False
        elif not in_cls:
            if ch == "(":
                stack.append([False, False])
            elif ch == "|" and stack:
                stack[-1][1] = True
            elif ch == ")" and stack:
                has_q, has_alt = stack.pop()
                j = i + 1
                is_q = j < n and (
                    pattern[j] in ("+", "*")
                    or (pattern[j] == "{" and bool(re.match(r"\{\d+(?:,\d*)?\}", pattern[j:])))
                )
                if is_q and (has_q or has_alt):
                    return True
                if stack:
                    if has_q or is_q:
                        stack[-1][0] = True
                    if has_alt:
                        stack[-1][1] = True
            elif ch in ("+", "*") and stack:
                stack[-1][0] = True
            elif ch == "{" and stack and re.match(r"\{\d+(?:,\d*)?\}", pattern[i:]):
                stack[-1][0] = True
        i += 1
    return False


def _esc_dsv_rx(val: str) -> str:
    return " ".join(str(val or "").replace("\r", " ").replace("\n", " ").split()).replace(
        "\\", "\\\\"
    ).replace("|", r"\|")


def _strip_trailing_odd_backslashes(text: str) -> str:
    n_bs = len(text) - len(text.rstrip("\\"))
    return text[:-1] if n_bs % 2 == 1 else text


def _format_rx_rows(
    rows: list[tuple[str, str, str]], url: str, label: str, max_bytes: int | None = None
) -> str:
    deduped: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()
    for kind, val, ctx in rows:
        nv = " ".join(val.split())[:240]
        if not nv or (kind.lower(), nv.lower()) in seen:
            continue
        seen.add((kind.lower(), nv.lower()))
        deduped.append((kind, nv, ctx[:120]))
        if len(deduped) >= _MAX_REGEX_MATCHES:
            break
    if not deduped:
        return ""
    eff_max = max_bytes if max_bytes is not None else 10_000
    hdr_probe = (
        f"# Source: {url}\n"
        f"## Extracted ({len(deduped)} of {len(deduped)} matches for `{label}`)\n"
        "#schema:kind|value|context"
    )
    used = len(hdr_probe.encode("utf-8"))
    lines: list[str] = []
    for kind, val, ctx in deduped:
        ln = f"{_esc_dsv_rx(kind)}|{_esc_dsv_rx(val)}|{_esc_dsv_rx(ctx)}"
        rb = len(ln.encode("utf-8")) + 1
        if used + rb > eff_max:
            if not lines:
                avail = max(0, eff_max - used - 1)
                if avail > 0:
                    cut = ln.encode("utf-8")[:avail].decode("utf-8", errors="ignore")
                    trimmed = _strip_trailing_odd_backslashes(cut)
                    if trimmed:
                        lines.append(trimmed)
            break
        lines.append(ln)
        used += rb
    if not lines:
        return f"# Source: {url}\n## Extracted (0 of {len(deduped)} shown; budget too small)"
    cnt = f"{len(lines)}" if len(lines) == len(deduped) else f"{len(lines)} of {len(deduped)}"
    return (
        f"# Source: {url}\n## Extracted ({cnt} matches for `{label}`)\n"
        "#schema:kind|value|context\n" + "\n".join(lines)
    )


def _extract_regex_from_html(
    html_text: str,
    url: str,
    regex_specs: list[tuple[str, str]],
    label: str,
    max_bytes: int | None = None,
) -> str:
    if not html_text:
        return f"ERROR: No HTML snapshot cached for '{url}' to run regex '{label}'."
    try:
        from lxml import html as lxml_html
        tree = lxml_html.fromstring(html_text)
    except Exception as exc:
        return f"ERROR: Failed to parse HTML for '{url}': {exc}"
    compiled: list[re.Pattern[str]] = []
    for flags, pat in regex_specs:
        if len(pat) > _MAX_REGEX_LEN or _is_unsafe_regex(pat):
            return f"ERROR: Unsafe or oversized regex in '{label}'."
        re_flags = 0 if flags else re.IGNORECASE
        if "i" in flags:
            re_flags |= re.IGNORECASE
        if "m" in flags:
            re_flags |= re.MULTILINE
        try:
            compiled.append(re.compile(pat, re_flags))
        except re.error as exc:
            return f"ERROR: Invalid regex '{pat}': {exc}"

    rows: list[tuple[str, str, str]] = []
    for elem in tree.xpath("//*[@href or @content or @aria-label or @title]"):
        for attr in ("href", "content", "aria-label", "title"):
            val = elem.get(attr)
            if not val:
                continue
            dec = unquote(val) if attr == "href" else val
            low_d = dec.lstrip().lower()
            kind = "attr:mailto" if low_d.startswith("mailto:") else (
                "attr:tel" if low_d.startswith("tel:") else f"attr:{attr}"
            )
            lbl = " ".join((elem.text_content() or "").split())[:90]
            for rx in compiled:
                for m in rx.finditer(dec):
                    rows.append((kind, m.group(0).strip(), lbl or dec[:90]))
    script_nodes = tree.xpath(
        "//script[contains(translate(@type,'ABCDEFGHIJKLMNOPQRSTUVWXYZ',"
        "'abcdefghijklmnopqrstuvwxyz'),'application/ld+json') or @id='__NEXT_DATA__']"
    )
    for node in script_nodes:
        raw = (node.text or node.text_content() or "").strip()
        for rx in compiled:
            for m in rx.finditer(raw):
                rows.append(("jsonld", m.group(0).strip(), raw[max(0, m.start() - 25):m.end() + 35]))
    # Remove scripts before body text scan to avoid duplicate jsonld/text hits.
    for sc in tree.xpath("//script"):
        _remove_preserving_tail(sc)
    for node in tree.xpath("//title | //body"):
        for raw_ln in (node.text_content() or "").splitlines():
            ln = " ".join(raw_ln.split())
            if not ln:
                continue
            for rx in compiled:
                for m in rx.finditer(ln):
                    rows.append(("text", m.group(0).strip(), ln[:100]))
    out = _format_rx_rows(rows, url, label, max_bytes=max_bytes)
    return out or f"# Source: {url}\n## Extracted (0 matches for `{label}`)"


def _auto_escalate_terms_from_html(
    html_text: str, url: str, query: str, max_bytes: int | None = None
) -> str:
    """Tiny 0-hit fallback: scan href/meta/JSON-LD/footer/nav/hydration for plain query terms."""
    terms = [t for t in re.split(r"\W+", query.lower()) if len(t) >= 2 and t not in _STOPWORDS]
    if not html_text or not terms:
        return ""
    try:
        from lxml import html as lxml_html
        tree = lxml_html.fromstring(html_text)
    except Exception:
        return ""
    rows: list[tuple[str, str, str]] = []
    for elem in tree.xpath("//*[@href or @content or @aria-label or @title]"):
        for attr in ("href", "content", "aria-label", "title"):
            val = elem.get(attr)
            if not val:
                continue
            dec = unquote(val) if attr == "href" else val
            if any(t in dec.lower() for t in terms):
                lbl = " ".join((elem.text_content() or "").split())[:60]
                rows.append((f"attr:{attr}", dec[:160], lbl))
    for node in tree.xpath(
        "//footer | //header | //address | //nav | "
        "//script[contains(translate(@type,'ABCDEFGHIJKLMNOPQRSTUVWXYZ',"
        "'abcdefghijklmnopqrstuvwxyz'),'application/ld+json') or @id='__NEXT_DATA__']"
    ):
        for raw_ln in (node.text_content() or "").splitlines():
            ln = " ".join(raw_ln.split())
            if ln and any(t in ln.lower() for t in terms):
                rows.append(("dom", ln[:180], ""))
    return _format_rx_rows(rows, url, f"auto-escalation: {query}", max_bytes=max_bytes)


def _load_html_snapshot(conn: sqlite3.Connection | None, norm_url: str) -> tuple[str, float]:
    """Load decompressed sanitized HTML snapshot and expires_at from html_cache."""
    if conn is None or not norm_url:
        return "", 0.0
    row = None
    with evidence_cache.DB_LOCK, contextlib.suppress(Exception):
        cur = conn.execute(
            "SELECT sanitized_html, expires_at FROM html_cache WHERE norm_url = ?",
            (norm_url,),
        )
        row = cur.fetchone()
    if row is None or not row[0]:
        return "", 0.0
    return _load_html_blob(row[0]), float(row[1] or 0.0)


def _save_html_snapshot(
    conn: sqlite3.Connection | None,
    norm_url: str,
    html_text: str,
    now: float,
    expires_at: float,
    allow_store: bool,
) -> None:
    if not allow_store or conn is None or not norm_url or not html_text:
        return
    blob = _sanitize_html_blob(html_text)
    if not blob:
        return
    with evidence_cache.DB_LOCK, contextlib.suppress(Exception):
        conn.execute(
            "INSERT OR REPLACE INTO html_cache "
            "(norm_url, sanitized_html, fetched_at, expires_at) VALUES (?, ?, ?, ?)",
            (norm_url, blob, now, expires_at),
        )
        conn.commit()


def _fetch_url_as_markdown_uncached(
    url: str,
    filter_query: str | None = None,
    include_code: bool = False,
    max_blocks: int = 40,
    max_headings: int = 25,
    max_bytes: int | None = None,
    raw: bool = False,
) -> str:
    try:
        _assert_safe_url(url)
    except ValueError as exc:
        return f"ERROR: Blocked unsafe URL '{url}': {exc}"
    norm_url = _normalize_cache_url(url)
    batch_neg = evidence_cache.get_batch_neg_error(norm_url, bool(include_code))
    if batch_neg is not None:
        return batch_neg
    code_int = int(bool(include_code))
    now = time.time()
    host = (urlparse(url).hostname or "").lower()
    url_ttl = (
        7 * 86400.0
        if any(host == d or host.endswith("." + d) for d in _IMMUTABLE_STD_DOMAINS) or "/TR/" in url
        else 24 * 3600.0
    )
    conn = _get_sqlite_conn()
    cached_row: tuple[Any, ...] | None = None
    if conn is not None and norm_url:
        with evidence_cache.DB_LOCK, contextlib.suppress(Exception):
            cur = conn.execute(
                "SELECT markdown_body, etag, last_modified, fetched_at, expires_at "
                "FROM http_cache WHERE norm_url = ? AND include_code = ?",
                (norm_url, code_int),
            )
            cached_row = cur.fetchone()

    if filter_query and not raw and filter_query.lstrip().lower().startswith(("re:", "regex:")):
        if _parse_regex_queries(filter_query) is None:
            return f"ERROR: Invalid regex syntax in '{filter_query}'."
    parsed_regexes = _parse_regex_queries(filter_query) if not raw else None
    cached_html, cached_html_exp = _load_html_snapshot(conn, norm_url)
    with evidence_cache.CACHE_LOCK:
        skip_mem_flag = (norm_url, code_int) in _SKIP_MEM_CACHE
    if (
        parsed_regexes
        and cached_html
        and not skip_mem_flag
        and now <= cached_html_exp
        and (cached_row is None or not cached_row[0] or not _is_paywall_or_stub_text(str(cached_row[0])))
    ):
        rx_out = _extract_regex_from_html(
            cached_html, url, parsed_regexes, filter_query or "", max_bytes=max_bytes
        )
        return _screen_live_markdown(rx_out)

    def _finalize_body(
        raw_body: str, html_snap: str = "", allow_stale_html: bool = False
    ) -> str:
        if raw:
            return raw_body
        fresh_cached_html = (
            cached_html
            if cached_html and (allow_stale_html or now <= cached_html_exp)
            else ""
        )
        active_html = html_snap or fresh_cached_html
        if parsed_regexes:
            if not active_html:
                return f"ERROR: No fresh HTML snapshot available for '{url}' to run regex '{filter_query}'."
            rx_out = _extract_regex_from_html(
                active_html, url, parsed_regexes, filter_query or "", max_bytes=max_bytes
            )
            return _screen_live_markdown(rx_out)
        body_out = raw_body
        active_fq = filter_query
        if (
            not active_fq
            and max_bytes is not None
            and len(body_out.encode("utf-8")) > max_bytes
        ):
            path_words = [
                w.lower()
                for w in re.split(r"\W+", urlparse(url).path)
                if len(w) >= 3 and not w.isdigit() and w.lower() not in _STOPWORDS and w.lower() not in ("html", "htm", "php", "pdf", "docs", "articles")
            ]
            active_fq = " ".join(path_words[:6]) if path_words else "overview specification"
        hdr = evidence_cache.source_header(url, max_bytes)
        content_budget = max_bytes
        cand_reserve = 450 if active_fq and (max_bytes is None or max_bytes >= 750) else 0
        if max_bytes is not None:
            content_budget = max(250, max_bytes - len(hdr.encode("utf-8")) - cand_reserve - 4)
        if active_fq:
            body_out = _apply_content_filter(
                body_out,
                url,
                active_fq,
                max_blocks=max_blocks,
                max_headings=max_headings,
                max_bytes=content_budget,
                skip_site_fallback=bool(active_html),
            )
            if active_html and "(0 direct matches on page; escalating)" in body_out:
                esc_out = _auto_escalate_terms_from_html(
                    active_html, url, active_fq, max_bytes=content_budget
                )
                if esc_out:
                    return _screen_live_markdown(esc_out)
                body_out = _apply_content_filter(
                    raw_body,
                    url,
                    active_fq,
                    max_blocks=max_blocks,
                    max_headings=max_headings,
                    max_bytes=content_budget,
                    skip_site_fallback=False,
                )
        cand_footer = (
            evidence_cache.build_quote_footer(raw_body, active_fq, visible_text=body_out, budget=max_bytes)
            if active_fq
            else ""
        )
        out = f"{hdr}\n\n{body_out}"
        if cand_footer:
            if max_bytes is not None and len(f"{out}\n\n{cand_footer}".encode("utf-8")) > max_bytes:
                room = max(200, max_bytes - len(hdr.encode("utf-8")) - len(cand_footer.encode("utf-8")) - 4)
                body_out = _trim_blocks(body_out, room)
                out = f"{hdr}\n\n{body_out}"
            out = f"{out}\n\n{cand_footer}"
        return _screen_live_markdown(out)

    if cached_row is not None and cached_row[0] and now <= float(cached_row[4] or 0):
        if _is_paywall_or_stub_text(str(cached_row[0])):
            return f"ERROR: Paywall or gated toolbar stub at '{url}' — try open primary counterpart."
        return _finalize_body(str(cached_row[0]))

    cond_headers: dict[str, str] = {}
    if cached_row is not None and cached_row[0]:
        if cached_row[1]:
            cond_headers["If-None-Match"] = str(cached_row[1])
        if cached_row[2]:
            cond_headers["If-Modified-Since"] = str(cached_row[2])

    try:
        if cond_headers:
            try:
                response = _http_get(url, extra_headers=cond_headers)
            except TypeError:
                response = _http_get(url)
        else:
            response = _http_get(url)
    except Exception as exc:
        return f"ERROR: Failed to fetch URL '{url}': {type(exc).__name__}: {exc}"

    allow_store, next_expires = _parse_cache_control(
        getattr(response, "headers", None), now, url_ttl
    )

    def _delete_html_snapshot() -> None:
        if conn is not None and norm_url:
            with evidence_cache.DB_LOCK, contextlib.suppress(Exception):
                conn.execute("DELETE FROM html_cache WHERE norm_url = ?", (norm_url,))
                conn.commit()

    if not allow_store:
        _delete_html_snapshot()
        cached_html = ""
    if getattr(response, "status_code", 200) == 304 and cached_row is not None and cached_row[0]:
        if _is_paywall_or_stub_text(str(cached_row[0])):
            _delete_html_snapshot()
            return f"ERROR: Paywall or gated toolbar stub at '{url}' — try open primary counterpart."
        if conn is not None and norm_url and allow_store:
            with evidence_cache.DB_LOCK, contextlib.suppress(Exception):
                conn.execute(
                    "UPDATE http_cache SET fetched_at = ?, expires_at = ? "
                    "WHERE norm_url = ? AND include_code = ?",
                    (now, next_expires, norm_url, code_int),
                )
                conn.execute(
                    "UPDATE html_cache SET fetched_at = ?, expires_at = ? "
                    "WHERE norm_url = ?",
                    (now, next_expires, norm_url),
                )
                conn.commit()
        with evidence_cache.CACHE_LOCK:
            if not allow_store or next_expires <= now:
                _SKIP_MEM_CACHE.add((norm_url, code_int))
            else:
                _SKIP_MEM_CACHE.discard((norm_url, code_int))
        return _finalize_body(str(cached_row[0]), allow_stale_html=allow_store)

    def _save_to_sqlite(raw_md: str) -> None:
        with evidence_cache.CACHE_LOCK:
            if not allow_store or next_expires <= now:
                _SKIP_MEM_CACHE.add((norm_url, code_int))
            else:
                _SKIP_MEM_CACHE.discard((norm_url, code_int))
        if not allow_store:
            _delete_html_snapshot()
            return
        if conn is None or not norm_url or not raw_md or raw_md.startswith("ERROR:"):
            return
        etag_val = str(response.headers.get("etag", "") or "")
        lm_val = str(response.headers.get("last-modified", "") or "")
        with evidence_cache.DB_LOCK, contextlib.suppress(Exception):
            conn.execute(
                "INSERT OR REPLACE INTO http_cache "
                "(norm_url, include_code, markdown_body, etag, last_modified, fetched_at, expires_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (norm_url, code_int, raw_md, etag_val, lm_val, now, next_expires),
            )
            conn.commit()

    with evidence_cache.stdout_guard():
        final_url = str(getattr(response, "url", url))
        content_type = response.headers.get("content-type", "")
        is_html_like = (
            "html" in content_type.lower() or not content_type
        ) and not _is_pdf(url, content_type, response.content or b"")

        if response.status_code >= 400 or (
            is_html_like
            and _is_antibot_or_error_page(
                response.status_code, response.text, final_url
            )
        ):
            if response.status_code in (404, 410):
                err_msg = f"ERROR: HTTP {response.status_code} Not Found when fetching URL '{url}'."
                evidence_cache.set_batch_neg_error(norm_url, bool(include_code), err_msg)
                return err_msg
            return (
                f"ERROR: HTTP {response.status_code} (blocked, CAPTCHA, or anti-bot challenge gate) "
                f"when fetching URL '{url}' — cannot bypass; open manually or use an open primary source."
            )

        raw_bytes = response.content

        if not raw_bytes:
            return f"ERROR: Empty response body from URL '{url}'."

        if _is_pdf(url, content_type, raw_bytes):
            try:
                md_text = evidence_cache.extract_pdf_markdown_isolated(raw_bytes)
            except Exception as exc:
                return f"ERROR: Failed to parse PDF from '{url}': {exc}"

            if not md_text or not md_text.strip():
                return f"ERROR: PDF at '{url}' contained no extractable text."
            body_out = _clean_plain_text_body(
                md_text, include_code=include_code
            )
            if not body_out:
                body_out = md_text.strip()
            if _is_paywall_or_stub_text(body_out):
                _delete_html_snapshot()
                return f"ERROR: Paywall or gated toolbar stub at '{url}' — try open primary counterpart."
            _delete_html_snapshot()
            _save_to_sqlite(body_out)
            return _finalize_body(body_out)

        lowered_ct = content_type.lower()
        if any(
            token in lowered_ct
            for token in ("text/plain", "text/markdown", "application/json")
        ):
            body_out = _clean_plain_text_body(
                response.text, include_code=include_code
            )
            if not body_out:
                body_out = response.text
            if _is_paywall_or_stub_text(body_out):
                _delete_html_snapshot()
                return f"ERROR: Paywall or gated toolbar stub at '{url}' — try open primary counterpart."
            _delete_html_snapshot()
            _save_to_sqlite(body_out)
            return _finalize_body(body_out)

        raw_html = response.text
        raw_html_len = len(raw_html)
        md_body = _html_to_markdown(
            raw_html,
            url,
            filter_query=filter_query,
            include_code=include_code,
        )
        if md_body and _is_paywall_or_stub_text(md_body, raw_len=raw_html_len):
            _delete_html_snapshot()
            return f"ERROR: Paywall or gated toolbar stub at '{url}' — try open primary counterpart."
        if not md_body:
            try:
                rendered_html = _fetch_html_via_browser(url)
            except ValueError as exc:
                return f"ERROR: Blocked unsafe URL '{url}': {exc}"
            if rendered_html and not _is_antibot_or_error_page(
                200, rendered_html, url
            ):
                raw_html = rendered_html
                raw_html_len = len(rendered_html)
                md_body = _html_to_markdown(
                    rendered_html,
                    url,
                    filter_query=filter_query,
                    include_code=include_code,
                )

        if md_body and _is_paywall_or_stub_text(md_body, raw_len=raw_html_len):
            _delete_html_snapshot()
            return f"ERROR: Paywall or gated toolbar stub at '{url}' — try open primary counterpart."
        san_html = ""
        if raw_html and not _is_antibot_or_error_page(200, raw_html, final_url):
            san_blob = _sanitize_html_blob(raw_html)
            san_html = _load_html_blob(san_blob)
            if allow_store and san_blob and conn is not None and norm_url and md_body:
                with evidence_cache.DB_LOCK, contextlib.suppress(Exception):
                    conn.execute(
                        "INSERT OR REPLACE INTO html_cache "
                        "(norm_url, sanitized_html, fetched_at, expires_at) VALUES (?, ?, ?, ?)",
                        (norm_url, san_blob, now, next_expires),
                    )
                    conn.commit()
        if parsed_regexes and raw_html and not _is_antibot_or_error_page(200, raw_html, final_url):
            rx_out = _extract_regex_from_html(
                san_html, url, parsed_regexes, filter_query or "", max_bytes=max_bytes
            )
            if md_body:
                _save_to_sqlite(md_body)
            return _screen_live_markdown(rx_out)

        if not md_body:
            return (
                f"ERROR: Could not extract readable content from '{url}' "
                "(page may require JavaScript or have no main article text)."
            )
        _save_to_sqlite(md_body)
        return _finalize_body(md_body, html_snap=san_html)


def _fetch_url_as_markdown(
    url: str,
    filter_query: str | None = None,
    include_code: bool = False,
    max_blocks: int = 40,
    max_headings: int = 25,
    max_bytes: int | None = None,
) -> str:
    try:
        _assert_safe_url(url)
    except ValueError as exc:
        return f"ERROR: Blocked unsafe URL '{url}': {exc}"
    norm = _normalize_cache_url(url)
    code_int = int(bool(include_code))
    cache_key = (
        norm,
        _normalize_filter_key(filter_query),
        bool(include_code),
    )
    with evidence_cache.CACHE_LOCK:
        skip_mem = (norm, code_int) in _SKIP_MEM_CACHE
        cached = None if skip_mem else _URL_CACHE.get(cache_key)
    if cached is not None and (
        max_bytes is None or len(cached.encode("utf-8")) <= max_bytes
    ):
        return cached
    result = _fetch_url_as_markdown_uncached(
        url,
        filter_query=filter_query,
        include_code=include_code,
        max_blocks=max_blocks,
        max_headings=max_headings,
        max_bytes=max_bytes,
    )
    if not result.startswith("ERROR:"):
        with evidence_cache.CACHE_LOCK:
            if (norm, code_int) not in _SKIP_MEM_CACHE:
                if len(_URL_CACHE) >= _MAX_CACHE_ENTRIES:
                    _URL_CACHE.pop(next(iter(_URL_CACHE)))
                _URL_CACHE[cache_key] = result
    return result


def _search_ddg_html_tier(
    query: str, max_results: int = 10
) -> list[dict[str, Any]]:
    """Last-resort tier: DuckDuckGo html endpoint; raises on HTTP errors and anti-bot challenges."""
    resp = _http_post(DDG_HTML_URL, data={"q": query})
    if resp.status_code >= 400 or _is_ddg_anomaly(resp.status_code, resp.text):
        raise RuntimeError(
            f"HTTP {resp.status_code} (anti-bot challenge or error)"
        )
    return _parse_ddg_html(resp.text, max_results=max_results)


def _search_duckduckgo(query: str, max_results: int = 10) -> str:
    norm_query = " ".join(query.split())
    with evidence_cache.CACHE_LOCK:
        cached = _SEARCH_CACHE.get(norm_query)
    conn = _get_sqlite_conn()
    now = time.time()
    if cached is None and conn is not None and norm_query:
        with evidence_cache.DB_LOCK, contextlib.suppress(Exception):
            cur = conn.execute(
                "SELECT output, expires_at FROM search_cache WHERE norm_query = ?",
                (norm_query,),
            )
            row = cur.fetchone()
            if row and row[0] and now <= float(row[1] or 0):
                cached = str(row[0])
                with evidence_cache.CACHE_LOCK:
                    _SEARCH_CACHE[norm_query] = cached
    if cached is not None:
        if max_results < 10 and cached.startswith("# DuckDuckGo Search Results for:"):
            c_lines = cached.splitlines()
            if len(c_lines) > 2 + max_results:
                return "\n".join(c_lines[: 2 + max_results])
        return cached

    results: list[dict[str, Any]] = []
    tier_errors: list[str] = []
    # ddgs is primary; Bing HTML is the browserless fallback; DDG html is the last resort
    # (it is the slowest tier when the DDG web IP is unreachable from the host network).
    for tier_name, tier_fn in (
        ("ddgs", _search_ddgs_fallback),
        ("bing", _search_bing_fallback),
        ("ddg-html", _search_ddg_html_tier),
    ):
        if results:
            break
        try:
            raw_items = [
                item
                for item in tier_fn(query, max_results=10)
                if not _is_ad_url(item.get("href", ""))
            ]
            results = _filter_decoy_search_results(query, raw_items)[:10]
        except Exception as exc:
            tier_errors.append(f"{tier_name}: {exc}")

    if not results and tier_errors:
        return (
            f"ERROR: search failed on every tier for '{query}': "
            f"{'; '.join(tier_errors)}"
        )

    if not results:
        return f"No DuckDuckGo results found for query: '{query}'."

    lines = [
        f"# DuckDuckGo Search Results for: `{query}`",
        "#schema:idx|title|url|snippet",
    ]
    for idx, item in enumerate(results, start=1):
        title = _escape_dsv_field(
            _clean_ddgs_snippet(item.get("title") or "Untitled", max_bytes=160)
        )
        href = _escape_dsv_field(
            _clean_tracking_url(item.get("href") or ""), is_url=True
        )
        body = _escape_dsv_field(
            _clean_ddgs_snippet(item.get("body") or "", max_bytes=380)
        )
        lines.append(f"{idx}|{title}|{href}|{body}")
    output = "\n".join(lines).strip()
    q_terms = _query_terms(query)
    max_overlap = max((_item_term_hits(it, q_terms) for it in results), default=0) if q_terms else 0
    should_persist = not (len(q_terms) >= 4 and max_overlap < 2)
    with evidence_cache.CACHE_LOCK:
        if len(_SEARCH_CACHE) >= _MAX_CACHE_ENTRIES:
            _SEARCH_CACHE.pop(next(iter(_SEARCH_CACHE)))
        _SEARCH_CACHE[norm_query] = output
    if should_persist and conn is not None and norm_query:
        with evidence_cache.DB_LOCK, contextlib.suppress(Exception):
            conn.execute(
                "INSERT OR REPLACE INTO search_cache (norm_query, output, fetched_at, expires_at) "
                "VALUES (?, ?, ?, ?)",
                (norm_query, output, now, now + 12 * 3600.0),
            )
            conn.commit()
    if max_results < 10 and len(lines) > 2 + max_results:
        return "\n".join(lines[: 2 + max_results])
    return output


_UNESCAPED_PIPE_RE = re.compile(r"(?<!\\)\|")


def _deduplicate_ddg_batch_output(
    ddg_output: str, seen_urls: set[str], max_bytes: int | None = None
) -> str:
    """Remove duplicate batch URLs and fit max_bytes."""
    ddg_prefix = ""
    work = ddg_output
    marker = "\n# DuckDuckGo Search Results for:"
    if not work.startswith("# DuckDuckGo Search Results for:") and marker in work:
        pre, _, rest = work.partition(marker)
        ddg_prefix = pre + "\n"
        work = "# DuckDuckGo Search Results for:" + rest
    if not work.startswith("# DuckDuckGo Search Results for:"):
        return ddg_output
    top_part, sep_part, tail_part = work.partition("\n\n# Source: ")
    lines = top_part.splitlines()
    if len(lines) < 3 or lines[1] != "#schema:idx|title|url|snippet":
        return ddg_output
    header_lines = lines[:2]
    kept_rows: list[str] = []
    for line in lines[2:]:
        parts = _UNESCAPED_PIPE_RE.split(line, maxsplit=3)
        if len(parts) < 4:
            kept_rows.append(line)
            continue
        _, title, url_field, snippet = parts
        norm_url = _normalize_cache_url(url_field)
        if norm_url and norm_url in seen_urls:
            continue
        if norm_url:
            seen_urls.add(norm_url)
        row_str = f"{len(kept_rows) + 1}|{title}|{url_field}|{snippet}"
        if max_bytes is not None and kept_rows:
            trial = ddg_prefix + "\n".join(header_lines + kept_rows + [row_str]) + (sep_part + tail_part if sep_part else "")
            if len(trial.encode("utf-8")) > max_bytes:
                break
        kept_rows.append(row_str)
    if not kept_rows:
        return ddg_prefix + "\n".join(header_lines) + (sep_part + tail_part if sep_part else "")
    return ddg_prefix + "\n".join(header_lines + kept_rows) + (sep_part + tail_part if sep_part else "")


OUTLINE_MAX_BYTES = 1200
SECTION_MAX_BYTES = 3000
_PAGE_IDS: dict[str, int] = {}
_ID_TO_URL: dict[str, str] = {}
_RESULT_IDS: dict[str, str] = {}
_RAW_MD_CACHE: dict[tuple[str, bool], str] = {}


def _outline_enabled(outline: bool = True) -> bool:
    # Plan C switch: outline=False or WEB_SEARCH_OUTLINE=0 restores the legacy full fetch.
    env = os.environ.get("WEB_SEARCH_OUTLINE", "1").strip().lower()
    return bool(outline) and env not in ("0", "false", "no", "off")


def _page_id(url: str) -> str:
    norm = _normalize_cache_url(url) or url
    if norm not in _PAGE_IDS:
        _PAGE_IDS[norm] = len(_PAGE_IDS) + 1
        _ID_TO_URL[f"u{_PAGE_IDS[norm]}"] = url
    return f"u{_PAGE_IDS[norm]}"


def _register_result_ids(ddg_out: str, *, clear: bool = False) -> None:
    # Result row idx n becomes id rn (valid until the next search).
    if clear:
        _RESULT_IDS.clear()
    marker = "# DuckDuckGo Search Results for:"
    idx_m = ddg_out.find(marker)
    if idx_m == -1:
        return
    table_part = ddg_out[idx_m:].partition("\n\n# Source:")[0]
    for line in table_part.splitlines()[2:]:
        parts = _UNESCAPED_PIPE_RE.split(line, maxsplit=3)
        if len(parts) == 4 and parts[0].strip().isdigit() and parts[2].startswith("http"):
            _RESULT_IDS[f"r{parts[0].strip()}"] = parts[2]


def _pieces(text: str, limit: int) -> list[str]:
    # Split text into pieces <= limit bytes on line boundaries (hard-wrap very long lines).
    if len(text.encode("utf-8")) <= limit:
        return [text]
    out: list[str] = []
    cur = ""
    for line in text.splitlines():
        while len(line.encode("utf-8")) > limit:
            step = max(1, limit // 4)
            if cur:
                out.append(cur)
                cur = ""
            out.append(line[:step])
            line = line[step:]
        trial = f"{cur}\n{line}" if cur else line
        if len(trial.encode("utf-8")) > limit and cur:
            out.append(cur)
            cur = line
        else:
            cur = trial
    if cur:
        out.append(cur)
    return out


def _split_sections(body: str) -> list[tuple[str, str]]:
    # Split Markdown into (heading, text) sections, each <= SECTION_MAX_BYTES, on complete blocks.
    raw: list[tuple[str, str]] = []
    cur_h, cur, fenced = "(intro)", [], False
    h_re = re.compile(r"^#{1,6}\s+(.+?)\s*$")

    def _flush() -> None:
        text = "\n".join(cur).strip()
        if text and any(ln.strip() and not h_re.match(ln) for ln in cur):
            raw.append((cur_h, text))

    for line in body.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        m = None if fenced or line.startswith("#schema:") else h_re.match(line)
        if m:
            _flush()
            clean = re.sub(r"\[(?:#|¶|permalink)\]\([^)]*\)", "", m.group(1)).strip()
            cur_h = re.sub(r"\s*[#¶]+\s*$", "", clean).strip() or "(untitled)"
            cur = [line]
        else:
            cur.append(line)
    _flush()

    def _label(heading: str, chunk: str, part: int) -> str:
        if heading == "(intro)":
            return re.sub(r"[\s|#*]+", " ", chunk).strip()[:50]
        return heading if part == 1 else f"{heading} (part {part})"

    out: list[tuple[str, str]] = []
    for heading, text in raw:
        if len(text.encode("utf-8")) <= SECTION_MAX_BYTES:
            out.append((_label(heading, text, 1), text))
            continue
        chunk, part = "", 1
        for para in re.split(r"\n\s*\n", text):
            for piece in _pieces(para, SECTION_MAX_BYTES):
                trial = f"{chunk}\n\n{piece}" if chunk else piece
                if chunk and len(trial.encode("utf-8")) > SECTION_MAX_BYTES:
                    out.append((_label(heading, chunk, part), chunk))
                    part += 1
                    chunk = piece
                else:
                    chunk = trial
        if chunk:
            out.append((_label(heading, chunk, part), chunk))
    return out


def _get_raw_markdown(url: str, include_code: bool = False) -> str:
    # Full extracted Markdown of a URL (memory + SQLite/ETag cache; no refetch for a 2nd section).
    norm = _normalize_cache_url(url)
    code_int = int(bool(include_code))
    key = (norm, bool(include_code))
    with evidence_cache.CACHE_LOCK:
        hit = None if (norm, code_int) in _SKIP_MEM_CACHE else _RAW_MD_CACHE.get(key)
    if hit is not None:
        return hit
    res = _fetch_url_as_markdown_uncached(url, include_code=include_code, raw=True)
    if not res.startswith("ERROR:") and len(res.encode("utf-8")) <= 512_000:
        with evidence_cache.CACHE_LOCK:
            if (norm, code_int) not in _SKIP_MEM_CACHE:
                if len(_RAW_MD_CACHE) >= 16:
                    _RAW_MD_CACHE.pop(next(iter(_RAW_MD_CACHE)))
                _RAW_MD_CACHE[key] = res
    return res


def _build_outline(url: str, body: str, cap: int = OUTLINE_MAX_BYTES) -> str:
    # Outline <= cap bytes: source header plus one 'uN#k | heading | ~B' line per section.
    secs = _split_sections(body)
    pid = _page_id(url)
    shown_url = url if len(url) <= 160 else url[:157] + "..."
    head = (
        f"# Source: {shown_url}\n"
        f"#outline {pid} | {len(secs)} sections | ~{len(body.encode('utf-8'))} B"
        f' | section="{pid}#k" | k|heading|B'
    )
    lines = [head]
    used = len(head.encode("utf-8"))
    for i, (heading, text) in enumerate(secs, start=1):
        row = f"{i}|{heading[:60]}|{len(text.encode('utf-8'))}"
        tail = f"\n... +{len(secs) - i} more ({i + 1}..{len(secs)})"
        if used + 1 + len(row.encode("utf-8")) + len(tail.encode("utf-8")) > cap and i < len(secs):
            lines.append(tail.strip("\n"))
            break
        if used + 1 + len(row.encode("utf-8")) > cap:
            break
        lines.append(row)
        used += 1 + len(row.encode("utf-8"))
    return "\n".join(lines)


def _loss_guard(returned: str, source: str) -> list[str]:
    # Numbers/dates present in the returned section but absent from its source section.
    src = set(re.compile(r"\d[\d.,:/\-]*\d|\d").findall(source))
    return sorted(set(re.compile(r"\d[\d.,:/\-]*\d|\d").findall(returned)) - src)


def _trim_blocks(text: str, cap: int) -> str:
    if len(text.encode("utf-8")) <= cap:
        return text
    kept: list[str] = []
    for blk in re.split(r"\n\s*\n", text):
        trial = "\n\n".join(kept + [blk])
        if len(trial.encode("utf-8")) > cap:
            break
        kept.append(blk)
    if kept:
        return "\n\n".join(kept)
    return _pieces(text, cap)[0]


def _fetch_section(
    url: str, idx: int, include_code: bool = False, max_bytes: int | None = None
) -> str:
    body = _get_raw_markdown(url, include_code)
    if body.startswith("ERROR:"):
        return body
    secs = _split_sections(body)
    pid = _page_id(url)
    if not 1 <= idx <= len(secs):
        return f"ERROR: section {pid}#{idx} out of range (1..{len(secs)}) for '{url}'."
    heading, src = secs[idx - 1]
    if re.match(r"#{1,6}\s", src) and "\n" in src:
        src = src.split("\n", 1)[1].strip()
    cap = min(SECTION_MAX_BYTES, max_bytes) if max_bytes else SECTION_MAX_BYTES
    nxt = f" | next {pid}#{idx + 1}" if idx < len(secs) else ""
    head = f"# Source: {url}\n## Section {pid}#{idx}/{len(secs)}: {heading}{nxt}\n\n"
    room = max(200, cap - len(head.encode("utf-8")))
    text = _trim_blocks(src, room)
    guard_note = ""
    missing = _loss_guard(text, src)
    if missing:
        text = _pieces(src, room)[0]
        guard_note = f"\n\n<!-- loss-guard: dropped unsupported numbers {missing} -->"
    return _screen_live_markdown(f"{head}{text}{guard_note}")


def _fetch_outline(url: str, include_code: bool, max_bytes: int | None) -> str:
    body = _get_raw_markdown(url, include_code)
    if body.startswith("ERROR:"):
        return body
    cap = OUTLINE_MAX_BYTES if not max_bytes else min(OUTLINE_MAX_BYTES, max(300, max_bytes))
    if len(body.encode("utf-8")) <= 8000:
        return _screen_live_markdown(f"# Source: {url}\n\n{body}")
    return _screen_live_markdown(_build_outline(url, body, cap))


def _outline_and_best_section(
    url: str, query: str, include_code: bool, budget: int | None = None
) -> str:
    # Term-dense windows must cover ALL query terms
    # present in the page; legacy filtered output wins when it is <= the new selection.
    body = _get_raw_markdown(url, include_code)
    if body.startswith("ERROR:"):
        return body

    hdr = evidence_cache.source_header(url, budget)
    cand_reserve = 450 if (budget is not None and budget >= 750) else 0
    content_budget = max(250, budget - len(hdr.encode("utf-8")) - cand_reserve - 4) if budget is not None else None

    def legacy() -> str:
        norm = _normalize_cache_url(url)
        code_int = int(bool(include_code))
        ck = (norm, _normalize_filter_key(query), bool(include_code))
        with evidence_cache.CACHE_LOCK:
            skip_mem = (norm, code_int) in _SKIP_MEM_CACHE
            cached = None if skip_mem else _URL_CACHE.get(ck)
        if cached is not None and (budget is None or len(cached.encode("utf-8")) <= budget):
            return cached
        snap = set(_SESSION_SENT_BLOCKS[norm]) if norm in _SESSION_SENT_BLOCKS else None
        cached_h, cached_h_exp = _load_html_snapshot(_get_sqlite_conn(), norm)
        fresh_h = cached_h if cached_h and time.time() <= cached_h_exp else ""
        filtered = _apply_content_filter(
            body,
            url,
            query,
            max_blocks=15 if content_budget else 40,
            max_headings=15 if content_budget else 25,
            max_bytes=content_budget,
            skip_site_fallback=bool(fresh_h),
        )
        if fresh_h and "(0 direct matches on page; escalating)" in filtered:
            esc = _auto_escalate_terms_from_html(fresh_h, url, query, max_bytes=content_budget)
            if esc:
                filtered = esc.split("\n", 1)[1] if esc.startswith("# Source:") and "\n" in esc else esc
            else:
                filtered = _apply_content_filter(
                    body,
                    url,
                    query,
                    max_blocks=15 if content_budget else 40,
                    max_headings=15 if content_budget else 25,
                    max_bytes=content_budget,
                    skip_site_fallback=False,
                )
        if snap is None:
            _SESSION_SENT_BLOCKS.pop(norm, None)
        else:
            _SESSION_SENT_BLOCKS[norm] = snap
        cand_footer = evidence_cache.build_quote_footer(body, query, visible_text=filtered, budget=budget)
        out = f"{hdr}\n\n{filtered}"
        if cand_footer:
            if budget is not None and len(f"{out}\n\n{cand_footer}".encode("utf-8")) > budget:
                filtered = _trim_blocks(filtered, max(200, budget - len(hdr.encode("utf-8")) - len(cand_footer.encode("utf-8")) - 4))
                out = f"{hdr}\n\n{filtered}"
            out = f"{out}\n\n{cand_footer}"
        out = _screen_live_markdown(out)
        with evidence_cache.CACHE_LOCK:
            if (norm, code_int) not in _SKIP_MEM_CACHE:
                if len(_URL_CACHE) >= _MAX_CACHE_ENTRIES:
                    _URL_CACHE.pop(next(iter(_URL_CACHE)))
                _URL_CACHE[ck] = out
        return out

    body_bytes = len(body.encode("utf-8"))
    if body_bytes <= 8000:
        return legacy()
    terms = []
    for tok in re.split(r"\W+", query.lower()):
        if (len(tok) >= 2 or tok.isdigit()) and tok not in _STOPWORDS and tok not in terms:
            terms.append(tok)
    if not terms:
        return legacy()
    raw_lines = body.splitlines()
    txt: list[str] = []
    low_lines: list[str] = []
    line_offsets: list[int] = []
    cur_off = 0
    for s in raw_lines:
        if s.strip():
            txt.append(s)
            ls = s.lower()
            low_lines.append(ls)
            line_offsets.append(cur_off)
            cur_off += len(ls) + 1
    low_body = "\n".join(low_lines)
    n_lines = len(txt)
    hs: dict[int, set[str]] = {}
    counts: dict[int, dict[str, int]] = {}
    df = {tok: 0 for tok in terms}
    import bisect
    for tok in terms:
        pos = low_body.find(tok)
        if pos == -1:
            continue
        is_long = len(tok) >= 4
        rx = None if is_long else re.compile(rf"\b{re.escape(tok)}\b")
        while pos != -1:
            idx = bisect.bisect_right(line_offsets, pos) - 1
            s = low_lines[idx]
            cnt = s.count(tok) if is_long else len(rx.findall(s))  # type: ignore[union-attr]
            if cnt > 0:
                hs.setdefault(idx, set()).add(tok)
                counts.setdefault(idx, {})[tok] = cnt
                df[tok] += 1
            next_start = line_offsets[idx + 1] if idx + 1 < n_lines else len(low_body)
            pos = low_body.find(tok, next_start)
    need = {tok for tok in terms if df[tok]}
    if not need:
        return legacy()
    inv_sqrt_df = {tok: 1.0 / math.sqrt(df[tok]) for tok in need}
    inv_df = {tok: 1.0 / df[tok] for tok in need}
    line_scores = {
        i: sum((1.0 + math.log(n)) * inv_sqrt_df[k] for k, n in c_map.items())
        for i, c_map in counts.items()
    }
    cand_centers: set[int] = set()
    for i in hs:
        for j in range(max(0, i - 2), min(n_lines, i + 3)):
            cand_centers.add(j)
    spans_pool: list[tuple[int, range, set[str], float, float]] = []
    for i in sorted(cand_centers):
        sp = range(max(0, i - 2), min(n_lines, i + 3))
        w: set[str] = set()
        sc = 0.0
        for j in sp:
            if j in hs:
                w |= hs[j]
                sc += line_scores[j]
        if w:
            spans_pool.append((i, sp, w, sum(inv_sqrt_df[k] for k in w), sc))
    if len(spans_pool) > 250:
        by_term: set[int] = set()
        for k in need:
            top_k = sorted((x for x in spans_pool if k in x[2]), key=lambda x: (x[3], x[4], -x[0]), reverse=True)[:40]
            by_term.update(x[0] for x in top_k)
        top_all = sorted(spans_pool, key=lambda x: (x[3], x[4], -x[0]), reverse=True)[:200]
        by_term.update(x[0] for x in top_all)
        spans_pool = [x for x in spans_pool if x[0] in by_term]
    covered: set[str] = set()
    used: set[int] = set()
    spans: list[range] = []
    size = 0
    while need and len(spans) < 14 and not (covered == need and size >= min(6500, len(body) * 2 // 5)):
        best = None
        rem = need - covered
        for _, span, w, w_idf, sp_sc in spans_pool:
            if any(j in used for j in span):
                continue
            g = (
                sum(inv_df[k] for k in rem if k in w),
                w_idf,
                sp_sc,
                -span.start,
            )
            if best is None or g > best[0]:
                best = (g, span, w)
        if best is None or best[0][1] <= 0:
            break
        used |= set(best[1])
        covered |= best[2]
        size += sum(len(txt[j].encode("utf-8")) + 1 for j in best[1])
        spans.append(best[1])
    if covered != need or not spans:
        return legacy()
    spans.sort(key=lambda s: s.start)
    win_body = "\n...\n".join("\n".join(txt[j] for j in s) for s in spans)
    new = (
        f"{hdr}\n#windows {_page_id(url)} | {len(spans)} windows | "
        f"all {len(need)} terms covered | fact missing: url alone = outline, then section=\"uN#k\"\n\n"
        + win_body
    )
    cand_footer = evidence_cache.build_quote_footer(body, query, visible_text=win_body, budget=budget)
    if cand_footer:
        if budget is not None and len(f"{new}\n\n{cand_footer}".encode("utf-8")) > budget:
            new = _trim_blocks(new, max(250, budget - len(cand_footer.encode("utf-8")) - 2))
        new = f"{new}\n\n{cand_footer}"
    new = _screen_live_markdown(new)
    if body_bytes > 40_000 and (budget is None or len(new.encode("utf-8")) <= budget):
        return new
    old = legacy()
    return old if len(old.encode("utf-8")) <= len(new.encode("utf-8")) else new


def _resolve_section_ref(
    section: str, url_hint: str | None
) -> tuple[str | None, int, str]:
    m = re.compile(r"^(?:([ur]\d+)#|#)?(\d+)$", re.IGNORECASE).match(section.strip())
    if not m:
        return None, 0, f"ERROR: invalid section '{section}' (use 'u1#3', 'r2#3' or '#3' with a url)."
    pid = (m.group(1) or "").lower()
    url = url_hint or (_ID_TO_URL.get(pid) if pid.startswith("u") else _RESULT_IDS.get(pid))
    if not url:
        return None, 0, f"ERROR: unknown page id '{pid or section}' (fetch the url or search first)."
    return url, int(m.group(2)), ""


def _execute_single_target(
    raw_item: str,
    filter_query: str | None,
    include_code: bool,
    max_blocks: int = 40,
    max_headings: int = 25,
    max_ddg_results: int = 10,
    auto_open_top: int = 0,
    max_bytes: int | None = None,
    section: str | None = None,
    outline: bool = True,
    _allow_404_recovery: bool = True,
    _register_ids: bool = True,
) -> str:
    effective_auto_open = auto_open_top
    cleaned_raw = raw_item.strip()
    if re.match(r"^(?:file|ftp|gopher|data)://", cleaned_raw, re.IGNORECASE):
        try:
            _assert_safe_url(cleaned_raw.split(None, 1)[0])
        except ValueError as exc:
            return f"ERROR: Blocked unsafe URL '{cleaned_raw}': {exc}"
    outline_on = _outline_enabled(outline)
    bare_ref = re.fullmatch(r"([ur]\d+)#(\d+)", cleaned_raw, re.IGNORECASE)
    if bare_ref:
        section, cleaned_raw = cleaned_raw, bare_ref.group(1)
    alias = re.compile(r"^([ur]\d+)(\s+.*)?$", re.IGNORECASE).match(cleaned_raw)
    if alias:
        alias_id = alias.group(1).lower()
        alias_url = _ID_TO_URL.get(alias_id) if alias_id[0] == "u" else _RESULT_IDS.get(alias_id)
        if alias_url:
            cleaned_raw = alias_url + (alias.group(2) or "")
    open_match = re.match(r"^(?:open:|@open\b)\s*(.+)$", cleaned_raw, re.IGNORECASE)
    if open_match and not _is_url(cleaned_raw):
        cleaned_raw = open_match.group(1).strip()
        effective_auto_open = max(1, effective_auto_open)

    target, active_filter = _split_url_and_filter(cleaned_raw, filter_query)
    if (
        active_filter
        and active_filter.lstrip().lower().startswith(("re:", "regex:"))
        and _parse_regex_queries(active_filter) is None
    ):
        return f"ERROR: Invalid regex syntax in '{active_filter}'."
    if section:
        ref_url, ref_idx, ref_err = _resolve_section_ref(
            section, target if _is_url(target) else None
        )
        if ref_err or ref_url is None:
            return ref_err
        return _fetch_section(ref_url, ref_idx, include_code, max_bytes)
    if _is_url(target):
        is_rx_attempt = bool(
            active_filter and active_filter.lstrip().lower().startswith(("re:", "regex:"))
        )
        if is_rx_attempt:
            res = _fetch_url_as_markdown(
                target,
                filter_query=active_filter,
                include_code=include_code,
                max_blocks=max_blocks,
                max_headings=max_headings,
                max_bytes=max_bytes,
            )
        elif outline_on and not active_filter:
            res = _fetch_outline(target, include_code, max_bytes)
        elif outline_on:
            raw_md = _get_raw_markdown(target, include_code)
            if raw_md.startswith("ERROR:"):
                res = raw_md
            elif len(raw_md.encode("utf-8")) > 8000:
                res = _outline_and_best_section(
                    target, active_filter, include_code, budget=max_bytes
                )
            else:
                res = _fetch_url_as_markdown(
                    target,
                    filter_query=active_filter,
                    include_code=include_code,
                    max_blocks=max_blocks,
                    max_headings=max_headings,
                    max_bytes=max_bytes,
                )
        else:
            res = _fetch_url_as_markdown(
                target,
                filter_query=active_filter,
                include_code=include_code,
                max_blocks=max_blocks,
                max_headings=max_headings,
                max_bytes=max_bytes,
            )

        if _allow_404_recovery and res.startswith(
            ("ERROR: HTTP 404 Not Found", "ERROR: HTTP 410 Not Found")
        ):
            code = "410" if res.startswith("ERROR: HTTP 410") else "404"
            site_q, relaxed_q = evidence_cache.build_404_recovery_query(target)
            if site_q:
                norm_target = _normalize_cache_url(target)

                def _pick_cand(ddg_text: str) -> str | None:
                    if not ddg_text.startswith("# DuckDuckGo Search Results for:"):
                        return None
                    rows: list[dict[str, Any]] = []
                    for ln in ddg_text.splitlines()[2:]:
                        pts = _UNESCAPED_PIPE_RE.split(ln, maxsplit=3)
                        if len(pts) == 4:
                            rows.append({"title": pts[1], "href": pts[2], "body": pts[3]})
                    for cand in _rank_primary_authority_urls(rows):
                        if _normalize_cache_url(cand) != norm_target:
                            return cand
                    return None

                used_q = site_q
                cand_url = _pick_cand(_search_duckduckgo(site_q, max_results=6))
                if cand_url is None and relaxed_q and relaxed_q != site_q:
                    used_q = relaxed_q
                    cand_url = _pick_cand(_search_duckduckgo(relaxed_q, max_results=6))
                if cand_url:
                    rec_out = _execute_single_target(
                        cand_url,
                        active_filter,
                        include_code,
                        max_blocks=max_blocks,
                        max_headings=max_headings,
                        max_ddg_results=max_ddg_results,
                        auto_open_top=0,
                        max_bytes=max_bytes,
                        section=section,
                        outline=outline,
                        _allow_404_recovery=False,
                    )
                    if not rec_out.startswith("ERROR:"):
                        note = (
                            f"# Note: HTTP {code} Not Found at '{target}'; "
                            f"recovered via '{used_q}' -> opened live source '{cand_url}' "
                            f"(cite '{cand_url}', NEVER '{target}')\n\n"
                        )
                        if max_bytes is not None and len((note + rec_out).encode("utf-8")) > max_bytes:
                            rec_out = _trim_blocks(
                                rec_out, max(250, max_bytes - len(note.encode("utf-8")))
                            )
                        return note + rec_out
        return res

    ddg_out = _search_duckduckgo(target, max_results=max_ddg_results)
    if _register_ids and ddg_out.startswith("# DuckDuckGo Search Results for:"):
        _register_result_ids(ddg_out, clear=True)
    known_ev = evidence_cache.find_known_evidence(
        target,
        cache_conn=_get_sqlite_conn(),
        normalize_url_fn=_normalize_cache_url,
    )
    prefix_known = f"{known_ev}\n\n" if known_ev else ""
    if max_bytes is not None and prefix_known and len((prefix_known + ddg_out).encode("utf-8")) > max_bytes:
        avail_k = max(0, max_bytes - len(ddg_out.encode("utf-8")) - 2)
        if avail_k < 180:
            prefix_known = ""
        else:
            known_ev = evidence_cache.find_known_evidence(
                target,
                cache_conn=_get_sqlite_conn(),
                normalize_url_fn=_normalize_cache_url,
                max_bytes=avail_k,
            )
            prefix_known = f"{known_ev}\n\n" if known_ev else ""
    if effective_auto_open <= 0 or not ddg_out.startswith("# DuckDuckGo Search Results for:"):
        return prefix_known + ddg_out

    row_dicts: list[dict[str, Any]] = []
    for line in ddg_out.splitlines()[2:]:
        parts = _UNESCAPED_PIPE_RE.split(line, maxsplit=3)
        if len(parts) == 4:
            row_dicts.append({"title": parts[1], "href": parts[2], "body": parts[3]})

    ranked_urls = _rank_primary_authority_urls(row_dicts)
    if not ranked_urls:
        return prefix_known + ddg_out

    open_filter = active_filter or target
    if open_filter.lstrip().lower().startswith(("re:", "regex:")) and (
        _parse_regex_queries(open_filter) is None
    ):
        return f"ERROR: Invalid regex syntax in '{open_filter}'."
    is_open_direct = _parse_regex_queries(open_filter) is not None
    opened_sections: list[str] = []
    budget_total = max_bytes if max_bytes is not None else 9200
    min_open_floor = 350 if max_bytes is not None else 1400
    rem_open_bytes = max(min_open_floor, budget_total - len(prefix_known.encode("utf-8")) - len(ddg_out.encode("utf-8")) - 8)
    for cand_url in ranked_urls:
        rem_slots = effective_auto_open - len(opened_sections)
        slot_bytes = max(min_open_floor, rem_open_bytes // max(1, rem_slots))
        if outline_on and not is_open_direct:
            page_out = _outline_and_best_section(
                cand_url,
                open_filter,
                include_code,
                budget=slot_bytes,
            )
        else:
            page_out = _fetch_url_as_markdown(
                cand_url,
                filter_query=open_filter,
                include_code=include_code,
                max_blocks=min(max_blocks, 15),
                max_headings=min(max_headings, 15),
                max_bytes=slot_bytes,
            )
        if not page_out.startswith("ERROR:"):
            opened_sections.append(page_out)
            rem_open_bytes = max(min_open_floor, rem_open_bytes - len(page_out.encode("utf-8")))
            if len(opened_sections) >= effective_auto_open:
                break

    if not opened_sections:
        return prefix_known + ddg_out
    return prefix_known + ddg_out + "\n\n" + "\n\n".join(opened_sections)


def _warm_batch_item(*args: Any) -> None:
    evidence_cache.warm_batch_item(
        *args,
        is_url_fn=_is_url,
        split_url_fn=_split_url_and_filter,
        fetch_uncached_fn=_fetch_url_as_markdown_uncached,
        search_ddg_fn=_search_duckduckgo,
        rank_urls_fn=_rank_primary_authority_urls,
        pipe_re=_UNESCAPED_PIPE_RE,
    )


@mcp.tool(output_schema=None)
def search_website(
    query_or_url: Annotated[
        str,
        Field(
            default="",
            validation_alias=AliasChoices("query_or_url", "query", "url", "q"),
            description=(
                _D_QUERY_OR_URL
            ),
        ),
    ] = "",
    filter_query: Annotated[
        str | None,
        Field(
            default=None,
            validation_alias=AliasChoices("filter_query", "filter", "keywords"),
            description=(
                _D_FILTER_QUERY
            ),
        ),
    ] = None,
    include_code: Annotated[
        bool,
        Field(
            default=False,
            description=(
                _D_INCLUDE_CODE
            ),
        ),
    ] = False,
    queries_or_urls: Annotated[
        list[str] | None,
        Field(
            default=None,
            description=(
                _D_QUERIES_OR_URLS
            ),
        ),
    ] = None,
    auto_open_top: Annotated[
        int,
        Field(
            default=0,
            ge=0,
            le=3,
            validation_alias=AliasChoices("auto_open_top", "auto_open"),
            description=(
                _D_AUTO_OPEN_TOP
            ),
        ),
    ] = 0,
    section: Annotated[
        str | None,
        Field(
            default=None,
            description=(
                _D_SECTION
            ),
        ),
    ] = None,
    outline: Annotated[
        bool,
        Field(
            default=True,
            description=_D_OUTLINE,
        ),
    ] = True,
    ctx: Context | None = None,
) -> str:
    """Search DuckDuckGo or read an http(s) page/PDF via query_or_url / queries_or_urls (outline, then section=).

    Search DuckDuckGo (4-6 core English terms; auto_open_top=1 or 'open: <query>' opens top primary URL in 1 call; result idx n = id rn), or read an http(s) page/PDF outline-first: a URL without filter_query returns an outline (<=1.2 KB, ids u1#1..), then section='u1#3' returns one section (<=3 KB; fetch one more section= if a fact is missing); filter_query keeps keyword filtering; include_code=False default. Or run <=10 items via queries_or_urls=[...] (or 'q1 || q2') with SQLite WAL cache, <=9.5 KB slack budget & URL dedup. CACHE-BEFORE-SEARCH: check ./docs/index.md (filter_query) -> ./docs/web_evidence/ & ./docs/reference/ first; skip live search when an immutable or fresh mutable-90d rule answers the slice, and persist used SOURCED atomic rules (<=25w, 0 prose) to ./docs/web_evidence/NN-slug.md. Check '## Search keywords' in ./docs/index.md: when in-domain include 1-2 reusable domain/standard concepts (ISO-NEN-IEC, IETF-RFC, NIST-SP-800, OWASP-ASVS, Python-stdlib; 0 keywords = NOT SEARCHED); SKOS Instance-Ban & Meta-Word Ban: NEVER send meta-words (zero-trust, no-fake-green) or case-specific proper nouns/IDs/numbers; on 0 hits relax in 1 step; exact RFC 3986 authority domains only."""
    ctx_tok = evidence_cache.set_active_ctx_roots(evidence_cache.extract_ctx_roots(ctx) if ctx is not None else None)
    try:
        validated = SearchWebsiteInput(
            query_or_url=query_or_url,
            queries_or_urls=queries_or_urls,
            filter_query=filter_query,
            include_code=include_code,
            auto_open_top=auto_open_top,
            section=section,
            outline=outline,
        )
        items: list[str] = []
        if validated.query_or_url:
            if "||" in validated.query_or_url or "\n" in validated.query_or_url:
                for part in re.split(r"\s*\|\|\s*|\r?\n", validated.query_or_url):
                    cleaned_part = part.strip()
                    if cleaned_part and cleaned_part not in items:
                        items.append(cleaned_part)
            else:
                items.append(validated.query_or_url)
        if validated.queries_or_urls:
            for batch_item in validated.queries_or_urls:
                if batch_item not in items:
                    items.append(batch_item)
        if not items and validated.section:
            items.append(validated.section)

        items = items[:10]
        batch_size = len(items)
        cli_lim = evidence_cache.get_cli_limits() or {}
        if batch_size == 1:
            return _execute_single_target(
                items[0],
                validated.filter_query,
                validated.include_code,
                max_blocks=cli_lim.get("max_blocks") or 40,
                max_headings=cli_lim.get("max_headings") or 25,
                auto_open_top=validated.auto_open_top,
                max_bytes=cli_lim.get("max_bytes"),
                section=validated.section,
                outline=validated.outline,
            )

        batch_max_blocks = cli_lim.get("max_blocks") or max(8, 32 // batch_size)
        batch_max_headings = cli_lim.get("max_headings") or min(20, max(10, 40 // batch_size))
        batch_max_ddg = max(5, 18 // batch_size) if batch_size >= 3 else 10
        total_batch_budget = cli_lim.get("max_bytes") or 9400
        remaining_budget = total_batch_budget - (batch_size - 1) * 7

        batch_has_search = any(
            not validated.section
            and not re.match(r"^[ur]\d+(?:#\d+)?(?:\s|$)", it.strip(), re.IGNORECASE)
            and bool(re.sub(r"^(?:open:|@open\b)\s*", "", it.strip(), flags=re.IGNORECASE).strip())
            and not _is_url(re.sub(r"^(?:open:|@open\b)\s*", "", it.strip(), flags=re.IGNORECASE).strip())
            for it in items
        )
        if batch_has_search:
            _RESULT_IDS.clear()

        seen_ddg_urls: set[str] = set()
        outputs: list[str] = []
        neg_tok = evidence_cache.start_batch_neg_cache()
        try:
            if not validated.section:
                evidence_cache.warm_batch_parallel(
                    items,
                    validated.filter_query,
                    validated.include_code,
                    batch_max_ddg,
                    validated.auto_open_top,
                    _warm_batch_item,
                    _PARALLEL_DEADLINE_S,
                )
            for idx, raw_item in enumerate(items):
                remaining_items = batch_size - idx
                item_max_bytes = max(450, remaining_budget // remaining_items)
                out = _execute_single_target(
                    raw_item,
                    validated.filter_query,
                    validated.include_code,
                    max_blocks=batch_max_blocks,
                    max_headings=batch_max_headings,
                    max_ddg_results=batch_max_ddg,
                    auto_open_top=validated.auto_open_top,
                    max_bytes=item_max_bytes,
                    section=validated.section,
                    outline=validated.outline,
                    _register_ids=False,
                )
                out = _deduplicate_ddg_batch_output(
                    out, seen_ddg_urls, max_bytes=item_max_bytes
                )
                used_bytes = len(out.encode("utf-8"))
                remaining_budget = max(0, remaining_budget - used_bytes)
                outputs.append(out)
        finally:
            evidence_cache.reset_batch_neg_cache(neg_tok)
        if batch_has_search:
            _RESULT_IDS.clear()
            for out_blk in outputs:
                _register_result_ids(out_blk, clear=False)
        return "\n\n---\n\n".join(outputs)
    finally:
        evidence_cache.reset_active_ctx_roots(ctx_tok)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise SystemExit(evidence_cache.run_cli(sys.argv[1:], search_website))
    mcp.run()
