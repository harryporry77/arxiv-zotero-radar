"""Stable identifiers and conservative duplicate matching."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from ..models import Paper

_DOI = re.compile(r"10\.[0-9]{4,}/\S+")
_ARXIV = re.compile(r"(\d{4}\.\d{4,5}|[a-z][a-z0-9.-]*/\d{7})(v[1-9]\d*)?")


def normalize_doi(value: str) -> str:
    value = value.strip()
    if value.lower().startswith(("https://", "http://")):
        try:
            url = urlsplit(value)
        except ValueError:
            return ""
        if url.hostname not in {"doi.org", "dx.doi.org"} or url.username is not None:
            return ""
        # Decode URL paths once; query/fragment are URL decorations only.
        value = unquote(url.path.removeprefix("/"))
    else:
        value = re.sub(r"^doi:\s*", "", value, flags=re.I)
    # Raw DOI suffixes may contain punctuation, %, ? and #. Preserve them so
    # distinct identifiers stay distinct and normalization remains idempotent.
    value = value.casefold()
    return value if _DOI.fullmatch(value) else ""


def normalize_arxiv_id(value: str, *, keep_version: bool = False) -> str:
    value = value.strip().casefold()
    if value.startswith(("https://", "http://")):
        try:
            url = urlsplit(value)
        except ValueError:
            return ""
        if url.hostname not in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
            return ""
        prefix, _, value = url.path.lstrip("/").partition("/")
        if prefix not in {"abs", "pdf", "html"}:
            return ""
        value = value.removesuffix(".pdf")
    value = value.removeprefix("arxiv:").strip()
    if value.startswith("10.48550/arxiv."):
        value = value.removeprefix("10.48550/arxiv.")
    match = _ARXIV.fullmatch(value)
    if match is None:
        return ""
    return match[0] if keep_version else match[1]


def normalize_source_id(source: str, value: str) -> str:
    source = source.strip().casefold()
    if source == "arxiv":
        return normalize_arxiv_id(value, keep_version=True)
    if source == "crossref":
        return normalize_doi(value)
    if source == "openalex":
        value = re.sub(
            r"^https?://(?:api\.)?openalex\.org/(?:works/)?", "", value.strip(), flags=re.I
        )
        return value.upper() if re.fullmatch(r"[wW][0-9]+", value) else ""
    return value.strip()


def _words(value: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold()))


@dataclass(frozen=True)
class Identity:
    source: str
    source_id: str
    doi: str
    arxiv_id: str
    title: str
    first_author: str

    @classmethod
    def from_paper(cls, paper: Paper) -> Identity:
        source = paper.source.strip().casefold()
        source_id = normalize_source_id(source, paper.source_id)
        doi = normalize_doi(paper.doi) or (source_id if source == "crossref" else "")
        arxiv_id = (
            normalize_arxiv_id(paper.arxiv_id)
            or (normalize_arxiv_id(source_id) if source == "arxiv" else "")
            or normalize_arxiv_id(paper.url)
            or (normalize_arxiv_id(doi) if doi.startswith("10.48550/arxiv.") else "")
        )
        title = _words(paper.title)
        if len(title.split()) < 4 or len(title.replace(" ", "")) < 20:
            title = ""
        return cls(
            source,
            source_id,
            doi,
            arxiv_id,
            title,
            _words(paper.authors[0].name) if paper.authors else "",
        )

    def strong_keys(self) -> list[tuple[str, str, str]]:
        keys = []
        if self.doi:
            keys.append(("doi", "", self.doi))
        if self.arxiv_id:
            keys.append(("arxiv", "", self.arxiv_id))
        if self.source and self.source_id:
            keys.append(("source", self.source, self.source_id))
        return keys

    def title_key(self) -> tuple[str, str, str] | None:
        if self.title and self.first_author:
            return ("title", self.first_author, self.title)
        return None

    def title_matches(self, other: Identity) -> bool:
        return (
            self.source != other.source
            and self.title_key() is not None
            and self.title_key() == other.title_key()
            and (not self.doi or not other.doi or self.doi == other.doi)
            and (not self.arxiv_id or not other.arxiv_id or self.arxiv_id == other.arxiv_id)
        )
