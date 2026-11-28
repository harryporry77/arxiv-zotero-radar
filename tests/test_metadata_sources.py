from __future__ import annotations

import json
from datetime import date
from email.message import Message
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import pytest

from paper_radar.fetch import crossref, http, openalex
from paper_radar.fetch.arxiv import parse_feed
from paper_radar.fetch.http import JsonClient, SourceError

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def oa():
    return json.loads((FIXTURES / "openalex_works.json").read_text(encoding="utf-8"))


@pytest.fixture
def cr():
    return json.loads((FIXTURES / "crossref_works.json").read_text(encoding="utf-8"))


def test_openalex_parse(oa):
    first, second = openalex.parse_openalex(oa)
    assert (first.source_id, first.doi, first.arxiv_id) == ("W123", "10.5555/speech", "2611.12345")
    assert first.abstract == "Test the Test audio."
    assert first.categories == ["Speech Enhancement"]
    assert first.authors[0].affiliation == "Example Lab"
    assert first.published == "2026-11-22"
    assert first.pdf_url.endswith("2611.12345v2")
    assert second.abstract == second.pdf_url == second.doi == ""
    assert second.url == "https://openalex.org/W124"


def test_crossref_parse(cr):
    first, second = crossref.parse_crossref(cr)
    assert first.source_id == first.doi == "10.5555/speech"
    assert first.abstract == "First & second. Third word."
    assert first.authors[0].name == "Ada Example"
    assert (first.published, second.published) == ("2026-11", "2026")
    assert first.pdf_url == "https://example.org/full"
    assert second.arxiv_id == "2611.12346"
    assert second.abstract == second.pdf_url == ""


@pytest.mark.parametrize(
    ("parser", "empty", "broken"),
    [
        (openalex.parse_openalex, {"results": []}, {"results": [{}]}),
        (crossref.parse_crossref, {"message": {"items": []}}, {"message": {"items": [{}]}}),
    ],
)
def test_empty_and_failed_payloads_are_distinct(parser, empty, broken):
    assert parser(empty) == []
    with pytest.raises(SourceError):
        parser(broken)
    with pytest.raises(SourceError):
        parser({"message": "service unavailable"})


def test_openalex_anonymous_single_page_and_missing_key(monkeypatch, oa):
    calls = []

    def request(url, params, **kwargs):
        calls.append(params.copy())
        return oa

    monkeypatch.setattr(openalex._CLIENT, "get", request)
    assert len(openalex.fetch_openalex(openalex.OpenAlexConfig(max_results=2))) == 2
    assert calls == [{"per_page": 2}]
    with pytest.raises(SourceError, match="OPENALEX_API_KEY"):
        openalex.fetch_openalex(openalex.OpenAlexConfig(max_results=3, page_size=2))
    assert len(calls) == 1


def test_openalex_keyed_cursor_and_filter(monkeypatch, oa):
    calls = []
    followup = {"results": [{**oa["results"][0], "id": "https://openalex.org/W125"}]}
    pages = iter([oa, followup])

    def request(url, params, **kwargs):
        calls.append(params.copy())
        assert kwargs["bearer_token"] == "synthetic"
        return next(pages)

    monkeypatch.setattr(openalex._CLIENT, "get", request)
    config = openalex.OpenAlexConfig(
        query="audio & speech",
        from_date=date(2026, 11, 1),
        api_key="synthetic",
        max_results=3,
        page_size=2,
    )
    assert "synthetic" not in repr(config)
    assert [p.source_id for p in openalex.fetch_openalex(config)] == ["W123", "W124", "W125"]
    assert calls[0] == {
        "search": "audio & speech",
        "filter": "from_publication_date:2026-11-01",
        "cursor": "*",
        "per_page": 2,
    }
    assert calls[1]["cursor"] == "next=="
    assert calls[1]["per_page"] == 2


def test_openalex_anonymous_auth_error(monkeypatch):
    def request(*args, **kwargs):
        raise SourceError("OpenAlex HTTP 403", status=403)

    monkeypatch.setattr(openalex._CLIENT, "get", request)
    with pytest.raises(SourceError, match="OPENALEX_API_KEY") as failed:
        openalex.fetch_openalex(openalex.OpenAlexConfig())
    assert failed.value.status == 403


def test_crossref_reused_cursor_advances(monkeypatch, cr):
    calls = []
    pages = iter(
        [
            cr,
            {
                "message": {
                    "next-cursor": "opaque+=",
                    "items": [
                        {**cr["message"]["items"][0], "DOI": "10.5555/third"},
                        {**cr["message"]["items"][0], "DOI": "10.5555/fourth"},
                    ],
                }
            },
            {"message": {"next-cursor": "opaque+=", "items": []}},
        ]
    )

    def request(url, params, **kwargs):
        calls.append(params.copy())
        assert kwargs["interval"] == 1
        return next(pages)

    monkeypatch.setattr(crossref._CLIENT, "get", request)
    config = crossref.CrossrefConfig(
        query="speech",
        to_date=date(2026, 11, 28),
        mailto="fixture@example.org",
        max_results=8,
        page_size=2,
    )
    assert len(crossref.fetch_crossref(config)) == 4
    assert calls[0] == {
        "query.bibliographic": "speech",
        "filter": "until-pub-date:2026-11-28",
        "rows": 2,
        "cursor": "*",
        "mailto": "fixture@example.org",
    }
    assert [call["cursor"] for call in calls] == ["*", "opaque+=", "opaque+="]


def test_http_honors_retry_after_and_encodes_parameters(monkeypatch):
    now = 100.0
    call_times = []
    headers = Message()
    headers["Retry-After"] = "3"

    def sleep(seconds):
        nonlocal now
        now += seconds

    def request(req, *, timeout):
        assert timeout == 2
        assert parse_qs(urlsplit(req.full_url).query) == {"search": ["foo & bar"]}
        assert req.unredirected_hdrs["Authorization"] == "Bearer synthetic"
        call_times.append(now)
        if len(call_times) == 1:
            raise HTTPError(req.full_url, 429, "limited", headers, BytesIO())
        return BytesIO(b'{"results": []}')

    monkeypatch.setattr(http.time, "monotonic", lambda: now)
    monkeypatch.setattr(http.time, "sleep", sleep)
    monkeypatch.setattr(http, "urlopen", request)
    client = JsonClient("Example")
    for _ in range(2):
        assert client.get(
            "https://example.org/works",
            {"search": "foo & bar"},
            timeout=2,
            retries=1,
            interval=1,
            user_agent="test",
            bearer_token="synthetic",
        ) == {"results": []}
    assert call_times == [100, 103, 104]


def test_http_exhausted_transport_error_omits_url(monkeypatch):
    calls = []

    def request(req, *, timeout):
        calls.append(req.full_url)
        raise URLError(req.full_url)

    monkeypatch.setattr(http.time, "sleep", lambda _: None)
    monkeypatch.setattr(http, "urlopen", request)
    with pytest.raises(SourceError, match="connection failed") as caught:
        JsonClient("Example").get(
            "https://example.org/works",
            {"api_key": "synthetic"},
            timeout=2,
            retries=2,
            interval=1,
            user_agent="test",
        )
    assert len(calls) == 3
    assert "synthetic" not in str(caught.value)


def test_arxiv_error_doc_id_raises():
    feed = """<feed xmlns="http://www.w3.org/2005/Atom">
    <entry><id>https://arxiv.org/api/errors#bad-query</id><title>Error</title>
    <summary>bad query</summary></entry></feed>"""
    with pytest.raises(SourceError, match="bad query"):
        parse_feed(feed)


def test_arxiv_legacy_id_and_doi():
    feed = """<feed xmlns="http://www.w3.org/2005/Atom"
                    xmlns:arxiv="http://arxiv.org/schemas/atom">
    <entry><id>http://arxiv.org/abs/hep-th/9901001v3</id><title>Legacy sample</title>
    <arxiv:doi>10.5555/LEGACY</arxiv:doi></entry></feed>"""
    (paper,) = parse_feed(feed)
    assert (paper.source_id, paper.arxiv_id, paper.doi) == (
        "hep-th/9901001v3",
        "hep-th/9901001",
        "10.5555/legacy",
    )
