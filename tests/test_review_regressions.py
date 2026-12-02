"""Boundary regressions found by the local system review."""
import json
import sqlite3
from contextlib import closing
from urllib.parse import unquote, urlsplit

import pytest

from paper_radar.fetch.crossref import parse_crossref
from paper_radar.models import Paper
from paper_radar.state import SeenState, deduplicate
from paper_radar.state.identity import normalize_doi


@pytest.mark.parametrize("suffix", ["a?b", "a#b", "a;", "a.", "a:", "a,", "a%3Fb"])
def test_raw_doi_suffix_is_preserved_and_idempotent(suffix):
    doi = "10.5555/" + suffix
    normalized = normalize_doi(doi)
    assert normalized == doi.casefold()
    assert normalize_doi(normalized) == normalized
    papers = [Paper("crossref", doi, "First"), Paper("crossref", "10.5555/a", "Second")]
    assert deduplicate(papers) == papers


def test_encoded_doi_url_remains_stable_after_normalization():
    value = normalize_doi("https://doi.org/10.5555/a%3Fb?tracking=1#section")
    assert value == "10.5555/a?b"
    assert normalize_doi(value) == value


@pytest.mark.parametrize("bad", [[], {}, 123, None])
def test_corrupt_state_field_types_are_reported(tmp_path, bad):
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("CREATE TABLE seen (identity TEXT PRIMARY KEY)")
        connection.execute("INSERT INTO seen VALUES (?)", (
            json.dumps(["openalex", bad, "", "", "", ""]),
        ))
        with pytest.raises(ValueError, match="无法识别"):
            SeenState(tmp_path / "seen.sqlite")._seen(connection, [])


@pytest.mark.parametrize(("suffix", "encoded"), [
    ("a?b", "a%3Fb"),
    ("a#b", "a%23b"),
    ("a%b", "a%25b"),
    ("a%3Fb", "a%253fb"),
    ("a?b#c%25", "a%3Fb%23c%2525"),
    ("a/b", "a/b"),
    ("ordinary", "ordinary"),
])
@pytest.mark.parametrize("source_url", [None, "not-a-url"])
def test_crossref_fallback_url_encodes_doi_path(suffix, encoded, source_url):
    doi = "10.5555/" + suffix
    paper, = parse_crossref({"message": {"items": [
        {"DOI": doi, "title": ["Fallback URL"], "URL": source_url},
    ]}})
    assert paper.doi == doi.casefold()
    assert paper.source_id == paper.doi
    assert paper.url == "https://doi.org/10.5555/" + encoded
    parsed = urlsplit(paper.url)
    assert parsed.query == parsed.fragment == ""
    assert unquote(parsed.path.removeprefix("/")) == paper.doi
    assert normalize_doi(paper.url) == paper.doi


def test_crossref_preserves_supplied_valid_url():
    url = "https://publisher.example/article?article=123#abstract"
    paper, = parse_crossref({"message": {"items": [
        {"DOI": "10.5555/a?b#c%25", "title": ["Publisher URL"], "URL": url},
    ]}})
    assert paper.url == url


def test_crossref_extreme_date_does_not_discard_page():
    papers = parse_crossref({"message": {"items": [
        {"DOI": "10.5555/one", "title": ["First"],
         "published": {"date-parts": [[2026, 10**100, 1]]}},
        {"DOI": "10.5555/two", "title": ["Second"],
         "published": {"date-parts": [[2026, 11, 1]]}},
    ]}})
    assert [p.published for p in papers] == ["", "2026-11-01"]
