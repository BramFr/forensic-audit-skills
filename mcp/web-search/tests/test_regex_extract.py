from __future__ import annotations

from pathlib import Path
import sqlite3
import sys

import pytest

_DIR = str(Path(__file__).resolve().parents[1])
if _DIR not in sys.path:
    sys.path.insert(0, _DIR)

import server  # noqa: E402

SAMPLE_HTML = """<!doctype html>
<html>
<head>
  <title>Insignit Contact</title>
  <meta name="description" content="24/7 MSP servicedesk in Venlo." />
  <style>.hidden { display: none; }</style>
  <script>var x = '<!--'; console.log("tracking noise");</script>
  <script type="application/ld+json">
  {"@type": "Organization", "email": "servicedesk@insign.it", "telephone": "+31-77-1234567"}
  </script>
</head>
<body>
  <main>
    <h1>Welkom</h1>
    <p>Wij beheren servers en monitoring voor klanten.</p>
    <p>KvK: 12345678</p>
  </main>
  <footer>
    <a href="mailto:servicedesk@insign.it?subject=Ticket">Mail servicedesk</a>
    <a href="tel:+31771234567">Bel 077-123 4567</a>
  </footer>
</body>
</html>
"""


class _FakeResponse:
    def __init__(self, url: str, text: str, status_code: int = 200, ct: str = "text/html"):
        self.url = url
        self.text = text
        self.content = text.encode("utf-8")
        self.status_code = status_code
        self.headers = {"content-type": ct}


def _isolate_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    db_path = tmp_path / "web_search_cache.sqlite3"
    monkeypatch.setenv("WEB_SEARCH_CACHE_DB", str(db_path))
    monkeypatch.setattr(server, "_CACHE_DB_PATH", db_path, raising=False)
    monkeypatch.setattr(server, "_SQLITE_CONNS", {})
    server._URL_CACHE.clear()
    server._SEARCH_CACHE.clear()
    server._SESSION_SENT_BLOCKS.clear()
    server._SKIP_MEM_CACHE.clear()
    return db_path


def test_parse_multi_regex_and_redos_guard():
    assert server._parse_regex_queries("plain keywords") is None
    assert server._parse_regex_queries(r"re:/foo/im | re:/bar/") == [("im", "foo"), ("", "bar")]
    assert server._parse_regex_queries("re:/bad/x") is None
    for bad in (
        r"(a+)+$",
        r"((a+))+$",
        r"((a|a))+$",
        r"((?:a|aa))+$",
        r"(a|a)+$",
        r"(a+){2,10}",
        r".*.*a",
        r".+.+a",
        r"[\s\S]*[\s\S]*",
        r"[\S\s]*[\S\s]*",
        r"[\w\W]*[\w\W]*",
        r".{0,}.{0,}",
        r"([a-z]+)\1+",
        r"([a-z]+)\\\1+",
        r"(?P<a>a+)(?P=a)+$",
    ):
        assert server._is_unsafe_regex(bad) is True, bad


def test_sanitize_html_blob_keeps_jsonld_tail_and_xml_decl():
    xml_html = (
        '<?xml version="1.0" encoding="utf-8"?>'
        + SAMPLE_HTML.replace(
            "<p>KvK: 12345678</p>",
            "<p>Tel: <!-- note -->077-1234567</p><p>KvK: 12345678</p>",
        )
    )
    blob = server._sanitize_html_blob(xml_html)
    restored = server._load_html_blob(blob)
    assert "tracking noise" not in restored
    assert "<style>" not in restored
    assert "servicedesk@insign.it" in restored
    assert "077-1234567" in restored


def test_first_fetch_matches_cached_and_excludes_inline_script(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    _isolate_cache(monkeypatch, tmp_path)
    monkeypatch.setattr(
        server, "_http_get", lambda url, extra_headers=None: _FakeResponse(url, SAMPLE_HTML)
    )
    monkeypatch.setattr(server, "_assert_safe_url", lambda u: None)

    out1 = server.search_website(
        query_or_url="https://insign.it/contact/",
        filter_query=r"re:/tracking noise|servicedesk@insign\.it/",
    )
    out2 = server.search_website(
        query_or_url="https://insign.it/contact/",
        filter_query=r"re:/tracking noise|servicedesk@insign\.it/",
    )
    body1 = out1.split("#schema:kind|value|context", 1)[1]
    assert "tracking noise" not in body1
    assert "servicedesk@insign.it" in body1
    assert out1 == out2


def test_no_store_deletes_html_cache_and_missing_html_does_not_leak_regex(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    db_path = _isolate_cache(monkeypatch, tmp_path)
    ddg_calls: list[str] = []
    monkeypatch.setattr(server, "_assert_safe_url", lambda u: None)
    monkeypatch.setattr(
        server, "_search_duckduckgo", lambda q, max_results=10: (ddg_calls.append(q) or "")
    )
    # Seed http_cache + html_cache
    monkeypatch.setattr(
        server, "_http_get", lambda url, extra_headers=None: _FakeResponse(url, SAMPLE_HTML)
    )
    server.search_website(query_or_url="https://insign.it/contact/", filter_query="re:/KvK/")

    # Force fresh http_cache without html_cache -> explicit ERROR, never DDG site: leak
    conn = sqlite3.connect(db_path)
    conn.execute("DELETE FROM html_cache")
    conn.commit()
    conn.close()
    err_out = server.search_website(
        query_or_url="https://insign.it/contact/",
        filter_query=r"re:/secret_token_\d+/",
    )
    assert err_out.startswith("ERROR:")
    assert ddg_calls == []

    # Malformed re:/.../x must return explicit ERROR, never leak to DDG site:
    bad_rx = server.search_website(
        query_or_url="https://insign.it/contact/",
        filter_query=r"re:/secret_token_\d+/x",
    )
    assert bad_rx.startswith("ERROR:")
    bad_open_rx = server.search_website(
        query_or_url="open: insign.it contact",
        filter_query=r"re:/secret_token_\d+/x",
        auto_open_top=1,
    )
    assert bad_open_rx.startswith("ERROR:")
    assert ddg_calls == []

    # Re-seed html_cache, expire both caches, then return Cache-Control: no-store
    server._URL_CACHE.clear()
    server.search_website(query_or_url="https://insign.it/contact/", filter_query="re:/KvK/")
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE http_cache SET expires_at = 1.0")
    conn.execute("UPDATE html_cache SET expires_at = 1.0")
    conn.commit()
    conn.close()
    ns_resp = _FakeResponse("https://insign.it/contact/", "<html><body>empty</body></html>")
    ns_resp.headers["cache-control"] = "no-store"
    monkeypatch.setattr(server, "_http_get", lambda url, extra_headers=None: ns_resp)
    server._fetch_url_as_markdown_uncached("https://insign.it/contact/", filter_query="re:/KvK/")
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM html_cache").fetchone()[0] == 0
    conn.close()


def test_strip_trailing_odd_backslashes_and_max_bytes():
    assert server._strip_trailing_odd_backslashes("abc\\") == "abc"
    assert server._strip_trailing_odd_backslashes("abc\\\\") == "abc\\\\"
    out = server._format_rx_rows(
        [("text", "val\\" * 20, "ctx")], "https://example.com/", "re:/val/", max_bytes=120
    )
    assert len(out.encode("utf-8")) <= 120 or "budget too small" in out


def test_large_page_outline_true_escalates_before_ddg(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    _isolate_cache(monkeypatch, tmp_path)
    big_filler = ("<p>" + ("Monitoring server uptime and alerts. " * 20) + "</p>") * 20
    big_html = (
        f"<html><body><h1>Docs</h1>{big_filler}"
        "<footer><a href='mailto:ops@insign.it'>Ops Mail</a></footer></body></html>"
    )
    ddg_calls: list[str] = []
    monkeypatch.setattr(
        server, "_http_get", lambda url, extra_headers=None: _FakeResponse(url, big_html)
    )
    monkeypatch.setattr(server, "_assert_safe_url", lambda u: None)
    monkeypatch.setattr(
        server, "_search_duckduckgo", lambda q, max_results=10: (ddg_calls.append(q) or "")
    )
    out = server.search_website(
        query_or_url="https://insign.it/docs/",
        filter_query="ops@insign.it",
        outline=True,
    )
    assert "ops@insign.it" in out
    assert out.count("# Source:") == 1
    assert ddg_calls == []


def test_multi_regex_single_fetch_and_html_cache_reuse(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    db_path = _isolate_cache(monkeypatch, tmp_path)
    calls: list[str] = []

    def _fake_get(url: str, extra_headers=None):
        calls.append(url)
        return _FakeResponse(url, SAMPLE_HTML)

    monkeypatch.setattr(server, "_http_get", _fake_get)
    monkeypatch.setattr(server, "_assert_safe_url", lambda u: None)

    # 1 call with 3 AI-supplied regexes: mailto + tel + KvK
    out1 = server.search_website(
        query_or_url="https://insign.it/contact/",
        filter_query=r"re:/mailto:[^?\"'\s]+/ | re:/tel:[^\"'\s]+/ | re:/KvK:\s*\d{8}/",
    )
    assert "servicedesk@insign.it" in out1
    assert "+31771234567" in out1
    assert "KvK: 12345678" in out1
    assert len(calls) == 1

    # 2nd call with a brand-new regex reuses html_cache (0 extra HTTP GETs)
    out2 = server.search_website(
        query_or_url="https://insign.it/contact/",
        filter_query=r"re:/24\/7 MSP servicedesk/",
    )
    assert "24/7 MSP servicedesk" in out2
    assert len(calls) == 1

    # clear() wipes html_cache too
    server._URL_CACHE.clear()
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM html_cache").fetchone()[0] == 0
    conn.close()


def test_zero_hit_keyword_auto_escalates_to_attrs_before_ddg(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    _isolate_cache(monkeypatch, tmp_path)
    ddg_calls: list[str] = []
    monkeypatch.setattr(
        server, "_http_get", lambda url, extra_headers=None: _FakeResponse(url, SAMPLE_HTML)
    )
    monkeypatch.setattr(server, "_assert_safe_url", lambda u: None)
    monkeypatch.setattr(
        server, "_search_duckduckgo", lambda q, max_results=10: (ddg_calls.append(q) or "")
    )

    out = server.search_website(
        query_or_url="https://insign.it/contact/",
        filter_query="077 servicedesk",
    )
    assert "servicedesk@insign.it" in out
    assert "077" in out
    assert ddg_calls == []


def test_normalize_filter_key_separates_regexes():
    k1 = server._normalize_filter_key("re:/^077/")
    k2 = server._normalize_filter_key("re:/077$/")
    k3 = server._normalize_filter_key("re:/foo/ | re:/bar/")
    assert len({k1, k2, k3}) == 3
