"""Fetch works from Crossref's public or polite REST API pool."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from urllib.parse import quote

from ..models import Author, Paper
from ..state.identity import normalize_arxiv_id, normalize_doi
from ._metadata import is_pdf, mapping, markup_text, records, text, web_url
from .http import JsonClient, SourceError

_CLIENT = JsonClient("Crossref")
_URL = "https://api.crossref.org/works"


@dataclass(frozen=True)
class CrossrefConfig:
    query: str = ""
    from_date: date | None = None
    to_date: date | None = None
    max_results: int = 100
    page_size: int = 100
    mailto: str = field(default="", repr=False)
    timeout: float = 30.0
    retries: int = 2
    user_agent: str = "arxiv-zotero-radar/0.1"


def _date_parts(value: object) -> str:
    parts = mapping(value).get("date-parts")
    if not isinstance(parts, list) or not parts or not isinstance(parts[0], list):
        return ""
    first = parts[0]
    if not 1 <= len(first) <= 3 or any(type(part) is not int for part in first):
        return ""
    try:
        validated = date(*(first + [1] * (3 - len(first))))
    except (ValueError, OverflowError):
        return ""
    return validated.isoformat()[: (4, 7, 10)[len(first) - 1]]


def parse_crossref(payload: dict) -> list[Paper]:
    """Parse a decoded works page. Partial dates retain their original precision."""
    message = mapping(payload.get("message"))
    items = message.get("items")
    if payload.get("status") not in (None, "ok") or not isinstance(items, list):
        raise SourceError("Crossref response is missing a successful works items list")

    papers = []
    for work in records(items):
        doi = normalize_doi(text(work.get("DOI")))
        titles = work.get("title")
        title = (
            next((value for item in titles if (value := markup_text(item))), "")
            if (isinstance(titles, list))
            else ""
        )
        if not doi or not title:
            continue
        authors = []
        for entry in records(work.get("author")):
            name = text(entry.get("name")) or text(
                f"{text(entry.get('given'))} {text(entry.get('family'))}"
            )
            affiliations = [text(item.get("name")) for item in records(entry.get("affiliation"))]
            if name:
                authors.append(Author(name, "; ".join(filter(None, affiliations)) or None))

        # DOI suffix punctuation is identifier data, not URL query/fragment syntax.
        url = web_url(work.get("URL")) or f"https://doi.org/{quote(doi, safe='/')}"
        pdf_url = ""
        for link in records(work.get("link")):
            href = web_url(link.get("URL"))
            mime = text(link.get("content-type")).lower().split(";", 1)[0].strip()
            if href and (mime == "application/pdf" or (not mime and is_pdf(href))):
                pdf_url = href
                break
        arxiv_id = (
            normalize_arxiv_id(url)
            or normalize_arxiv_id(pdf_url)
            or (normalize_arxiv_id(doi) if doi.startswith("10.48550/arxiv.") else "")
        )
        subjects = work.get("subject")
        papers.append(
            Paper(
                source="crossref",
                source_id=doi,
                title=title,
                doi=doi,
                arxiv_id=arxiv_id,
                abstract=markup_text(work.get("abstract")),
                authors=authors,
                categories=[value for item in subjects if (value := text(item))]
                if isinstance(subjects, list)
                else [],
                published=next(
                    (
                        value
                        for name in ("published", "published-online", "published-print", "issued")
                        if (value := _date_parts(work.get(name)))
                    ),
                    "",
                ),
                updated=text(mapping(work.get("indexed")).get("date-time")),
                url=url,
                pdf_url=pdf_url,
            )
        )
    if items and not papers:
        raise SourceError("Crossref returned records without usable DOIs and titles")
    return papers


def fetch_crossref(config: CrossrefConfig) -> list[Paper]:
    """Return up to max_results papers. A valid mailto opts into the polite pool."""
    if config.max_results < 1 or not 1 <= config.page_size <= 1000:
        raise ValueError("Crossref requires max_results >= 1 and page_size between 1 and 1000")
    if config.from_date and config.to_date and config.from_date > config.to_date:
        raise ValueError("Crossref from_date must be on or before to_date")

    interval = 1.0
    rows = min(config.page_size, config.max_results)
    params: dict[str, str | int] = {"rows": rows, "cursor": "*"}
    if config.query.strip():
        params["query.bibliographic"] = config.query.strip()
    if config.mailto.strip():
        params["mailto"] = config.mailto.strip()
    filters = [
        f"{field_name}:{value.isoformat()}"
        for field_name, value in (
            ("from-pub-date", config.from_date),
            ("until-pub-date", config.to_date),
        )
        if value is not None
    ]
    if filters:
        params["filter"] = ",".join(filters)

    papers = []
    remaining = config.max_results
    while remaining > 0:
        payload = _CLIENT.get(
            _URL,
            params,
            timeout=config.timeout,
            retries=config.retries,
            interval=interval,
            user_agent=config.user_agent,
        )
        papers.extend(parse_crossref(payload)[:remaining])
        count = len(payload["message"]["items"])
        remaining -= count
        cursor = text(payload["message"].get("next-cursor"))
        # Crossref can reuse the same cursor token while advancing its server-side position.
        if count < rows or not cursor:
            break
        params["cursor"] = cursor
    return papers
