"""DOAJ source: field mapping, date filtering, paging, and error handling."""
from __future__ import annotations

from datetime import date

import pytest

from paper_radar.fetch.doaj import DoajConfig, fetch_doaj, parse_doaj
from paper_radar.fetch.http import SourceError


def _record(**overrides):
    bib = {
        "title": "Multimodal transformer augmented fusion for speech emotion recognition",
        "year": "2023",
        "abstract": "We fuse acoustic and textual features for speech emotion recognition.",
        "identifier": [{"type": "doi", "id": "10.3389/fnbot.2023.1181598"},
                       {"type": "pissn", "id": "1662-5218"}],
        "author": [{"name": "Yuanyuan Wang", "affiliation": "University A"},
                   {"name": "Yu Gu"}],
        "journal": {"title": "Frontiers in Neurorobotics"},
        "subject": [{"term": "Neurosciences"}],
        "link": [{"url": "https://example.org/article/full"}],
    }
    bib.update(overrides.pop("bib", {}))
    record = {"id": "024476a0deac48198766139ec68fbd57", "bibjson": bib}
    record.update(overrides)
    return record


def test_parses_core_fields():
    papers = parse_doaj({"results": [_record()]})
    assert len(papers) == 1
    paper = papers[0]
    assert paper.source == "doaj"
    assert paper.source_id == "024476a0deac48198766139ec68fbd57"
    assert paper.doi == "10.3389/fnbot.2023.1181598"
    assert paper.published == "2023"
    assert paper.abstract.startswith("We fuse")
    assert [a.name for a in paper.authors] == ["Yuanyuan Wang", "Yu Gu"]
    assert paper.authors[0].affiliation == "University A"
    assert paper.categories[0] == "Frontiers in Neurorobotics"
    assert "Neurosciences" in paper.categories


def test_unusable_records_are_skipped_when_others_are_valid():
    good = _record()
    no_title = _record(id="notitle", bib={"title": ""})
    no_id = {"bibjson": {"title": "Something long enough to keep"}}
    papers = parse_doaj({"results": [no_title, good, no_id]})
    assert [p.source_id for p in papers] == [good["id"]]
    assert papers[0].source_id == good["id"]


def test_pdf_link_preferred_over_landing():
    record = _record(bib={"link": [{"url": "https://example.org/landing"},
                                   {"url": "https://example.org/paper.pdf"}]})
    paper = parse_doaj({"results": [record]})[0]
    assert paper.pdf_url == "https://example.org/paper.pdf"
    assert paper.url == "https://example.org/landing"


def test_falls_back_to_doi_url_when_no_links():
    record = _record(bib={"link": []})
    paper = parse_doaj({"results": [record]})[0]
    assert paper.url == "https://doi.org/10.3389/fnbot.2023.1181598"
    assert paper.pdf_url == ""


def test_year_range_filters():
    config = DoajConfig(from_date=date(2022, 1, 1), to_date=date(2024, 12, 31))
    inside = _record(bib={"year": "2023"})
    too_old = _record(id="old", bib={"year": "2015"})
    too_new = _record(id="new", bib={"year": "2025"})
    papers = parse_doaj({"results": [inside, too_old, too_new]}, config)
    assert [p.source_id for p in papers] == ["024476a0deac48198766139ec68fbd57"]


def test_records_without_year_survive_filtering():
    config = DoajConfig(from_date=date(2022, 1, 1))
    record = _record(bib={"year": ""})
    assert len(parse_doaj({"results": [record]}, config)) == 1


def test_missing_results_list_raises():
    with pytest.raises(SourceError):
        parse_doaj({"total": 0})


def test_all_unusable_records_raise():
    with pytest.raises(SourceError):
        parse_doaj({"results": [_record(bib={"title": ""})]})


def test_fetch_pages_until_max_results(monkeypatch):
    calls = []

    def fake_get(url, params, **kwargs):
        calls.append((url, params))
        page = params["page"]
        rows = params["pageSize"]
        return {
            "total": 5,
            "results": [_record(id=f"id{page}{i}") for i in range(rows)],
        }

    monkeypatch.setattr("paper_radar.fetch.doaj._CLIENT.get", fake_get)
    papers = fetch_doaj(DoajConfig(query="speech", max_results=3, page_size=2))
    assert len(papers) == 3
    assert [params["page"] for _, params in calls] == [1, 2]


def test_fetch_stops_on_short_page(monkeypatch):
    def fake_get(url, params, **kwargs):
        return {"total": 99, "results": [_record(id="only")]}

    monkeypatch.setattr("paper_radar.fetch.doaj._CLIENT.get", fake_get)
    papers = fetch_doaj(DoajConfig(query="x", max_results=10, page_size=5))
    assert len(papers) == 1


def test_load_config_reads_doaj_section(tmp_path):
    from paper_radar.config import load_config

    config_file = tmp_path / "config.toml"
    config_file.write_text(
        '[sources.doaj]\nenabled = true\nquery = "speech enhancement"\nmax_results = 20\n'
        "page_size = 20\n",
        encoding="utf-8",
    )
    config = load_config(config_file)
    assert config.doaj is not None
    assert config.doaj.query == "speech enhancement"
    assert config.doaj.max_results == 20


def test_doaj_disabled_by_default(tmp_path):
    from paper_radar.config import load_config

    config_file = tmp_path / "config.toml"
    config_file.write_text("", encoding="utf-8")
    assert load_config(config_file).doaj is None
