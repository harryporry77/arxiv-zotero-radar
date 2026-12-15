"""Preview or synchronize one paper through the Zotero desktop Local API."""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from dataclasses import dataclass, field, replace
from html import escape
from http.client import HTTPException
from ipaddress import ip_address
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from paper_radar.models import Paper, normalize_title
from paper_radar.state.identity import normalize_doi

_KEY = re.compile(r"[23456789ABCDEFGHIJKLMNPQRSTUVWXYZ]{8}")
_ARXIV = r"(?:\d{4}\.\d{4,5}|[a-z][a-z.\-]*/\d{7})(?:v\d+)?"
_NOTE_TAG = "paper-radar:analysis"
_READING_NOTE_TAG = "paper-radar:reading-note"
_PDF_TAG = "paper-radar:pdf"
_ARXIV_HOSTS = {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}


class ZoteroError(RuntimeError):
    """A sanitized local API or download failure."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True, slots=True)
class ZoteroConfig:
    base_url: str = "http://127.0.0.1:23119"
    library: str = "users/0"
    local_key: str = field(default="", repr=False)
    collection_key: str = ""
    pdf_mode: Literal["link", "store", "skip"] = "link"
    timeout: float = 15
    max_pdf_bytes: int = 25 * 1024 * 1024

    def __post_init__(self):
        try:
            parsed = urlsplit(self.base_url)
            port = parsed.port
            host = parsed.hostname
            local = host == "localhost" or bool(host and ip_address(host).is_loopback)
        except ValueError:
            raise ValueError("Zotero URL must be a loopback HTTP origin") from None
        if (
            not local or parsed.scheme != "http" or parsed.path not in {"", "/"}
            or parsed.username is not None or port == 0
            or re.search(r"[\s\\?#]", self.base_url)
        ):
            raise ValueError("Zotero URL must be a loopback HTTP origin")
        if not re.fullmatch(r"(?:users/[0-9]+|groups/[1-9][0-9]*)", self.library):
            raise ValueError("Invalid Zotero library path")
        if self.local_key and not re.fullmatch(r"[a-zA-Z0-9]+", self.local_key):
            raise ValueError("Invalid Zotero local bearer key")
        if self.collection_key and not _KEY.fullmatch(self.collection_key):
            raise ValueError("Invalid Zotero collection key")
        if self.pdf_mode not in {"link", "store", "skip"}:
            raise ValueError("Invalid Zotero PDF mode")
        if not math.isfinite(self.timeout) or self.timeout <= 0 or self.max_pdf_bytes <= 0:
            raise ValueError("Zotero timeout and PDF size limit must be positive")
        # Use a literal loopback address even when configured with localhost.
        if host == "localhost":
            host = "127.0.0.1"
        authority = f"[{host}]" if ":" in host else host
        object.__setattr__(self, "base_url", f"http://{authority}:{port or 80}")


@dataclass(frozen=True, slots=True)
class ZoteroIdentifier:
    key: str
    version: int
    doi: str
    arxiv_id: str
    title: str
    source_marker: str = ""


@dataclass(frozen=True, slots=True)
class ZoteroResult:
    status: Literal["preview", "applied", "unchanged", "review", "retryable"]
    item_key: str = ""
    candidates: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    pdf: Literal["missing", "skipped", "pending", "linked", "stored"] = "missing"
    error: str = ""
    http_status: int | None = None

    @property
    def completed(self) -> bool:
        return self.status in {"applied", "unchanged"}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _doi(value: str) -> str:
    return normalize_doi(value)


def _arxiv(value: str) -> str:
    value = re.sub(
        r"^(?:https?://(?:www\.|export\.)?arxiv\.org/(?:abs|pdf)/|arxiv:\s*)",
        "", value.strip().lower(),
    ).removesuffix(".pdf")
    return re.sub(r"v\d+$", "", value) if re.fullmatch(_ARXIV, value) else ""


def _object(row: dict) -> dict:
    if not isinstance(row, dict) or not isinstance(row.get("data"), dict):
        raise ZoteroError("Invalid Zotero object")
    key, version = row.get("key"), row.get("version")
    if (
        not isinstance(key, str) or not _KEY.fullmatch(key)
        or type(version) is not int or version < 0
    ):
        raise ZoteroError("Invalid Zotero object key or version")
    return row["data"]


def _identifier(row: dict) -> ZoteroIdentifier:
    data = _object(row)
    extra = data.get("extra", "")
    doi = _doi(data.get("DOI", "")) or _doi(data.get("url", ""))
    arxiv = _arxiv(data.get("url", "")) or _arxiv(data.get("archiveID", ""))
    marker = ""
    for line in extra.splitlines():
        label, _, value = line.partition(":")
        if label.strip().lower() == "doi":
            doi = doi or _doi(value)
        if label.strip().lower() in {"arxiv", "arxiv id", "arxivid"}:
            arxiv = arxiv or _arxiv(value)
        if label.strip().lower() == "paper radar source":
            marker = value.strip()
    return ZoteroIdentifier(row["key"], row["version"], doi, arxiv, data.get("title", ""), marker)


def _tls_url(url: str) -> str:
    """Return the https form for an arXiv host; leave other URLs untouched."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return url
    if parsed.scheme == "http" and parsed.hostname in _ARXIV_HOSTS:
        return urlunsplit(("https", parsed.hostname, parsed.path, parsed.query, ""))
    return url


def _same_pdf_url(left, right) -> bool:
    """Compare PDF URLs after normalizing arXiv http/https.

    A library may already hold an attachment written before the TLS change, so
    matching on the raw string would create a second attachment.
    """
    if not isinstance(left, str) or not isinstance(right, str) or not left or not right:
        return False
    return _tls_url(left) == _tls_url(right)


def _pdf_url(url: str):
    try:
        parsed = urlsplit(url)
        port = parsed.port
        if (
            parsed.scheme in {"https", "http"} and parsed.hostname
            and parsed.username is None and port != 0 and not re.search(r"[\s\\]", url)
        ):
            return parsed
    except ValueError:
        pass
    raise ZoteroError("Invalid PDF URL")


class ZoteroClient:
    def __init__(self, config: ZoteroConfig):
        self.config = config
        self.server_id = ""
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())
        self._library_path = f"/api/{config.library}"

    def _request(self, path, *, body=None, content_type="application/json",
                 preconditions=None, upload=False):
        headers = {"Zotero-API-Version": "3"}
        if self.server_id:
            headers["Zotero-Server-ID"] = self.server_id
        if body is not None:
            if not upload:
                if not self.server_id or not self.config.local_key:
                    raise ZoteroError("Zotero desktop instance ID and local bearer key required")
                headers["Authorization"] = f"Bearer {self.config.local_key}"
            headers["Content-Type"] = content_type
        headers.update(preconditions or {})
        request = Request(self.config.base_url + path, data=body, headers=headers)
        try:
            with self._opener.open(request, timeout=self.config.timeout) as response:
                server_id = response.headers.get("Zotero-Server-ID", "")
                if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", server_id):
                    raise ZoteroError("Zotero response is missing a valid instance ID")
                if self.server_id and server_id != self.server_id:
                    raise ZoteroError("Zotero desktop instance changed", 412)
                self.server_id = server_id
                kind = response.headers.get_content_type()
                return (
                    json.load(response) if kind == "application/json" else None,
                    response.headers,
                    response.status,
                )
        except HTTPError as exc:
            exc.close()
            raise ZoteroError(f"Zotero HTTP {exc.code}", exc.code) from None
        except (OSError, URLError, HTTPException, ValueError):
            raise ZoteroError("Zotero request failed or returned invalid JSON") from None

    @staticmethod
    def _header_int(headers, name):
        value = headers.get(name, "")
        if not re.fullmatch(r"[0-9]{1,20}", value):
            raise ZoteroError(f"Zotero response is missing a valid {name}")
        return int(value)

    def _pages(self, path):
        rows = []
        keys = set()
        version = None
        total = None
        while True:
            payload, headers, _ = self._request(
                f"{self._library_path}/{path}?start={len(rows)}&limit=100"
            )
            observed_version = self._header_int(headers, "Last-Modified-Version")
            observed_total = self._header_int(headers, "Total-Results")
            if version is not None and (version != observed_version or total != observed_total):
                raise ZoteroError("Zotero library changed during pagination", 412)
            version, total = observed_version, observed_total
            if not isinstance(payload, list) or len(rows) + len(payload) > total:
                raise ZoteroError("Invalid Zotero library page")
            for row in payload:
                _object(row)
                if row["key"] in keys:
                    raise ZoteroError("Zotero pagination returned a duplicate object")
                keys.add(row["key"])
            rows.extend(payload)
            if len(rows) == total:
                return rows, version
            if not payload:
                raise ZoteroError("Incomplete Zotero library page")

    def read_collections(self) -> list[dict]:
        return self._pages("collections")[0]

    def read_identifiers(self) -> list[ZoteroIdentifier]:
        return [_identifier(row) for row in self._pages("items/top")[0] if _bibliographic(row)]

    def _write(self, entry, version):
        payload, headers, _ = self._request(
            f"{self._library_path}/items",
            body=json.dumps([entry]).encode(),
            preconditions={"If-Unmodified-Since-Version": str(version)},
        )
        if not isinstance(payload, dict):
            raise ZoteroError("Invalid Zotero write response")
        successful = payload.get("successful", {})
        unchanged = payload.get("unchanged", {})
        failed = payload.get("failed", {})
        if not all(isinstance(entries, dict) for entries in (successful, unchanged, failed)):
            raise ZoteroError("Invalid Zotero write response")
        if "0" in failed:
            failure = failed["0"]
            if not isinstance(failure, dict):
                raise ZoteroError("Invalid Zotero write failure")
            code = failure.get("code")
            code = code if type(code) is int and 400 <= code <= 599 else None
            raise ZoteroError(f"Zotero rejected the item write (HTTP {code or 'unknown'})", code)
        updated = successful.get("0")
        key = updated.get("key") if isinstance(updated, dict) else unchanged.get("0")
        if not isinstance(key, str) or not _KEY.fullmatch(key) or (entry.get("key", key) != key):
            raise ZoteroError("Zotero did not confirm the item write")
        return key, self._header_int(headers, "Last-Modified-Version")

    def sync_paper(
        self, paper: Paper, *, apply: bool = False, tags: tuple[str, ...] = (),
        classification: str = "", note: str = "", reading_note: str = "",
        update_reading_note: bool = False,
    ) -> ZoteroResult:
        """Check the live library and optionally write the proposed changes for one paper."""
        result = ZoteroResult("preview")
        try:
            doi = _doi(getattr(paper, "doi", "") or "") or _doi(paper.url)
            arxiv = _arxiv(getattr(paper, "arxiv_id", "") or "") or _arxiv(paper.url)
            if paper.source == "arxiv":
                arxiv = arxiv or _arxiv(paper.source_id)
            marker = ""
            if paper.source and paper.source_id:
                marker = hashlib.sha256(f"{paper.source}\0{paper.source_id}".encode()).hexdigest()
            title = normalize_title(paper.title)
            if not title or (not doi and not arxiv and not marker):
                return replace(result, status="review", error="Insufficient paper identity")
            rows, version = self._pages("items/top")
            index = [(_identifier(row), row) for row in rows if _bibliographic(row)]
            exact = [
                (identity, row) for identity, row in index
                if (doi and doi == identity.doi) or (arxiv and arxiv == identity.arxiv_id)
                or (marker and marker == identity.source_marker)
            ]
            candidates = tuple(
                identity.key for identity, _ in index
                if len(title) >= 12 and normalize_title(identity.title) == title
            )
            if len(exact) > 1 or (not exact and candidates):
                keys = tuple(identity.key for identity, _ in exact) or candidates
                return replace(result, status="review", candidates=keys)
            if exact:
                identity, row = exact[0]
                result = replace(result, item_key=identity.key)
                if (doi and identity.doi and doi != identity.doi) or (
                    arxiv and identity.arxiv_id and arxiv != identity.arxiv_id
                ):
                    return replace(result, status="review", candidates=(identity.key,))

            pdf = "missing" if not paper.pdf_url else "pending"
            if pdf == "pending" and self.config.pdf_mode == "skip":
                pdf = "skipped"
            result = replace(result, pdf=pdf)
            collection = self.config.collection_key
            if collection and not any(row["key"] == collection for row in self.read_collections()):
                raise ZoteroError("Configured Zotero collection was not found")
            children = []
            if exact:
                children, child_version = self._pages(f"items/{result.item_key}/children")
                if child_version != version:
                    raise ZoteroError("Zotero library changed during planning", 412)
            child_data = [(row["key"], row["version"], _object(row)) for row in children]
            parent_tags = list(dict.fromkeys([
                *paper.categories, *tags, *([classification] if classification else [])
            ]))
            parent_change = (
                _parent_update(row, parent_tags, collection) if exact
                else _parent(paper, doi, arxiv, marker, parent_tags, collection)
            )
            create_note = note.strip() and not any(
                data.get("itemType") == "note" and _has_tag(data, _NOTE_TAG)
                for _, _, data in child_data
            )
            reading_note = reading_note.strip()
            reading_note_update = None
            for key, row_version, data in child_data:
                if (
                    data.get("itemType") == "note"
                    and _has_tag(data, _READING_NOTE_TAG)
                    and isinstance(data.get("note"), str)
                ):
                    if reading_note_update is not None:
                        raise ZoteroError("Multiple reading notes require manual review")
                    reading_note_update = (key, row_version, data)
            create_reading_note = reading_note and reading_note_update is None
            reading_note_changed = False
            if reading_note and reading_note_update is not None and update_reading_note:
                key, row_version, data = reading_note_update
                html = _refresh_reading_note_html(data["note"], reading_note)
                if html is not None:
                    reading_note_update = (key, row_version, {**data, "note": html})
                    reading_note_changed = True
            pdf_target = None  # (key, version, needs_link_mode_conversion)
            if pdf == "pending":
                # Compare normalized URLs so a stored http attachment still matches
                # a source that advertises https, and vice versa.
                for key, row_version, child in child_data:
                    if child.get("itemType") != "attachment":
                        continue
                    stored = child.get("linkMode") in {"imported_url", "imported_file"}
                    if not _same_pdf_url(child.get("url"), paper.pdf_url):
                        # Remember the radar's own stored attachment so a later mode
                        # switch reuses it instead of creating a second one.
                        if stored and _has_tag(child, _PDF_TAG) and pdf_target is None:
                            pdf_target = (key, row_version, False)
                        continue
                    if stored:
                        if child.get("md5") and child.get("contentType") == "application/pdf":
                            pdf = "stored"
                            pdf_target = (key, row_version, False)
                            break
                        if _has_tag(child, _PDF_TAG):
                            pdf_target = (key, row_version, False)
                    elif child.get("linkMode") == "linked_url":
                        if self.config.pdf_mode == "link":
                            pdf = "linked"
                        elif _has_tag(child, _PDF_TAG) and pdf_target is None:
                            # Convert the radar's linked attachment in place rather than
                            # leaving two attachments pointing at the same PDF URL.
                            pdf_target = (key, row_version, True)
            actions = []
            if parent_change:
                actions.append("update_parent" if exact else "create_parent")
            if create_note:
                actions.append("create_note")
            if create_reading_note:
                actions.append("create_reading_note")
            elif reading_note_changed:
                actions.append("update_reading_note")
            if pdf == "pending":
                actions.append(f"{self.config.pdf_mode}_pdf")
            result = replace(result, actions=tuple(actions), pdf=pdf)
            if apply is not True:
                return result
            if parent_change:
                key, version = self._write(parent_change, version)
                result = replace(result, item_key=key)
            if create_note:
                _, version = self._write({
                    "itemType": "note", "parentItem": result.item_key,
                    "note": "<p>" + escape(note.strip()).replace("\n", "<br>") + "</p>",
                    "tags": [{"tag": _NOTE_TAG}],
                }, version)
            if create_reading_note:
                _, version = self._write({
                    "itemType": "note", "parentItem": result.item_key,
                    "note": _reading_note_html(reading_note),
                    "tags": [{"tag": _READING_NOTE_TAG}],
                }, version)
            elif "update_reading_note" in actions:
                key, row_version, data = reading_note_update
                _, version = self._write({
                    "key": key, "version": row_version,
                    "note": data["note"],
                }, version)
            if pdf == "pending":
                pdf = self._attach(paper.pdf_url, result.item_key, pdf_target, version)
                result = replace(result, pdf=pdf)
            return replace(result, status="applied" if actions else "unchanged")
        except ZoteroError as exc:
            return replace(result, status="retryable", error=str(exc), http_status=exc.status)
        except (TypeError, AttributeError, ValueError, KeyError, IndexError):
            # Malformed library data must be a retryable report, not a crashed run.
            return replace(result, status="retryable", error="Zotero library data was malformed")

    def _attach(self, url, parent, target, version):
        parsed = _pdf_url(url)
        store = self.config.pdf_mode == "store"
        data = self._download(parsed) if store else b""
        if target is None:
            key, _ = self._write({
                "itemType": "attachment", "parentItem": parent,
                "linkMode": "imported_url" if store else "linked_url",
                # arXiv advertises http links; store the TLS form so the attachment
                # matches what the downloader uses and skips a redirect.
                "title": "PDF", "url": _tls_url(url), "contentType": "application/pdf",
                "tags": [{"tag": _PDF_TAG}],
            }, version)
        else:
            key, row_version, convert = target
            if convert:
                # A linked attachment cannot hold a stored file: change its mode first.
                _, version = self._write(
                    {"key": key, "version": row_version, "linkMode": "imported_url"}, version
                )
        if not store:
            return "linked"
        path = f"{self._library_path}/items/{key}/file"
        guard = {"If-None-Match": "*"}
        form = "application/x-www-form-urlencoded"
        payload, _, _ = self._request(
            path, content_type=form, preconditions=guard,
            body=urlencode({
                "md5": hashlib.md5(data, usedforsecurity=False).hexdigest(),
                "filename": "paper.pdf", "filesize": len(data),
                "mtime": time.time_ns() // 1_000_000, "contentType": "application/pdf",
            }).encode(),
        )
        if not isinstance(payload, dict):
            raise ZoteroError("Invalid Zotero file authorization response")
        if payload.get("exists") == 1:
            return "stored"
        token = payload.get("uploadKey", "")
        if not isinstance(token, str) or not re.fullmatch(r"[a-zA-Z0-9]{32}", token):
            raise ZoteroError("Invalid Zotero upload token")
        upload_path = f"/api/local/uploads/{token}"
        # Use the verified instance origin and token, never a server-supplied URL.
        if not str(payload.get("url", "")).endswith(upload_path):
            raise ZoteroError("Invalid Zotero upload endpoint")
        _, _, status = self._request(
            upload_path, body=data, content_type="application/pdf", upload=True,
        )
        if status != 201:
            raise ZoteroError("Zotero did not stage the PDF")
        _, _, status = self._request(
            path, body=urlencode({"upload": token}).encode(),
            content_type=form, preconditions=guard,
        )
        if status != 204:
            raise ZoteroError("Zotero did not register the PDF")
        return "stored"

    def _download(self, parsed):
        if (
            parsed.hostname not in _ARXIV_HOSTS or parsed.port not in {None, 443}
            or not re.fullmatch(rf"/pdf/{_ARXIV}(?:\.pdf)?", parsed.path, flags=re.I)
        ):
            raise ZoteroError("Stored PDF downloads require a direct arXiv PDF URL")
        # Atom entries can advertise http; downloads always use TLS.
        url = urlunsplit(("https", parsed.hostname, parsed.path, "", ""))
        limit = self.config.max_pdf_bytes
        deadline = time.monotonic() + self.config.timeout
        data = bytearray()
        try:
            with self._opener.open(url, timeout=self.config.timeout) as response:
                if response.status != 200:
                    raise ZoteroError("PDF download did not return a complete file")
                declared = response.headers.get("Content-Length")
                if declared is not None and int(declared) > limit:
                    raise ZoteroError("PDF exceeds configured size limit")
                while True:
                    if time.monotonic() >= deadline:
                        raise ZoteroError("PDF download exceeded its time limit")
                    chunk = response.read1(min(65536, limit + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > limit:
                        raise ZoteroError("PDF exceeds configured size limit")
                if declared is not None and len(data) != int(declared):
                    raise ZoteroError("PDF download returned an incomplete body")
        except HTTPError as exc:
            exc.close()
            raise ZoteroError(f"PDF download HTTP {exc.code}", exc.code) from None
        except (OSError, URLError, HTTPException, ValueError):
            raise ZoteroError("PDF download failed") from None
        if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
            raise ZoteroError("Download did not contain a complete PDF")
        return bytes(data)


_AFFILIATION_HEADING = "作者单位统计"
_AFFILIATION_END = "作者与单位"


def _compact_note_header(existing: str) -> str | None:
    """Remove the duplicated bibliography from notes created before v0.2 headers.

    Only exact metadata rows are removed. Author/unit mappings, the evidence
    statement, the disclaimer, and all body content remain untouched.
    """
    if existing.count("<h1>") != 1:
        return None
    end = existing.find("<h2>", existing.find("</h1>"))
    if end < 0:
        return None
    header, rest = existing[:end], existing[end:]
    for label in ("来源", "作者", "发布日期", "DOI", "arXiv", "链接"):
        header, count = re.subn(
            rf"<li>\s*{label}：.*?</li>", "", header, flags=re.DOTALL,
        )
        if count != 1:
            return None
    return header + rest


def _refresh_reading_note_html(existing: str, generated: str) -> str | None:
    """Migrate legacy headers and add a missing affiliation section if needed.

    Manual affiliation sections are preserved. Header migration only removes
    metadata rows duplicated by the Zotero parent item.
    """
    compact = _compact_note_header(existing)
    current = compact if compact is not None else existing
    if "作者单位统计" not in current and "作者与单位" not in current:
        start = generated.find("## " + _AFFILIATION_HEADING + "\n")
        end = generated.find("### " + _AFFILIATION_END + "\n")
        if start < 0 or end < 0:
            return compact
        section_end = generated.find("\n## ", end + 1)
        section = generated[start:section_end if section_end >= 0 else len(generated)]
        insert_at = current.find("<h2>")
        if insert_at < 0:
            return compact
        current = current[:insert_at] + _reading_note_html(section) + "\n" + current[insert_at:]
    return current if current != existing else None


def _reading_note_html(markdown: str) -> str:
    """Render the note's simple Markdown as escaped Zotero note HTML."""
    blocks = []
    paragraph = []
    items = []

    def flush_paragraph():
        if paragraph:
            blocks.append("<p>" + "<br>".join(escape(line) for line in paragraph) + "</p>")
            paragraph.clear()

    def flush_items():
        if items:
            blocks.append("<ul>" + "".join(f"<li>{escape(item)}</li>" for item in items) + "</ul>")
            items.clear()

    for raw in markdown.splitlines():
        line = raw.strip()
        if line.startswith("- "):
            flush_paragraph()
            items.append(line[2:].strip())
            continue
        flush_items()
        if not line:
            flush_paragraph()
        elif line.startswith("#"):
            flush_paragraph()
            level = min(len(line) - len(line.lstrip("#")), 6)
            text = line[level:].strip()
            if text:
                blocks.append(f"<h{level}>{escape(text)}</h{level}>")
        elif line.startswith(">"):
            flush_paragraph()
            blocks.append("<blockquote>" + escape(line[1:].strip()) + "</blockquote>")
        else:
            paragraph.append(line)
    flush_items()
    flush_paragraph()
    return "\n".join(blocks) or "<p></p>"


def _bibliographic(row):
    return _object(row).get("itemType") not in {"note", "attachment", "annotation"}


def _has_tag(data, tag):
    tags = data.get("tags")
    # Zotero data from an older or hand-edited library can be malformed; ignore it.
    return isinstance(tags, list) and any(
        isinstance(entry, dict) and entry.get("tag") == tag for entry in tags
    )


def _parent_update(row, tags, collection):
    data = _object(row)
    changes = {}
    additions = [{"tag": tag} for tag in tags if tag.strip() and not _has_tag(data, tag)]
    if additions:
        changes["tags"] = [*data.get("tags", []), *additions]
    current = data.get("collections", [])
    if collection and collection not in current:
        changes["collections"] = [*current, collection]
    if changes:
        # Omitting itemType also prevents a deleted version-zero item from being recreated.
        return {"key": row["key"], "version": row["version"], **changes}
    return {}


def _parent(paper, doi, arxiv, marker, tags, collection):
    entry = {
        "itemType": "preprint" if arxiv else "journalArticle",
        "title": paper.title, "abstractNote": paper.abstract,
        "url": paper.url, "date": paper.published[:10],
        "creators": [
            {"creatorType": "author", "name": author.name}
            for author in paper.authors if author.name
        ],
        "tags": [{"tag": tag} for tag in tags if tag.strip()],
        "collections": [collection] if collection else [],
    }
    if doi:
        entry["DOI"] = doi
    extra = []
    if arxiv:
        entry.update(repository="arXiv", archiveID=f"arXiv:{arxiv}")
        extra.append(f"arXiv: {arxiv}")
    if marker:
        extra.append(f"Paper Radar Source: {marker}")
    if extra:
        entry["extra"] = "\n".join(extra)
    return entry
