from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from paper_radar.models import Author, Paper
from paper_radar.state import SeenState, deduplicate
from paper_radar.state.identity import normalize_arxiv_id, normalize_doi, normalize_source_id

TITLE = "Streaming Speech Enhancement with Synthetic Audio"


def test_identifier_normalization():
    assert normalize_doi(" HTTPS://DX.DOI.ORG/10.5555/AB%2Fcd ") == "10.5555/ab/cd"
    assert normalize_doi("identifier") == ""
    # Raw suffixes are identifiers; only resolver URLs carry URL decorations.
    assert normalize_doi("10.5555/AB%2Fcd.") == "10.5555/ab%2fcd."
    assert normalize_doi("https://doi.org/10.5555/ab/cd?utm_source=x#frag") == "10.5555/ab/cd"
    assert normalize_arxiv_id("https://arxiv.org/pdf/HEP-TH/9901001v3.pdf") == "hep-th/9901001"
    assert normalize_arxiv_id("10.48550/arxiv.2611.12345") == "2611.12345"
    assert normalize_arxiv_id("https://example.org/abs/2611.12345") == ""
    assert normalize_source_id("arxiv", "arXiv:2611.12345v2") == "2611.12345v2"
    assert normalize_source_id("OpenAlex", "https://api.openalex.org/works/w123") == "W123"


def test_dedup_cross_source_identifiers_and_versions():
    arxiv = Paper("arxiv", "2611.12345v1", "first wording")
    revision = Paper("arxiv", "2611.12345v2", "changed wording")
    oa = Paper("openalex", "https://openalex.org/W1", "different", doi="DOI:10.5555/EXAMPLE")
    cr = Paper("crossref", "10.5555/example", "other wording", arxiv_id="2611.12345")
    assert deduplicate([arxiv, oa, revision, cr]) == [arxiv]
    assert deduplicate([oa, Paper("openalex", "w1", "updated")]) == [oa]


def test_title_fallback_needs_corroboration_and_no_conflict():
    first = Paper("arxiv", "2611.12345", TITLE, authors=[Author("Ada Example")])
    second = Paper("openalex", "W1", TITLE.lower() + "!", authors=[Author("Ada Example")])
    assert deduplicate([first, second]) == [first]
    third = Paper("openalex", "W2", TITLE, authors=[Author("Ada Example")])
    assert deduplicate([first, second, third]) == [first, second, third]

    second.authors[0].name = "Other Author"
    assert deduplicate([first, second]) == [first, second]
    second.authors[0].name = "Ada Example"
    first.doi, second.doi = "10.5555/first", "10.5555/second"
    assert deduplicate([first, second]) == [first, second]


@pytest.mark.parametrize("title", ["", "Speech Enhancement", "Talk", "A New Method for AI"])
def test_short_or_empty_titles_never_match(title):
    first = Paper("arxiv", "2611.12345", title, authors=[Author("Ada Example")])
    second = Paper("openalex", "W1", title, authors=[Author("Ada Example")])
    assert deduplicate([first, second]) == [first, second]


def test_state_read_only_dry_run_partial_success_and_reopen(tmp_path):
    path = tmp_path / "nested" / "seen.sqlite"
    state = SeenState(path)
    first = Paper("arxiv", "2611.12345v1", TITLE)
    second = Paper("openalex", "W1", "Other title")
    assert state.unseen([first, second]) == [first, second]
    state.mark_success([first], dry_run=True)
    assert not path.parent.exists()

    state.mark_success([first])
    unchanged = path.read_bytes()
    alias = Paper("crossref", "10.48550/arxiv.2611.12345", "Revised title")
    assert SeenState(path).unseen([alias, second]) == [second]
    state.mark_success([second], dry_run=True)
    assert path.read_bytes() == unchanged

    state.mark_success([second, second])
    assert SeenState(path).unseen([first, alias, second]) == []


def test_state_surfaces_corruption(tmp_path):
    path = tmp_path / "seen.sqlite"
    path.write_bytes(b"not a SQLite database")
    with pytest.raises(ValueError, match="损坏"):
        SeenState(path).unseen([Paper("openalex", "W1", TITLE)])
    assert path.read_bytes() == b"not a SQLite database"

    bad_row = tmp_path / "bad-row.sqlite"
    with closing(sqlite3.connect(bad_row)) as connection, connection:
        connection.execute("CREATE TABLE seen (identity TEXT PRIMARY KEY)")
        connection.execute("INSERT INTO seen VALUES ('[1, 2]')")
    with pytest.raises(ValueError, match="无法识别"):
        SeenState(bad_row).unseen([Paper("openalex", "W1", TITLE)])


def test_state_handles_late_exact_bridge_to_seen(tmp_path):
    state = SeenState(tmp_path / "seen.sqlite")
    first = Paper("arxiv", "2611.12345v1", TITLE)
    state.mark_success([first])
    provisional = Paper("openalex", "W1", "another wording", doi="10.5555/linked")
    alias = Paper("crossref", "10.5555/linked", "Revised title", arxiv_id="2611.12345")
    assert state.unseen([provisional, alias]) == []
    assert state.unseen([provisional]) == [provisional]
