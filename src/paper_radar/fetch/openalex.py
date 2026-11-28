"""Fetch OpenAlex works. Anonymous access has a limited daily budget."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from ..models import Author, Paper
from ..state.identity import normalize_arxiv_id, normalize_doi, normalize_source_id
from ._metadata import mapping, records, text, web_url
from .http import JsonClient, SourceError

_CLIENT = JsonClient("OpenAlex")
_URL = "https://api.openalex.org/works"


@dataclass(frozen=True)
class OpenAlexConfig:
    query: str = ""
    from_date: date | None = None
    to_date: date | None = None
    max_results: int = 100
    page_size: int = 100
    api_key: str = field(default="", repr=False)
    timeout: float = 30.0
    retries: int = 2
    user_agent: str = "arxiv-zotero-radar/0.1"


def _abstract(index: object) -> str:
    positions = {}
    for word, offsets in mapping(index).items():
        if isinstance(word, str) and isinstance(offsets, list):
            for offset in offsets:
                if type(offset) is int and offset >= 0:
                    positions.setdefault(offset, word)
    return text(" ".join(positions[offset] for offset in sorted(positions)))


def parse_openalex(payload: dict) -> list[Paper]:
    """Parse a decoded works page. Missing optional fields become empty values."""
    works = payload.get("results")
    if not isinstance(works, list):
        raise SourceError("OpenAlex response is missing a works results list")

    papers = []
    for work in records(works):
        ids = mapping(work.get("ids"))
        source_id = normalize_source_id("openalex", text(work.get("id"))) or normalize_source_id(
            "openalex", text(ids.get("openalex"))
        )
        title = text(work.get("display_name")) or text(work.get("title"))
        if not source_id or not title:
            continue
        doi = normalize_doi(text(work.get("doi"))) or normalize_doi(text(ids.get("doi")))
        authors = []
        for authorship in records(work.get("authorships")):
            name = text(mapping(authorship.get("author")).get("display_name"))
            affiliations = [
                text(institution.get("display_name"))
                for institution in records(authorship.get("institutions"))
            ]
            if name:
                authors.append(Author(name, "; ".join(filter(None, affiliations)) or None))

        locations = [
            mapping(work.get("best_oa_location")),
            mapping(work.get("primary_location")),
            *records(work.get("locations")),
        ]
        landing = [web_url(location.get("landing_page_url")) for location in locations]
        pdf = [web_url(location.get("pdf_url")) for location in locations]
        arxiv_id = next(
            (
                value
                for url in [text(ids.get("arxiv")), *landing, *pdf, doi]
                if (value := normalize_arxiv_id(url))
            ),
            "",
        )
        papers.append(
            Paper(
                source="openalex",
                source_id=source_id,
                title=title,
                doi=doi,
                arxiv_id=arxiv_id,
                abstract=_abstract(work.get("abstract_inverted_index")),
                authors=authors,
                categories=[
                    name
                    for topic in records(work.get("topics"))
                    if (name := text(topic.get("display_name")))
                ],
                published=text(work.get("publication_date")),
                updated=text(work.get("updated_date")),
                url=next(filter(None, landing), f"https://openalex.org/{source_id}"),
                pdf_url=next(filter(None, pdf), ""),
            )
        )
    if works and not papers:
        raise SourceError("OpenAlex returned records without usable work IDs and titles")
    return papers


def fetch_openalex(config: OpenAlexConfig) -> list[Paper]:
    """Return up to max_results papers. Pass OPENALEX_API_KEY explicitly as api_key."""
    if config.max_results < 1 or not 1 <= config.page_size <= 100:
        raise ValueError("OpenAlex requires max_results >= 1 and page_size between 1 and 100")
    if config.from_date and config.to_date and config.from_date > config.to_date:
        raise ValueError("OpenAlex from_date must be on or before to_date")

    key = config.api_key.strip()
    if not key and config.max_results > config.page_size:
        raise SourceError(
            "OpenAlex cursor paging requires an API key. Set OPENALEX_API_KEY and pass "
            "it as api_key, or keep max_results within one page."
        )
    params: dict[str, str | int] = {}
    if config.query.strip():
        params["search"] = config.query.strip()
    filters = [
        f"{field_name}:{value.isoformat()}"
        for field_name, value in (
            ("from_publication_date", config.from_date),
            ("to_publication_date", config.to_date),
        )
        if value is not None
    ]
    if filters:
        params["filter"] = ",".join(filters)
    if key:
        params["cursor"] = "*"

    papers = []
    cursors = {"*"}
    remaining = config.max_results
    # Keep page size constant across the cursor, including the final request.
    params["per_page"] = min(config.page_size, remaining)
    while remaining > 0:
        try:
            payload = _CLIENT.get(
                _URL,
                params,
                timeout=config.timeout,
                retries=config.retries,
                interval=1.0,
                user_agent=config.user_agent,
                bearer_token=key,
            )
        except SourceError as error:
            if error.status in {401, 403, 429}:
                hint = (
                    "Check the API key and available quota."
                    if key
                    else "Anonymous access is limited. Configure OPENALEX_API_KEY."
                )
                raise SourceError(f"{error}. {hint}", status=error.status) from None
            raise
        papers.extend(parse_openalex(payload)[:remaining])
        count = len(payload["results"])
        remaining -= count
        cursor = text(mapping(payload.get("meta")).get("next_cursor"))
        if not key or not cursor or count == 0 or remaining <= 0:
            break
        if cursor in cursors:
            raise SourceError("OpenAlex repeated a pagination cursor")
        cursors.add(cursor)
        params["cursor"] = cursor
    return papers
