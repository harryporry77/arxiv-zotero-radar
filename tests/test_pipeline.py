import json
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from paper_radar import pipeline
from paper_radar.cli import main
from paper_radar.config import load_config
from paper_radar.fetch import arxiv, openalex
from paper_radar.models import Author, Paper
from paper_radar.notes import NoteResult
from paper_radar.pipeline import workflow_state
from paper_radar.scoring import ScoreResult
from paper_radar.sinks import json_out
from test_notes import SECTIONS
from test_zotero import zotero as zotero

ATOM = Path(__file__).with_name("fixtures") / "arxiv_sample.xml"


@pytest.fixture
def m5_model(monkeypatch):
    monkeypatch.setenv("M5_MODEL_KEY", "fake-model-key")
    mode = {"value": "ok", "requests": 0, "focus": [], "scores": (10, 10, 10)}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert self.path == "/v1/chat/completions"
            assert self.headers["Authorization"] == "Bearer fake-model-key"
            assert payload["model"] in {"ecnu-max", "test-model"}
            mode["requests"] += 1
            mode["focus"].append(json.loads(payload["messages"][-1]["content"])["focus"])
            if mode["value"] == "disconnect":
                self.close_connection = True
                return
            if mode["value"] == "unavailable":
                self.send_error(503, "body must stay out of reports")
                return
            scores = {
                name: {"score": value, "reason": f"{name} test reason"}
                for name, value in zip(
                    ("relevance", "transferable", "novelty"), mode["scores"], strict=True,
                )
            }
            content = "body must stay out of reports" if mode["value"] == "malformed" else (
                json.dumps(scores)
            )
            body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield mode, f"http://127.0.0.1:{server.server_port}/v1"
        finally:
            server.shutdown()
            thread.join()


def _settings(model_url, *, zotero_url="", collection="", model="ecnu-max",
              focus="speech", weight=0.8, library="users/0", pdf="skip"):
    text = (
        f'[llm]\nbase_url = "{model_url}"\napi_key_env = "M5_MODEL_KEY"\nmodel = "{model}"\n'
        f'[scoring]\nretries = 0\nfocus = "{focus}"\ntransferable_weight = {weight}\n'
    )
    if zotero_url:
        text += (
            f'[zotero]\nbase_url = "{zotero_url}"\ncollection_key = "{collection}"\n'
            f'library = "{library}"\npdf_mode = "{pdf}"\n'
        )
    return text


def _run(config, *flags):
    return main(["--config", str(config), "run", "--offline", str(ATOM), *flags])


def _report(tmp_path):
    return json.loads((tmp_path / "data/latest.json").read_text(encoding="utf-8"))


def test_notes_run_syncs_reading_note_with_paper(tmp_path, monkeypatch, zotero):
    fake, zotero_url = zotero
    monkeypatch.setenv("ZOTERO_LOCAL_API_KEY", "FakeLocalKey")
    monkeypatch.setenv("M5_MODEL_KEY", "fake-model-key")
    notes_by_source = {}

    def generate(paper, scoring, config, **kwargs):
        assert scoring.api_key == "fake-model-key"
        notes_by_source[paper.source_id] = SECTIONS
        return NoteResult(
            paper.source, paper.source_id, "generated", path="note.md", sections=SECTIONS,
        )

    monkeypatch.setattr(pipeline, "generate_note", generate)
    monkeypatch.setattr(pipeline, "score_papers", lambda papers, config, **kwargs: [
        ScoreResult(
            paper.source, paper.source_id, "scored", relevance=10, transferable=10,
            novelty=10, reasons={name: "test reason" for name in (
                "relevance", "transferable", "novelty",
            )}, composite=10, model=config.model,
        )
        for paper in papers
    ])
    config = tmp_path / "config.toml"
    config.write_text(_settings("http://127.0.0.1:1", zotero_url=zotero_url), encoding="utf-8")
    assert _run(config, "--score", "--notes", "--zotero", "--apply") == 0
    report = _report(tmp_path)
    assert report["pending"] == 0
    assert len(notes_by_source) == 2
    notes = [
        row["data"] for row in fake.rows.values()
        if row["data"].get("itemType") == "note"
        and any(tag["tag"] == "paper-radar:reading-note" for tag in row["data"].get("tags", []))
    ]
    assert len(notes) == 2
    for entry in report["processing"]:
        assert entry["note"]["status"] == "generated"
        assert entry["zotero"]["status"] == "applied"
        assert "create_reading_note" in entry["zotero"]["actions"]
    for note in notes:
        assert note["tags"] == [{"tag": "paper-radar:reading-note"}]
        assert "<h1>" in note["note"]
        assert note["parentItem"] in {
            row["key"] for row in fake.rows.values() if row["data"].get("itemType") == "preprint"
        }

    assert _run(config, "--score", "--notes", "--zotero", "--apply", "--reconsider") == 0
    assert len([
        row for row in fake.rows.values()
        if row["data"].get("itemType") == "note"
        and any(tag["tag"] == "paper-radar:reading-note" for tag in row["data"].get("tags", []))
    ]) == 2


@pytest.mark.parametrize("failure", ["malformed", "unavailable", "disconnect"])
def test_m5_pipeline_score_failure_is_reported_and_retryable(tmp_path, m5_model, failure):
    mode, url = m5_model
    config = tmp_path / "config.toml"
    config.write_text(_settings(url), encoding="utf-8")
    mode["value"] = failure
    assert _run(config, "--score", "--apply") == 1
    report = _report(tmp_path)
    assert report["pending"] == 2
    assert {entry["score"]["status"] for entry in report["processing"]} == {"error"}
    assert "body must stay out of reports" not in json.dumps(report)
    assert not (tmp_path / "data/state").exists()
    assert not (tmp_path / "data/score-cache").exists()
    mode["value"] = "ok"
    assert _run(config, "--score", "--apply") == 0
    assert mode["requests"] == 4
    assert _report(tmp_path)["pending"] == 0


def test_m5_pipeline_preview_apply_recovery_and_idempotence(
    tmp_path, monkeypatch, m5_model, zotero,
):
    fake, zotero_url = zotero
    mode, model_url = m5_model
    config = tmp_path / "config.toml"
    config.write_text(_settings(model_url, zotero_url=zotero_url), encoding="utf-8")
    monkeypatch.setenv("ZOTERO_LOCAL_API_KEY", "FakeLocalKey")
    flags = ["--score", "--zotero"]
    assert _run(config, *flags) == 0
    assert not fake.rows
    assert all(request[0] == "GET" for request in fake.requests)
    assert not (tmp_path / "data/state").exists()
    # Successful scores are cached even in preview so reruns do not pay twice;
    # the cache holds model output only, never library or completion state.
    assert len(list((tmp_path / "data/score-cache").glob("*.json"))) == 2
    assert {entry["status"] for entry in _report(tmp_path)["processing"]} == {"zotero_preview"}

    # Fail only the first note; the other representative can commit independently.
    dispatch = fake.dispatch
    failures = 1

    def fail_first_note(method, path, headers, body):
        nonlocal failures
        if method == "POST" and failures and json.loads(body)[0].get("itemType") == "note":
            failures -= 1
            fake.failure = "note"
            try:
                return dispatch(method, path, headers, body)
            finally:
                fake.failure = ""
        return dispatch(method, path, headers, body)

    monkeypatch.setattr(fake, "dispatch", fail_first_note)
    assert _run(config, *flags, "--apply") == 1
    assert [entry["status"] for entry in _report(tmp_path)["processing"]] == [
        "zotero_pending", "zotero_complete",
    ]
    assert len(fake.rows) == 3
    assert _run(config, *flags, "--apply") == 0
    assert [entry["status"] for entry in _report(tmp_path)["processing"]] == [
        "zotero_complete", "already_complete",
    ]
    assert Counter(
        bool(row["data"].get("parentItem")) for row in fake.rows.values()
    ) == {False: 2, True: 2}
    posts = sum(request[0] == "POST" for request in fake.requests)
    assert _run(config, *flags, "--apply") == 0
    assert sum(request[0] == "POST" for request in fake.requests) == posts
    # Two preview calls populate the cache, so the first apply reuses it and
    # the second apply is skipped by completion state entirely.
    assert mode["requests"] == 2

    files = [
        *(tmp_path / "data/state").glob("*.sqlite3"),
        *(tmp_path / "data/score-cache").glob("*.json"),
    ]
    before = {file: (file.read_bytes(), file.stat().st_mtime_ns) for file in files}
    for change in [{"collection": "CQLLECT2"}, {"focus": "audio"}, {"model": "test-model"},
                   {"weight": 0.6}, {"pdf": "link"}]:
        config.write_text(
            _settings(model_url, zotero_url=zotero_url, **change), encoding="utf-8",
        )
        assert _run(config, *flags) == 0
        assert all(
            entry["status"] == "zotero_preview" for entry in _report(tmp_path)["processing"]
        )
    config.write_text(
        _settings(model_url, zotero_url=zotero_url, library="groups/123"), encoding="utf-8",
    )
    assert _run(config, *flags) == 0
    assert any(path.startswith("/api/groups/123/") for _, path, _, _ in fake.requests)
    assert all(entry["status"] == "zotero_preview" for entry in _report(tmp_path)["processing"])

    config.write_text(_settings(model_url, zotero_url=zotero_url), encoding="utf-8")
    fake.server_id = "replacement-instance"
    assert _run(config, *flags) == 0
    assert all(entry["status"] == "zotero_preview" for entry in _report(tmp_path)["processing"])
    assert sum(request[0] == "POST" for request in fake.requests) == posts
    assert {file: (file.read_bytes(), file.stat().st_mtime_ns) for file in files} == before


def test_m5_pipeline_report_failure_leaves_completed_sink_retryable(
    tmp_path, monkeypatch, zotero,
):
    fake, url = zotero
    config = tmp_path / "config.toml"
    config.write_text(_settings("http://127.0.0.1:1", zotero_url=url), encoding="utf-8")
    monkeypatch.setenv("ZOTERO_LOCAL_API_KEY", "FakeLocalKey")
    write_latest = json_out._replace_text

    def fail_markdown(path, content):
        if path.suffix == ".md":
            raise OSError("intentional artifact failure")
        write_latest(path, content)

    monkeypatch.setattr(json_out, "_replace_text", fail_markdown)
    assert _run(config, "--zotero", "--apply") == 1
    assert len(fake.rows) == 2
    assert not (tmp_path / "data/state").exists()
    monkeypatch.setattr(json_out, "_replace_text", write_latest)
    assert _run(config, "--zotero", "--apply") == 0
    assert len(fake.rows) == 2
    assert [entry["zotero"]["status"] for entry in _report(tmp_path)["processing"]] == [
        "unchanged", "unchanged",
    ]


def test_m5_pipeline_persists_aliases_only_for_successful_representatives(
    tmp_path, monkeypatch, m5_model,
):
    mode, url = m5_model
    config = tmp_path / "config.toml"
    config.write_text(_settings(url) + "\n[sources.openalex]\nenabled = true\n", encoding="utf-8")
    success = Paper("arxiv", "2401.12345", "Strong matched title across sources", abstract="Valid")
    pending = Paper(
        "arxiv", "2401.12346", "Another long title across sources", authors=[Author("A")],
    )
    success_alias = Paper("openalex", "W123", "Different title", arxiv_id="2401.12345")
    pending_alias = Paper("openalex", "W456", pending.title, authors=[Author("A")])
    monkeypatch.setattr(arxiv, "fetch_arxiv", lambda config: [success, pending])
    monkeypatch.setattr(openalex, "fetch_openalex", lambda config: [success_alias, pending_alias])
    assert main(["--config", str(config), "run", "--score", "--apply"]) == 1
    report = _report(tmp_path)
    assert report["count"] == 4
    assert [entry["status"] for entry in report["processing"]] == [
        "reported", "score_pending", "reported", "score_pending",
    ]
    state = workflow_state(load_config(config), offline=False, score=True)
    # Probe by source IDs alone, removing linking metadata from this new discovery.
    aliases = [
        Paper("openalex", "W123", "Updated title"),
        Paper("openalex", "W456", "Different updated title"),
    ]
    assert state.unseen(aliases) == [aliases[1]]
    assert mode["requests"] == 1


def test_report_rounds_scores_like_the_brief(tmp_path, m5_model):
    """JSON must not show 7.6499999999999995 while the brief shows 7.65."""
    mode, url = m5_model
    # 9/8/7 reproduces the live ecnu-max result: unrounded composite is
    # 7.6499999999999995, which previously leaked into latest.json.
    mode["scores"] = (9, 8, 7)
    config = tmp_path / "config.toml"
    config.write_text(_settings(url), encoding="utf-8")
    assert _run(config, "--score") == 0
    report = _report(tmp_path)
    composites = [entry["score"]["composite"] for entry in report["processing"]]
    assert composites == [7.65, 7.65]
    raw = (tmp_path / "data/latest.json").read_text(encoding="utf-8")
    assert "7.6499999999999995" not in raw
    for entry in report["processing"]:
        assert entry["score"]["decision"] == "library_review"
        for name, expected in (("relevance", 9.0), ("transferable", 8.0), ("novelty", 7.0)):
            assert entry["score"][name] == expected


def test_pipeline_brief_explains_missing_and_skipped_pdf(
    tmp_path, monkeypatch, m5_model, zotero,
):
    fake, zotero_url = zotero
    mode, model_url = m5_model
    config = tmp_path / "config.toml"
    # The sample feed advertises a PDF only for the first entry.
    config.write_text(_settings(model_url, zotero_url=zotero_url), encoding="utf-8")
    monkeypatch.setenv("ZOTERO_LOCAL_API_KEY", "FakeLocalKey")
    assert _run(config, "--score", "--zotero") == 0
    markdown = (tmp_path / "data/latest.md").read_text(encoding="utf-8")
    assert "来源未提供 PDF" in markdown
    assert markdown.count("来源未提供 PDF") == 1

    config.write_text(_settings(model_url, zotero_url=zotero_url, pdf="skip"), encoding="utf-8")
    assert _run(config, "--score", "--zotero") == 0
    markdown = (tmp_path / "data/latest.md").read_text(encoding="utf-8")
    assert "来源未提供 PDF" in markdown
    # With pdf_mode=skip the paper that has a PDF is reported as skipped, not missing.
    statuses = [
        entry["zotero"]["pdf"] for entry in _report(tmp_path)["processing"]
    ]
    assert sorted(statuses) == ["missing", "skipped"]
    assert "PDF 按配置跳过" in markdown
    assert not fake.rows


@pytest.mark.parametrize("score", [False, True])
def test_pipeline_missing_abstract_writes_report(tmp_path, monkeypatch, score):
    config = tmp_path / "config.toml"
    config.write_text("", encoding="utf-8")
    monkeypatch.delenv("ECNU_API_KEY", raising=False)
    monkeypatch.setattr(arxiv, "fetch_arxiv", lambda config: [
        Paper("arxiv", "2401.12345", "Paper without an abstract", abstract=None),
    ])
    flags = ["--score"] if score else []
    assert main(["--config", str(config), "run", *flags]) == int(score)
    report = _report(tmp_path)
    assert report["count"] == 1
    assert report["pending"] == int(score)
    assert "摘要：不可用" in (tmp_path / "data/latest.md").read_text(encoding="utf-8")


def test_m5_pipeline_custom_focus_reaches_model_and_rotates_cache(tmp_path, m5_model):
    mode, url = m5_model
    config = tmp_path / "config.toml"
    focuses = ["材料疲劳与裂纹扩展", "材料表面腐蚀"]
    original = None
    for focus in focuses:
        config.write_text(_settings(url, focus=focus), encoding="utf-8")
        assert _run(config, "--score", "--apply") == 0
        report = _report(tmp_path)
        assert all(entry["score"]["status"] == "scored" for entry in report["processing"])
        if original is None:
            original = report["papers"]
        assert report["papers"] == original
    assert mode["focus"] == [focus for focus in focuses for _ in range(2)]
    assert len(list((tmp_path / "data/state").glob("*.sqlite3"))) == 2
    assert len(list((tmp_path / "data/score-cache").glob("*.json"))) == 4


@pytest.mark.parametrize(("score_value", "archived"), [
    (10, True),   # library_note
    (8, True),    # library_review (composite ~7.6)
    (7, False),   # brief
    (1, False),   # ignore
])
def test_only_actionable_scores_are_archived(tmp_path, m5_model, score_value, archived):
    """A brief-only or ignored paper must stay eligible for a later run."""
    mode, url = m5_model
    mode["scores"] = (score_value, score_value, score_value)
    config = tmp_path / "config.toml"
    config.write_text(_settings(url), encoding="utf-8")
    assert _run(config, "--score", "--apply") == 0
    first = _report(tmp_path)
    assert first["pending"] == 0

    state_files = list((tmp_path / "data/state").glob("*.sqlite3"))
    if archived:
        assert state_files, "an actionable score should be archived"
        assert _run(config, "--score", "--apply") == 0
        assert {e["status"] for e in _report(tmp_path)["processing"]} == {"already_complete"}
    else:
        assert not state_files, "a non-actionable score must not be archived"
        # It reappears on the next run...
        assert _run(config, "--score", "--apply") == 0
        second = _report(tmp_path)
        assert second["processing"][0]["status"] != "already_complete"
        # ...but the cached score means no second model call.
        assert mode["requests"] == 2


def test_reconsider_ignores_completion_state(tmp_path, m5_model):
    mode, url = m5_model
    mode["scores"] = (10, 10, 10)
    config = tmp_path / "config.toml"
    config.write_text(_settings(url), encoding="utf-8")
    assert _run(config, "--score", "--apply") == 0
    before = mode["requests"]
    assert _run(config, "--score", "--apply") == 0
    assert {e["status"] for e in _report(tmp_path)["processing"]} == {"already_complete"}
    assert mode["requests"] == before

    assert _run(config, "--score", "--apply", "--reconsider") == 0
    statuses = {e["status"] for e in _report(tmp_path)["processing"]}
    assert "already_complete" not in statuses
    # The cache still prevents a second paid call.
    assert mode["requests"] == before
