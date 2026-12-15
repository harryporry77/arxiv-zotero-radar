import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from paper_radar.models import Author, Paper
from paper_radar.notes import NotesConfig, generate_note, render_note
from paper_radar.scoring import ScoringConfig

SECTIONS = {
    "summary": "论文提出一种流式语音增强方法。",
    "research_question": "如何在低延迟下结合音频语言模型。",
    "method": "摘要描述了因果编码器与音频语言模型的耦合。",
    "key_findings": ["方法支持流式处理。", "摘要未说明具体数据集。"],
    "contributions": ["将语言模型引入流式增强。"],
    "limitations": "摘要未说明充分性验证。",
    "takeaways": "可借鉴因果编码器的设计。",
    "questions": ["真实设备上的能耗如何？"],
}


def paper():
    return Paper(
        "arxiv", "2401.12345v1", "A [Test] Paper: Streaming *Enhancement*",
        abstract="A test abstract with explicit method details.",
        authors=[], published="2024-01-03", url="https://arxiv.org/abs/2401.12345v1",
        doi="10.5555/test", arxiv_id="2401.12345v1",
    )


def scoring(endpoint="https://invalid.example"):
    return ScoringConfig(endpoint=endpoint, api_key="test-key")


class NoteServer:
    def __init__(self):
        self.requests = []
        self.response = {"choices": [{"message": {"content": json.dumps(SECTIONS)}}]}
        self.status = 200

    def dispatch(self, method, body, headers):
        self.requests.append((method, body, dict(headers)))
        return self.status, self.response, {}


@pytest.fixture
def note_server():
    fake = NoteServer()

    class Handler(BaseHTTPRequestHandler):
        def handle_request(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            status, payload, headers = fake.dispatch(self.command, body, self.headers)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            for key, value in headers.items():
                self.send_header(key, value)
            data = json.dumps(payload).encode()
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_POST = handle_request

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield fake, f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join()


def test_generate_note_and_cache(note_server, tmp_path):
    fake, endpoint = note_server
    output, cache = tmp_path / "notes", tmp_path / "cache"
    config = scoring(endpoint)
    notes = NotesConfig()
    first = generate_note(paper(), config, notes, endpoint=endpoint,
                          output_dir=output, cache_dir=cache, write_cache=True)
    assert first.completed
    assert len(fake.requests) == 1
    assert "A [Test] Paper" not in first.path  # URL-safe filename, not raw Markdown.
    content = (output / first.path.split("/")[-1]).read_text(encoding="utf-8")
    assert "# A \\[Test\\] Paper: Streaming \\*Enhancement\\*" in content
    assert "笔记正文仅依据标题、摘要与元数据" in content and "AI 辅助生成" in content
    assert "作者单位如已补充，则来自首页 PDF 或元数据" in content
    assert "## 原始摘要" in content
    payload = json.loads(fake.requests[0][1])
    assert payload["model"] == "ecnu-max"
    assert json.loads(payload["messages"][1]["content"])["paper"]["abstract"]
    assert "test-key" in fake.requests[0][2]["Authorization"]
    second = generate_note(paper(), config, notes, endpoint=endpoint,
                           output_dir=output, cache_dir=cache, write_cache=False)
    assert second.completed
    assert len(fake.requests) == 1  # successful cache reuse


def test_note_missing_key_or_abstract(tmp_path):
    config = ScoringConfig(api_key="")
    missing = paper()
    missing.abstract = ""
    result = generate_note(missing, config, NotesConfig(), endpoint="https://invalid.example",
                           output_dir=tmp_path)
    assert result.status == "skipped"
    no_key = generate_note(paper(), config, NotesConfig(), endpoint="https://invalid.example",
                           output_dir=tmp_path)
    assert no_key.status == "error" and "密钥" in no_key.detail
    assert not list(tmp_path.rglob("*.md"))


def test_note_max_limit_skips_after_first(note_server, tmp_path):
    _, endpoint = note_server
    output, cache = tmp_path / "notes", tmp_path / "cache"
    first = generate_note(paper(), scoring(endpoint), NotesConfig(), endpoint=endpoint,
                          output_dir=output, cache_dir=cache, write_cache=True, limit=1)
    assert first.completed
    second = generate_note(paper(), scoring(endpoint), NotesConfig(), endpoint=endpoint,
                           output_dir=output, cache_dir=cache, write_cache=True, limit=0)
    assert second.status == "skipped"
    assert len(list(output.glob("*.md"))) == 1


def test_note_invalid_response_and_http_failure(note_server, tmp_path):
    fake, endpoint = note_server
    fake.response = {"choices": [{"message": {"content": "not json"}}]}
    result = generate_note(paper(), scoring(endpoint), NotesConfig(),
                           endpoint=endpoint, output_dir=tmp_path)
    assert result.status == "error" and "JSON" in result.detail
    fake.status = 429
    result = generate_note(paper(), scoring(endpoint), NotesConfig(retries=0),
                           endpoint=endpoint, output_dir=tmp_path)
    assert result.status == "error" and "429" in result.detail


def test_note_config_validation():
    for kwargs in ({"timeout": 0}, {"retries": 6}, {"max_notes": -1},
                   {"retry_backoff": 10, "max_retry_delay": 1}, {"min_interval": 301}):
        with pytest.raises(ValueError):
            NotesConfig(**kwargs)


@pytest.mark.parametrize("changed", [
    {"limitations": ["局限一", "局限二"], "takeaways": ["借鉴一"]},
    {"key_findings": "发现一\n发现二", "contributions": "贡献一\n- 贡献二"},
    {"questions": "问题一"},
])
def test_note_normalizes_string_list_drift(changed):
    from paper_radar.notes import _validated_sections

    payload = {**SECTIONS, **changed}
    normalized = _validated_sections(payload)
    for name in changed:
        value = normalized[name]
        assert isinstance(value, str if name in {"limitations", "takeaways"} else list)
        if isinstance(value, list):
            assert all(isinstance(item, str) and item.strip() for item in value)


@pytest.mark.parametrize("bad", [{"summary": []}, {"questions": []}, {"method": None},
                                 {"contributions": [""]}])
def test_note_still_rejects_invalid_sections(bad):
    from paper_radar.notes import _validated_sections

    with pytest.raises(ValueError):
        _validated_sections({**SECTIONS, **bad})


def test_render_note_missing_metadata():
    value = paper()
    value.title = ""
    value.authors = []
    value.published = ""
    value.doi = ""
    value.arxiv_id = ""
    value.url = ""
    rendered = render_note(value, SECTIONS, model="test-model")
    assert "# 标题不可用" in rendered
    assert "笔记模型：test-model" in rendered


def test_render_note_does_not_repeat_bibliographic_header():
    value = paper()
    value.authors = [Author("Example Author", "Fish Audio")]
    rendered = render_note(value, SECTIONS, model="test-model")
    for metadata in (
        "- 来源：", "- 作者：", "- 发布日期：", "- DOI：", "- arXiv：", "- 链接：",
        "https://arxiv.org/", "10.5555/test", "2401.12345", "2024-01-03",
    ):
        assert metadata not in rendered
    assert rendered.count("Fish Audio") == 2  # institution count and author mapping
