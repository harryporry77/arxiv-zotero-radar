"""Fetch articles from DOAJ, the Directory of Open Access Journals.

DOAJ indexes peer-reviewed open-access journal articles and returns full
abstracts, DOIs and author lists without authentication. It covers fields that
arXiv does not, which makes it a useful second source when arXiv is unavailable.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..models import Author, Paper
from ..state.identity import normalize_arxiv_id, normalize_doi
from ._metadata import mapping, records, text, web_url
from .http import JsonClient, SourceError

_CLIENT = JsonClient("DOAJ")
_URL = "https://doaj.org/api/search/articles/"


@dataclass(frozen=True)
class DoajConfig:
    query: str = ""
    from_date: date | None = None
    to_date: date | None = None
    max_results: int = 50
    page_size: int = 50
    timeout: float = 30.0
    retries: int = 2
    user_agent: str = "arxiv-zotero-radar/0.1"


def _doi(bib: dict) -> str:
    for identifier in records(bib.get("identifier")):
        if text(identifier.get("type")).lower() == "doi":
            value = normalize_doi(text(identifier.get("id")))
            if value:
                return value
    return ""


def _in_range(year: str, config: DoajConfig) -> bool:
    """DOAJ returns only a year, so compare against the configured years."""
    if config.from_date is None and config.to_date is None:
        return True
    try:
        value = int(year)
    except (TypeError, ValueError):
        return True  # Keep records with no year; other identifiers still apply.
    if config.from_date and value < config.from_date.year:
        return False
    return not (config.to_date and value > config.to_date.year)


def parse_doaj(payload: dict, config: DoajConfig | None = None) -> list[Paper]:
    """Parse a decoded DOAJ results page. Missing optional fields stay empty."""
    results = payload.get("results")
    if not isinstance(results, list):
        raise SourceError("DOAJ response is missing a results list")
    config = config or DoajConfig()

    papers = []
    for result in records(results):
        bib = mapping(result.get("bibjson"))
        title = text(bib.get("title"))
        source_id = text(result.get("id"))
        if not title or not source_id:
            continue
        year = text(bib.get("year"))
        if not _in_range(year, config):
            continue
        doi = _doi(bib)
        authors = []
        for entry in records(bib.get("author")):
            name = text(entry.get("name"))
            if not name:
                first, last = text(entry.get("firstname")), text(entry.get("lastname"))
                name = f"{first} {last}".strip()
            if name:
                authors.append(Author(name, text(entry.get("affiliation")) or None))
        links = [web_url(link.get("url")) for link in records(bib.get("link"))]
        links = [url for url in links if url]
        # Prefer a link that clearly points at a PDF.
        pdf_url = next((url for url in links if url.lower().endswith(".pdf")), "")
        landing = next((url for url in links if url != pdf_url), "")
        journal = text(mapping(bib.get("journal")).get("title"))
        # Paper has no dedicated venue field; the journal name belongs with the
        # other topical labels the brief and Zotero tags already carry.
        subjects = [journal] if journal else []
        for entry in records(bib.get("subject")):
            term = text(entry.get("term"))
            if term:
                subjects.append(term)
        papers.append(
            Paper(
                source="doaj",
                source_id=source_id,
                title=title,
                doi=doi,
                arxiv_id=normalize_arxiv_id(doi) if doi else "",
                abstract=text(bib.get("abstract")),
                authors=authors,
                categories=subjects,
                published=year,
                updated="",
                url=landing or (f"https://doi.org/{doi}" if doi else ""),
                pdf_url=pdf_url,
            )
        )
    if results and not papers:
        raise SourceError("DOAJ returned records without usable titles and identifiers")
    return papers


def fetch_doaj(config: DoajConfig) -> list[Paper]:
    """Return up to max_results articles. DOAJ pages with a simple offset."""
    if config.max_results < 1 or not 1 <= config.page_size <= 100:
        raise ValueError("DOAJ requires max_results >= 1 and page_size between 1 and 100")
    if config.from_date and config.to_date and config.from_date > config.to_date:
        raise ValueError("DOAJ from_date must be on or before to_date")
    query = config.query.strip() or "speech enhancement"

    papers = []
    page = 1
    while len(papers) < config.max_results:
        rows = min(config.page_size, config.max_results - len(papers))
        payload = _CLIENT.get(
            _URL + query.replace(" ", "%20"),
            {"pageSize": rows, "page": page},
            timeout=config.timeout,
            retries=config.retries,
            interval=1.0,
            user_agent=config.user_agent,
        )
        batch = parse_doaj(payload, config)
        papers.extend(batch)
        total = payload.get("total")
        if len(batch) < rows or not isinstance(total, int) or len(papers) >= total:
            break
        page += 1
    return papers[: config.max_results]
