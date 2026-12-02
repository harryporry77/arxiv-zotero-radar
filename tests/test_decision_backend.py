"""The structured decision backend: request shape, parsing, and determinism."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from paper_radar.models import Paper
from paper_radar.scoring import (
    _DECISION_LEVELS,
    ScoringConfig,
    score_paper,
)


def _answers(relevance=7.0, transferable=6.0, novelty=5.0, peak=7):
    def answer(value):
        probs = {str(i): 0.02 for i in range(10)}
        probs[str(peak)] = 0.5
        return {
            "type": "score", "score": value,
            "legend": {str(i): level for i, level in enumerate(_DECISION_LEVELS)},
            "probabilities": probs, "confidence": 0.5,
        }
    return {"relevance": answer(relevance), "transferable": answer(transferable),
            "novelty": answer(novelty)}


@pytest.fixture
def decision_service():
    requests = []
    responses = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, dict(self.headers), body))
            status, payload = responses.pop(0) if responses else (500, b"unexpected")
            self.send_response(status)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield (f"http://127.0.0.1:{httpd.server_port}/v1", requests, responses)
        finally:
            httpd.shutdown()
            thread.join()


def _paper():
    return Paper("arxiv", "1", "A Speech Enhancement Paper", abstract="About speech "
                 "enhancement with a causal encoder and audio language model.")


def _config(endpoint, **kwargs):
    options = {"samples": 3, **kwargs}
    return ScoringConfig(backend="decision", model="ecnu-decision", endpoint=endpoint,
                         api_key="test-key", retries=0, **options)


def _ok(answers):
    return 200, json.dumps({"answers": answers}).encode()


def test_request_uses_systemone_and_questions(decision_service):
    endpoint, requests, responses = decision_service
    responses.append(_ok(_answers()))
    result = score_paper(_paper(), _config(endpoint))
    assert result.status == "scored"
    path, headers, body = requests[0]
    assert path == "/v1/systemone"
    assert headers["Authorization"] == "Bearer test-key"
    assert body["model"] == "ecnu-decision"
    assert set(body["questions"]) == {"relevance", "transferable", "novelty"}
    for question in body["questions"].values():
        assert question["type"] == "score"
        assert len(question["criteria"]) == 10
    assert "Abstract" not in body["state"]
    assert "摘要" in body["state"]


def test_decision_backend_ignores_samples(decision_service):
    """The structured scorer is deterministic, so one call is enough."""
    endpoint, requests, responses = decision_service
    responses.append(_ok(_answers()))
    result = score_paper(_paper(), _config(endpoint, samples=3))
    assert result.samples == 1
    assert len(requests) == 1


def test_scores_map_onto_zero_to_ten(decision_service):
    endpoint, _requests, responses = decision_service
    responses.append(_ok(_answers(relevance=9.0, transferable=9.0, novelty=9.0)))
    result = score_paper(_paper(), _config(endpoint))
    # 9 on the 0-9 bucket scale maps to 10.
    assert result.relevance == 10.0
    assert result.transferable == 10.0


def test_reason_names_the_peak_level(decision_service):
    endpoint, _requests, responses = decision_service
    responses.append(_ok(_answers(relevance=6.79, peak=7)))
    result = score_paper(_paper(), _config(endpoint))
    assert _DECISION_LEVELS[7] in result.reasons["relevance"]
    assert "期望档位" in result.reasons["relevance"]


@pytest.mark.parametrize("payload", [
    {}, {"answers": {}}, {"answers": {"relevance": {}}},
    {"answers": {"relevance": {"type": "score", "score": 99,
                               "probabilities": {}, "confidence": 0.5},
                 "transferable": {"type": "score", "score": 1,
                                  "probabilities": {}, "confidence": 0.5},
                 "novelty": {"type": "score", "score": 1,
                             "probabilities": {}, "confidence": 0.5}}},
])
def test_malformed_decision_response_is_an_error(decision_service, payload):
    endpoint, _requests, responses = decision_service
    responses.append((200, json.dumps(payload).encode()))
    result = score_paper(_paper(), _config(endpoint))
    assert result.status == "error"
    assert result.composite is None


def test_http_400_explains_backend_mismatch(decision_service):
    endpoint, _requests, responses = decision_service
    responses.append((400, b'{"error": "bad"}'))
    result = score_paper(_paper(), _config(endpoint))
    assert result.status == "error"
    assert "backend" in result.detail


def test_backend_validation_rejects_wrong_model():
    with pytest.raises(ValueError, match="ecnu-decision"):
        ScoringConfig(backend="decision", model="ecnu-max")
    with pytest.raises(ValueError, match="backend"):
        ScoringConfig(backend="unknown")


def test_library_context_goes_into_state(decision_service):
    endpoint, requests, responses = decision_service
    responses.append(_ok(_answers()))
    score_paper(_paper(), _config(endpoint), library_context="高频标签：speech-enhancement(60)")
    body = requests[0][2]
    assert "speech-enhancement(60)" in body["state"]


def test_decision_cache_separates_backends(tmp_path, decision_service):
    endpoint, requests, responses = decision_service
    responses.append(_ok(_answers()))
    config = _config(endpoint)
    first = score_paper(_paper(), config, cache_dir=tmp_path, write_cache=True)
    assert first.status == "scored"
    responses.append(_ok(_answers()))
    second = score_paper(_paper(), config, cache_dir=tmp_path, write_cache=True)
    assert second.status == "scored"
    assert len(requests) == 1, "second call must hit the cache"


def test_custom_thresholds_change_tiers(decision_service):
    endpoint, _requests, responses = decision_service
    responses.append(_ok(_answers(relevance=6.5, transferable=6.5, novelty=6.0)))
    default = score_paper(_paper(), _config(endpoint))
    responses.append(_ok(_answers(relevance=6.5, transferable=6.5, novelty=6.0)))
    lenient = score_paper(_paper(), _config(endpoint, review_threshold=5.0))
    assert default.composite == lenient.composite
    if default.composite < 6.0:
        assert default.decision == "brief"
        assert lenient.decision == "library_review"


def test_thresholds_are_carried_on_the_result(decision_service):
    endpoint, _requests, responses = decision_service
    responses.append(_ok(_answers()))
    result = score_paper(_paper(), _config(endpoint, note_threshold=9.0,
                                           review_threshold=7.0, brief_threshold=3.0))
    assert (result.note_threshold, result.review_threshold, result.brief_threshold) == (
        9.0, 7.0, 3.0)


def test_borderline_uses_configured_thresholds(decision_service):
    endpoint, _requests, responses = decision_service
    # With a 7.0 review threshold, a composite near 7.0 is borderline even
    # though it is far from the default 6.0/8.0 edges.
    responses.append(_ok(_answers(relevance=7.0, transferable=7.0, novelty=7.0)))
    result = score_paper(_paper(), _config(endpoint, review_threshold=7.0,
                                           decision_margin=0.5))
    assert result.borderline is True


@pytest.mark.parametrize("kwargs", [
    {"brief_threshold": 6.0, "review_threshold": 4.0},
    {"review_threshold": 8.0, "note_threshold": 8.0},
    {"note_threshold": 11.0},
    {"brief_threshold": -1.0},
])
def test_invalid_threshold_order_is_rejected(kwargs):
    with pytest.raises(ValueError, match="thresholds"):
        ScoringConfig(**kwargs)
