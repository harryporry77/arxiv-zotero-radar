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
