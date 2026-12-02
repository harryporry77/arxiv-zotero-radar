"""Library-context and decision-reason behaviour."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from paper_radar.library_context import LibraryInterest, read_library_interest
from paper_radar.scoring import ScoreResult


@pytest.fixture
def fake_library():
    items = [
        {"key": "AAAA2222", "version": 1, "data": {
            "title": "Speech Enhancement With Band-split RNN", "date": "2023-05-01",
            "tags": [{"tag": "speech-enhancement"}, {"tag": "paper-radar:pdf"}],
            "abstractNote": "SECRET ABSTRACT TEXT"}},
        {"key": "BBBB3333", "version": 1, "data": {
            "title": "Consistency Flow Matching", "date": "2025-02-01",
            "tags": [{"tag": "flow-matching"}], "abstractNote": "ANOTHER SECRET"}},
    ]
    collections = [{"key": "CQLLECT2", "version": 1, "data": {"name": "音频 / 语音"}}]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/api/users/0/collections"):
                payload = collections
            else:
                payload = items
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{httpd.server_port}/api/users/0"
        finally:
            httpd.shutdown()
            thread.join()


def test_summary_uses_tags_titles_collections_but_no_abstracts(fake_library):
    interest = read_library_interest(fake_library)
    assert interest.total == 2
    assert ("speech-enhancement", 1) in interest.tags
    # Radar's own bookkeeping tags are not interest evidence.
    assert all(not name.startswith("paper-radar:") for name, _ in interest.tags)
    assert "音频 / 语音" in interest.collections
    summary = interest.summary()
    assert "Speech Enhancement With Band-split RNN" in summary
    assert "SECRET ABSTRACT TEXT" not in summary
    assert "ANOTHER SECRET" not in summary


def test_summary_lists_newest_titles_first(fake_library):
    interest = read_library_interest(fake_library)
    assert interest.titles[0] == "Consistency Flow Matching"


def _scored(**overrides):
    base = dict(
        source="arxiv", source_id="1", status="scored", model="m",
        relevance=10, transferable=9, novelty=8,
        reasons={"relevance": "r", "transferable": "t", "novelty": "n"},
        composite=9.0,
    )
    base.update(overrides)
    return ScoreResult(**base)


def test_decision_reason_shows_the_arithmetic():
    reason = _scored().decision_reason()
    assert "9.00" in reason
    assert "max(" in reason
    assert "入库并生成笔记" in reason


def test_decision_reason_names_the_leading_dimension():
    # Transferability times 0.8 dominates: 0.8 * 10 = 8 > relevance 3.
    result = _scored(relevance=3, transferable=10, novelty=10, composite=8.0)
    assert "方法可迁移性" in result.decision_reason()
    assert "新颖度未参与取高值" in result.decision_reason()


def test_decision_reason_mentions_borderline_and_samples():
    reason = _scored(composite=7.6, borderline=True, samples=3).decision_reason()
    assert "贴近档位边界" in reason
    assert "3 次采样" in reason


def test_decision_reason_on_unscored_result():
    result = ScoreResult("arxiv", "1", "error", detail="boom")
    assert "无法判断档位" in result.decision_reason()


def test_library_context_enters_request_and_cache_key(tmp_path):
    """The same paper with and without library context must not share a cache entry."""
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(body)
            scores = {name: {"score": 5, "reason": "ok"}
                      for name in ("relevance", "transferable", "novelty")}
            payload = json.dumps(
                {"choices": [{"message": {"content": json.dumps(scores)}}]}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            from paper_radar.models import Paper
            from paper_radar.scoring import ScoringConfig, score_paper

            config = ScoringConfig(
                endpoint=f"http://127.0.0.1:{httpd.server_port}/v1",
                api_key="k", retries=0, timeout=30,
            )
            paper = Paper("arxiv", "1", "A Title", abstract="An abstract about speech.")
            cache = tmp_path / "cache"

            first = score_paper(paper, config, cache_dir=cache, write_cache=True)
            assert first.status == "scored"
            assert "library" not in json.loads(requests[0]["messages"][1]["content"])
            assert "researcher's own library" not in requests[0]["messages"][0]["content"]

            context = LibraryInterest(
                total=2, tags=(("speech-enhancement", 2),),
                titles=("Speech Enhancement With Band-split RNN",),
                collections=("音频",),
            ).summary()
            second = score_paper(paper, config, cache_dir=cache, write_cache=True,
                                 library_context=context)
            assert second.status == "scored"
            assert len(requests) == 2, "context must not reuse the plain cache entry"
            sent = json.loads(requests[1]["messages"][1]["content"])
            assert "speech-enhancement" in sent["library"]
            assert "own library" in requests[1]["messages"][0]["content"]
        finally:
            httpd.shutdown()
            thread.join()


def test_decision_reason_is_readable_sentences():
    """Sentences must be separated; a missing period ran two clauses together."""
    reason = _scored().decision_reason()
    assert ")。" in reason
    assert "主导维度" in reason
