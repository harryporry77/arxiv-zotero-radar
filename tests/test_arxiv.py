"""arXiv 解析与查询构造的测试。

全部离线跑。解析逻辑有 bug 的时候，测试会立刻告诉你，
而不是让你等 3 秒限速、看完一整篇 JSON 才用眼睛发现。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from paper_radar.config import SearchConfig
from paper_radar.fetch.arxiv import build_query, parse_feed

FIXTURE = Path(__file__).parent / "fixtures" / "arxiv_sample.xml"


@pytest.fixture(scope="module")
def papers():
    return parse_feed(FIXTURE.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 解析
def test_parses_all_entries(papers):
    assert len(papers) == 2


def test_id_is_stripped_from_url(papers):
    assert papers[0].source_id == "2611.12345v1"
    assert papers[0].source == "arxiv"


def test_multiline_title_is_flattened(papers):
    assert papers[0].title == "Streaming Speech Enhancement with a Causal Audio-Language Backbone"


def test_abstract_newlines_are_collapsed(papers):
    assert "\n" not in papers[0].abstract
    assert papers[0].abstract.startswith("We present a streaming")


def test_authors_and_affiliation(papers):
    assert [a.name for a in papers[0].authors] == ["Wei Zhang", "Li Chen"]
    assert papers[0].authors[0].affiliation is None  # 没写就是 None，不是空串
    assert papers[0].authors[1].affiliation == "East China Normal University"


def test_categories(papers):
    assert papers[0].categories == ["eess.AS", "cs.SD"]


def test_pdf_link_found(papers):
    assert papers[0].pdf_url == "http://arxiv.org/pdf/2611.12345v1"
    assert papers[1].pdf_url == ""  # 第二个 entry 没有 pdf 链接


def test_dates_kept_as_iso_strings(papers):
    assert papers[0].published == "2026-11-27T18:03:11Z"


def test_error_entry_without_id_is_dropped():
    bad = '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">' \
          "<entry><title>Error: bad query</title></entry></feed>"
    assert parse_feed(bad) == []


# ---------------------------------------------------------------- 查询构造
def test_query_uses_cat_and_date_window():
    q = build_query(SearchConfig(categories=["eess.AS", "cs.SD"], lookback_days=3))
    assert "cat:eess.AS" in q and "cat:cs.SD" in q
    assert " AND " in q
    assert re.search(r"submittedDate:\[\d{12} TO \d{12}\]", q)


def test_single_category_has_no_extra_parens():
    q = build_query(SearchConfig(categories=["eess.AS"], lookback_days=1))
    assert q.startswith("cat:eess.AS AND ")


def test_empty_categories_rejected():
    with pytest.raises(ValueError):
        build_query(SearchConfig(categories=[]))


# ---------------------------------------------------------------- 网络重试
SAMPLE = Path(__file__).with_name("fixtures") / "arxiv_sample.xml"


def _config(tmp_path):
    from paper_radar.config import ArxivConfig, Config

    return Config(
        arxiv=ArxivConfig(max_results=2, min_interval_sec=0.0),
        search=SearchConfig(categories=["eess.AS"], lookback_days=3),
        root=tmp_path,
    )


def test_ssl_drop_is_retried(tmp_path, monkeypatch):
    """A dropped TLS connection must not fail the whole run."""
    import ssl
    from urllib.error import URLError

    from paper_radar.fetch import arxiv

    calls = {"n": 0}
    body = SAMPLE.read_bytes()

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return body

    def flaky(_request, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise URLError(ssl.SSLError("UNEXPECTED_EOF_WHILE_READING"))
        return Response()

    monkeypatch.setattr(arxiv.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(arxiv.time, "sleep", lambda _seconds: None)
    papers = arxiv.fetch_arxiv(_config(tmp_path), sleep=False)
    assert len(papers) == 2
    assert calls["n"] == 2


@pytest.mark.parametrize("status", [429, 500, 503])
def test_retryable_status_is_retried(tmp_path, monkeypatch, status):
    from urllib.error import HTTPError

    from paper_radar.fetch import arxiv

    calls = {"n": 0}
    body = SAMPLE.read_bytes()

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return body

    def once(_request, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise HTTPError("https://export.arxiv.org/api/query", status, "busy", {}, None)
        return Response()

    monkeypatch.setattr(arxiv.urllib.request, "urlopen", once)
    monkeypatch.setattr(arxiv.time, "sleep", lambda _seconds: None)
    assert len(arxiv.fetch_arxiv(_config(tmp_path), sleep=False)) == 2
    assert calls["n"] == 2


def test_client_error_is_not_retried(tmp_path, monkeypatch):
    from urllib.error import HTTPError

    from paper_radar.fetch import arxiv

    calls = {"n": 0}

    def permanent(_request, timeout=None):
        calls["n"] += 1
        raise HTTPError("https://export.arxiv.org/api/query", 400, "bad query", {}, None)

    monkeypatch.setattr(arxiv.urllib.request, "urlopen", permanent)
    monkeypatch.setattr(arxiv.time, "sleep", lambda _seconds: None)
    with pytest.raises(HTTPError):
        arxiv.fetch_arxiv(_config(tmp_path), sleep=False)
    assert calls["n"] == 1


def test_persistent_ssl_failure_raises_after_retries(tmp_path, monkeypatch):
    from urllib.error import URLError

    from paper_radar.fetch import arxiv

    calls = {"n": 0}

    def always(_request, timeout=None):
        calls["n"] += 1
        raise URLError(ConnectionResetError("reset"))

    monkeypatch.setattr(arxiv.urllib.request, "urlopen", always)
    monkeypatch.setattr(arxiv.time, "sleep", lambda _seconds: None)
    with pytest.raises(URLError):
        arxiv.fetch_arxiv(_config(tmp_path), sleep=False)
    assert calls["n"] == arxiv._ARXIV_RETRIES + 1
