import hashlib
import json
import re
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import pytest

from paper_radar.models import Author, Paper
from paper_radar.sinks.zotero import (
    ZoteroClient,
    ZoteroConfig,
    _reading_note_html,
    _refresh_reading_note_html,
)

TOKEN = "T" * 32
PDF = b"%PDF-1.4\n\xfe\x00\n%%EOF\n"
PDF_URL = "http://arxiv.org/pdf/2401.12345v2"
# arXiv advertises http, but the radar stores the TLS form.
PDF_URL_TLS = "https://arxiv.org/pdf/2401.12345v2"
CQLLECTION = "CQLLECT2"


class FakeZotero:
    def __init__(self):
        self.rows = {}
        self.version = 10
        self.requests = []
        self.failure = ""
        self.server_id = "fake-instance"
        self.download = PDF
        self.uploaded = b""

    def add(self, data):
        key = f"ITEM{len(self.rows) + 2222}"
        self.version += 1
        self.rows[key] = {"key": key, "version": self.version, "data": data}
        return self.rows[key]

    def dispatch(self, method, path, headers, body):
        parts = urlsplit(path)
        path = parts.path
        self.requests.append((method, path, dict(headers), body))
        if path == "/sample.pdf":
            assert headers.get("Authorization") is None
            assert headers.get("Zotero-Server-ID") is None
            return 200, self.download, {}
        if method == "GET":
            assert headers.get("Authorization") is None
            if path.endswith("/collections"):
                rows = [
                    {"key": key, "version": self.version, "data": {"name": key}}
                    for key in ["CQLLECT3", CQLLECTION]
                ]
            elif path.endswith("/items/top"):
                rows = [row for row in self.rows.values() if not row["data"].get("parentItem")]
            else:
                assert path.endswith("/children")
                parent = path.split("/")[-2]
                rows = [
                    row for row in self.rows.values() if row["data"].get("parentItem") == parent
                ]
            start = int(parse_qs(parts.query)["start"][0])
            return 200, rows[start : start + 1], {"Total-Results": str(len(rows))}
        assert method == "POST"
        assert headers.get("Zotero-Server-ID") == self.server_id
        if path.startswith("/api/local/uploads/"):
            assert headers.get("Authorization") is None
            assert headers.get("Content-Type") == "application/pdf"
            assert path.endswith(TOKEN)
            self.uploaded = body
            return 201, None, {}
        assert headers.get("Authorization") == "Bearer FakeLocalKey"
        if path.endswith("/file"):
            assert headers.get("If-None-Match") == "*"
            key = path.split("/")[-2]
            form = parse_qs(body.decode())
            if "upload" in form:
                if self.failure == "register":
                    return 503, None, {}
                assert form["upload"] == [TOKEN]
                assert self.uploaded == PDF
                self.rows[key]["data"]["md5"] = hashlib.md5(PDF, usedforsecurity=False).hexdigest()
                self.version += 1
                return 204, None, {}
            assert form["filename"] == ["paper.pdf"]
            assert form["filesize"] == [str(len(PDF))]
            assert form["md5"] == [hashlib.md5(PDF, usedforsecurity=False).hexdigest()]
            assert int(form["mtime"][0]) > 10_000_000_000
            return 200, {"url": f"http://untrusted.invalid/api/local/uploads/{TOKEN}",
                         "uploadKey": TOKEN}, {}
        assert path == "/api/users/0/items"
        assert headers.get("Content-Type") == "application/json"
        if int(headers.get("If-Unmodified-Since-Version")) != self.version:
            return 412, None, {}
        payload = json.loads(body)
        assert isinstance(payload, list) and len(payload) == 1
        entry = payload[0]
        if entry.get("itemType") == self.failure:
            return 200, {"failed": {"0": {"code": 500, "message": "FakeLocalKey"}}}, {}
        if "key" in entry:
            row = self.rows[entry.pop("key")]
            assert entry.pop("version") == row["version"]
            if self.failure == "conflict":
                return 412, None, {}
            row["data"].update(entry)
            self.version += 1
            row["version"] = self.version
        else:
            row = self.add(entry)
            if self.failure == "lost-response":
                return 503, None, {}
        return 200, {"successful": {"0": row}}, {}


@pytest.fixture
def zotero():
    fake = FakeZotero()

    class Handler(BaseHTTPRequestHandler):
        def handle_request(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            status, payload, headers = fake.dispatch(
                self.command, self.path, self.headers, body,
            )
            self.send_response(status)
            self.send_header("Zotero-Server-ID", fake.server_id)
            self.send_header("Last-Modified-Version", str(fake.version))
            for key, value in headers.items():
                self.send_header(key, value)
            if isinstance(payload, (list, dict)):
                self.send_header("Content-Type", "application/json")
                payload = json.dumps(payload).encode()
            if payload is not None:
                self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if payload is not None:
                self.wfile.write(payload)

        do_GET = do_POST = handle_request

        def log_message(self, fmt, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield fake, f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def paper(pdf=PDF_URL):
    return Paper(
        "arxiv", "2401.12345v2", "An Example Paper With a Long Title",
        authors=[Author("First Author")], categories=["eess.AS"],
        published="2024-01-03T00:00:00Z", url="https://arxiv.org/abs/2401.12345v2", pdf_url=pdf,
    )


@pytest.mark.parametrize(("advertised", "expected"), [
    ("http://arxiv.org/pdf/2401.12345v2", "https://arxiv.org/pdf/2401.12345v2"),
    ("https://arxiv.org/pdf/2401.12345v2", "https://arxiv.org/pdf/2401.12345v2"),
    ("http://example.org/paper.pdf", "http://example.org/paper.pdf"),
])
def test_linked_pdf_uses_tls_for_arxiv_hosts(zotero, advertised, expected):
    fake, url = zotero
    client = ZoteroClient(ZoteroConfig(url, local_key="FakeLocalKey"))
    result = client.sync_paper(paper(pdf=advertised), apply=True)
    assert result.pdf == "linked"
    link = [row["data"] for row in fake.rows.values()
            if row["data"].get("itemType") == "attachment"][0]
    assert link["url"] == expected


def test_existing_http_attachment_is_not_duplicated_by_https_writes(zotero):
    """A library written before the TLS change must not gain a second PDF."""
    fake, url = zotero
    parent = fake.add({"itemType": "preprint", "title": paper().title, "tags": [],
                       "collections": [], "extra": "arXiv: 2401.12345"})
    fake.add({"itemType": "attachment", "parentItem": parent["key"], "linkMode": "linked_url",
              "title": "PDF", "url": "http://arxiv.org/pdf/2401.12345v2",
              "contentType": "application/pdf", "tags": [{"tag": "paper-radar:pdf"}]})
    client = ZoteroClient(ZoteroConfig(url, local_key="FakeLocalKey"))
    result = client.sync_paper(paper(), apply=True)
    assert result.completed
    assert result.pdf == "linked"
    attachments = [row for row in fake.rows.values()
                   if row["data"].get("itemType") == "attachment"]
    assert len(attachments) == 1
    # The single POST is the parent tag update, never an attachment write.
    posts = [request for request in fake.requests if request[0] == "POST"]
    assert len(posts) == 1
    assert all(json.loads(body)[0].get("itemType") != "attachment"
               for _, _, _, body in posts if body)


def test_preview_pagination_and_apply(zotero):
    fake, url = zotero
    fake.add({"itemType": "journalArticle", "title": "Earlier Study"})
    fake.add({"itemType": "journalArticle", "title": "Another Study"})
    client = ZoteroClient(ZoteroConfig(url, local_key="FakeLocalKey", collection_key=CQLLECTION))
    assert "FakeLocalKey" not in repr(client.config)
    assert len(client.read_identifiers()) == 2
    assert [row["key"] for row in client.read_collections()] == ["CQLLECT3", CQLLECTION]

    options = {"tags": ("enhancement",), "classification": "keep", "note": "<test>\nSecond line"}
    preview = client.sync_paper(paper(), **options)
    assert preview.status == "preview"
    assert preview.actions == ("create_parent", "create_note", "link_pdf")
    assert not preview.completed
    assert all(method == "GET" for method, *_ in fake.requests)

    result = client.sync_paper(paper(), apply=True, **options)
    assert result.completed and result.pdf == "linked"
    parent, note, link = [row["data"] for row in list(fake.rows.values())[2:]]
    assert parent["itemType"] == "preprint"
    assert parent["archiveID"] == "arXiv:2401.12345"
    assert parent["collections"] == [CQLLECTION]
    assert parent["date"] == "2024-01-03"
    assert parent["creators"] == [{"creatorType": "author", "name": "First Author"}]
    assert parent["tags"] == [{"tag": tag} for tag in ("eess.AS", "enhancement", "keep")]
    assert note["parentItem"] == link["parentItem"] == result.item_key
    assert note["note"] == "<p>&lt;test&gt;<br>Second line</p>"
    assert link["url"] == PDF_URL_TLS
    assert link["linkMode"] == "linked_url"
    repeat = client.sync_paper(paper(), apply=True, **options)
    assert repeat.status == "unchanged" and repeat.pdf == "linked"
    assert sum(request[0] == "POST" for request in fake.requests) == 3


def test_reading_note_is_created_once_and_separate_from_analysis(zotero):
    fake, url = zotero
    client = ZoteroClient(ZoteroConfig(url, local_key="FakeLocalKey"))
    reading = "# Reading notes\n\n## Method\n- Causal encoder\n\n> AI assisted"
    preview = client.sync_paper(paper(), classification="library_review", reading_note=reading)
    assert preview.actions == ("create_parent", "create_reading_note", "link_pdf")
    assert all(method == "GET" for method, *_ in fake.requests)

    result = client.sync_paper(
        paper(), apply=True, classification="library_review", reading_note=reading,
    )
    assert result.completed
    reading_row = next(
        row for row in fake.rows.values()
        if any(tag["tag"] == "paper-radar:reading-note" for tag in row["data"].get("tags", []))
    )
    assert reading_row["data"]["parentItem"] == result.item_key
    assert "<h1>Reading notes</h1>" in reading_row["data"]["note"]
    assert "<li>Causal encoder</li>" in reading_row["data"]["note"]
    assert "<blockquote>AI assisted</blockquote>" in reading_row["data"]["note"]

    # Analysis and reading notes coexist; repeating does not duplicate either.
    analysis = client.sync_paper(
        paper(), apply=True, classification="library_review", note="analysis", reading_note=reading,
    )
    assert analysis.completed
    assert "create_note" in analysis.actions
    posts = sum(request[0] == "POST" for request in fake.requests)
    repeat = client.sync_paper(
        paper(), apply=True, classification="library_review", note="analysis", reading_note=reading,
    )
    assert repeat.status == "unchanged"
    assert sum(request[0] == "POST" for request in fake.requests) == posts
    assert Counter(row["data"]["itemType"] for row in fake.rows.values()) == {
        "preprint": 1, "note": 2, "attachment": 1,
    }


def _note_with_affiliations(summary="未找到可确认的作者单位。"):
    return (
        "# Reading notes\n\n- 来源：arxiv / 2401.12345v1\n- 作者：Yifan Cheng\n"
        "- 发布日期：2024-01-03\n- DOI：10.1234/example\n- arXiv：2401.12345\n"
        "- 链接：https://example.org/paper\n"
        "- 笔记模型：ecnu-max\n- 证据范围：仅依据摘要。\n\n"
        + (
            "## 作者单位统计\n\n" + summary + "\n\n"
            "- 已匹配 0 / 1 位作者；1 位未注明。\n"
            "- 统计口径：按单位去重并统计对应作者人数；单位缺失时不猜测。\n\n"
            "### 作者与单位\n\n- Yifan Cheng：未注明\n\n"
            if summary is not None else ""
        )
        + "## 一句话概括\n\n- 保留这段手工润色。\n"
    )


def test_reading_note_affiliation_refresh_preserves_other_edits(zotero):
    fake, url = zotero
    client = ZoteroClient(ZoteroConfig(url, local_key="FakeLocalKey", pdf_mode="skip"))
    old = _note_with_affiliations(None)
    assert client.sync_paper(paper(), apply=True, reading_note=old).completed
    key = next(
        key for key, row in fake.rows.items()
        if row["data"].get("itemType") == "note"
    )
    note = fake.rows[key]["data"]
    note["note"] = note["note"].replace(
        "<li>保留这段手工润色。</li>", "<li>手工润色后的概括。</li>",
    )
    before = note["note"]
    requests = len(fake.requests)

    updated = _note_with_affiliations("- Fish Audio：1 位作者\n- 已匹配 1 / 1 位作者；0 位未注明。")
    preview = client.sync_paper(
        paper(), apply=False, reading_note=updated, update_reading_note=True,
    )
    assert preview.actions == ("update_reading_note",)
    assert all(method == "GET" for method, *_ in fake.requests[requests:])
    applied = client.sync_paper(
        paper(), apply=True, reading_note=updated, update_reading_note=True,
    )
    assert applied.completed
    refreshed = fake.rows[key]["data"]["note"]
    assert "<li>Fish Audio：1 位作者</li>" in refreshed
    assert "<li>手工润色后的概括。</li>" in refreshed
    section = refreshed[
        refreshed.index("<h2>作者单位统计</h2>"):refreshed.index("<h2>一句话概括</h2>")
    ]
    without_affiliations = refreshed.replace(section, "")
    compact = before
    for label in ("来源", "作者", "发布日期", "DOI", "arXiv", "链接"):
        compact = re.sub(rf"<li>{label}：.*?</li>", "", compact)
    assert compact == without_affiliations
    assert client.sync_paper(
        paper(), apply=True, reading_note=updated, update_reading_note=True,
    ).status == "unchanged"

    # On the next run, both the compact header and manually edited affiliation
    # statistics are preserved.
    assert "DOI：10.1234/example" not in refreshed
    edited = refreshed.replace(
        "<li>Fish Audio：1 位作者</li>", "<li>Fish Audio：99 位作者</li>",
    )
    fake.rows[key]["data"]["note"] = edited
    preserved = client.sync_paper(
        paper(), apply=True, reading_note=updated, update_reading_note=True,
    )
    assert preserved.status == "unchanged"
    assert fake.rows[key]["data"]["note"] == edited


def test_affiliation_refresh_handles_escaped_markdown_link_notes():
    old = _note_with_affiliations(None).replace(
        "https://example.org/paper", "[原始页面](&lt;https://example.org/paper&gt;)",
    )
    html = _reading_note_html(old).replace(
        "<li>DOI：10.1234/example</li>", "<li>DOI：摘要未说明</li>",
    )
    generated = _note_with_affiliations(
        "- Fish Audio：18 位作者\n- 已匹配 1 / 1 位作者；0 位未注明。"
    )
    html = html.replace("<li>", "<li>\n").replace("</li>", "\n</li>")
    refreshed = _refresh_reading_note_html(html, generated)
    assert refreshed is not None
    assert "Fish Audio：18 位作者" in refreshed
    assert "<li>DOI：10.1234/example</li>" not in refreshed
    assert "<li>作者：Yifan Cheng</li>" not in refreshed
    assert "保留这段手工润色" in refreshed
    assert "作者与单位" in refreshed


@pytest.mark.parametrize("stored_doi", [
    "https://doi.org/10.1234/ABC?utm_source=export",
    "https://doi.org/10.1234/ABC#section",
])
def test_normalized_library_doi_prevents_duplicate_parent(zotero, stored_doi):
    fake, url = zotero
    row = fake.add({
        "itemType": "journalArticle", "title": "Original title", "DOI": stored_doi,
        "tags": [], "collections": [],
    })
    client = ZoteroClient(ZoteroConfig(url, local_key="FakeLocalKey"))
    candidate = Paper("crossref", "10.1234/abc", "Revised title", doi="10.1234/abc")
    result = client.sync_paper(candidate, apply=True)
    assert result.completed
    assert result.item_key == row["key"]
    assert len(fake.rows) == 1


def test_doi_update_conflict_and_title_review(zotero):
    fake, url = zotero
    row = fake.add({
        "itemType": "journalArticle", "title": "Different Title", "extra": "DOI: 10.1234/ABC",
        "tags": [{"tag": "existing", "type": 1}], "collections": ["CQLLECT3"],
    })
    client = ZoteroClient(ZoteroConfig(url, local_key="FakeLocalKey", collection_key=CQLLECTION))
    source = Paper("crossref", "10.1234/abc", paper().title, url="https://doi.org/10.1234/aBc")
    fake.failure = "conflict"
    conflict = client.sync_paper(source, apply=True, tags=("new",), note="analysis")
    assert conflict.http_status == 412 and not conflict.completed
    assert len(fake.rows) == 1
    fake.failure = ""
    result = client.sync_paper(source, apply=True, tags=("new",), note="analysis")
    assert result.completed and result.item_key == row["key"] and result.pdf == "missing"
    assert row["data"]["tags"] == [{"tag": "existing", "type": 1}, {"tag": "new"}]
    assert row["data"]["collections"] == ["CQLLECT3", CQLLECTION]
    candidate = client.sync_paper(
        Paper("openalex", "W1", "Different Title!"), apply=True, tags=("unsafe",),
    )
    assert candidate.status == "review" and candidate.candidates == (row["key"],)
    assert len(fake.rows) == 2


@pytest.mark.parametrize("failure", ["note", "lost-response"])
def test_retry_after_partial_write(zotero, failure):
    fake, url = zotero
    client = ZoteroClient(ZoteroConfig(url, local_key="FakeLocalKey"))
    fake.failure = failure
    source = Paper("openalex", "W1", "Source identifier without DOI")
    first = client.sync_paper(source, apply=True, note="analysis")
    assert first.status == "retryable" and not first.completed
    assert "FakeLocalKey" not in first.error
    fake.failure = ""
    assert client.sync_paper(source, apply=True, note="analysis").completed
    assert client.sync_paper(source, apply=True, note="analysis").status == "unchanged"
    assert Counter(row["data"]["itemType"] for row in fake.rows.values()) == {
        "journalArticle": 1, "note": 1,
    }


def test_stored_pdf_and_register_retry(zotero, monkeypatch):
    fake, url = zotero
    client = ZoteroClient(ZoteroConfig(url, local_key="FakeLocalKey", pdf_mode="store"))
    open_url = client._opener.open

    def route_pdf(request, **kwargs):
        if isinstance(request, str):
            assert request == "https://arxiv.org/pdf/2401.12345v2"
            request = url + "/sample.pdf"
        return open_url(request, **kwargs)

    monkeypatch.setattr(client._opener, "open", route_pdf)
    fake.download = b"<html>error</html>"
    failure = client.sync_paper(paper(), apply=True, note="analysis")
    assert failure.status == "retryable" and failure.pdf == "pending"
    assert len(fake.rows) == 2
    fake.download = PDF
    fake.failure = "register"
    pending = client.sync_paper(paper(), apply=True, note="analysis")
    assert pending.status == "retryable" and pending.pdf == "pending"
    assert len(fake.rows) == 3
    fake.failure = ""
    assert client.sync_paper(paper(), apply=True, note="analysis").pdf == "stored"
    requests = len(fake.requests)
    retry = client.sync_paper(paper(), apply=True, note="analysis")
    assert retry.status == "unchanged" and retry.pdf == "stored"
    assert len(fake.rows) == 3
    assert all(
        method == "GET" and path != "/sample.pdf" for method, path, *_ in fake.requests[requests:]
    )
    assert list(fake.rows.values())[-1]["data"]["linkMode"] == "imported_url"


def test_switching_pdf_mode_converts_instead_of_duplicating(zotero, monkeypatch):
    fake, url = zotero
    fake.download = PDF

    def routed(mode):
        client = ZoteroClient(ZoteroConfig(url, local_key="FakeLocalKey", pdf_mode=mode))
        open_url = client._opener.open

        def route_pdf(request, **kwargs):
            if isinstance(request, str) and request.startswith("https://arxiv.org/"):
                request = url + "/sample.pdf"
            return open_url(request, **kwargs)

        monkeypatch.setattr(client._opener, "open", route_pdf)
        return client

    assert routed("link").sync_paper(paper(), apply=True).pdf == "linked"
    assert routed("store").sync_paper(paper(), apply=True).pdf == "stored"
    repeat = routed("store").sync_paper(paper(), apply=True)
    assert repeat.status == "unchanged" and repeat.pdf == "stored"
    attachments = [row for row in fake.rows.values() if row["data"].get("url") == PDF_URL_TLS]
    assert len(attachments) == 1
    assert attachments[0]["data"]["linkMode"] == "imported_url"


@pytest.mark.parametrize("url", [
    "https://localhost:23119", "http://zotero.org", "http://localhost@evil.example",
    "http://localhost:23119/path", "http://localhost:23119?secret=value",
])
def test_destination_validation(url):
    with pytest.raises(ValueError, match="loopback HTTP origin"):
        ZoteroConfig(url)


def test_missing_local_key_prevents_write(zotero):
    fake, url = zotero
    client = ZoteroClient(ZoteroConfig(url))
    result = client.sync_paper(paper(), apply=True)
    assert result.status == "retryable"
    assert "local bearer key required" in result.error
    assert not fake.rows
    assert all(method == "GET" for method, *_ in fake.requests)


def test_changed_server_id_prevents_write(zotero):
    fake, url = zotero
    client = ZoteroClient(ZoteroConfig(url, local_key="FakeLocalKey"))
    assert client.sync_paper(paper()).status == "preview"
    fake.server_id = "replacement-instance"
    result = client.sync_paper(paper(), apply=True)
    assert result.status == "retryable" and result.http_status == 412
    assert all(method == "GET" for method, *_ in fake.requests)


def test_stored_pdf_size_limit_and_untrusted_origin(zotero, monkeypatch):
    fake, url = zotero
    client = ZoteroClient(ZoteroConfig(
        url, local_key="FakeLocalKey", pdf_mode="store", max_pdf_bytes=len(PDF) - 1,
    ))
    open_url = client._opener.open

    def route_pdf(request, **kwargs):
        if isinstance(request, str):
            assert request == "https://arxiv.org/pdf/2401.12345v2"
            request = url + "/sample.pdf"
        return open_url(request, **kwargs)

    monkeypatch.setattr(client._opener, "open", route_pdf)
    too_large = client.sync_paper(paper(), apply=True)
    assert too_large.status == "retryable" and "size limit" in too_large.error
    external = client.sync_paper(paper("https://unknown.invalid/paper.pdf"), apply=True)
    assert external.status == "retryable" and "direct arXiv PDF URL" in external.error
    assert len(fake.rows) == 1
