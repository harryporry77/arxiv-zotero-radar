import json
from pathlib import Path
from urllib.error import HTTPError

import pytest

from paper_radar.cli import main
from paper_radar.fetch import arxiv, crossref, openalex
from paper_radar.fetch.http import SourceError
from paper_radar.models import Paper

ATOM = Path(__file__).with_name("fixtures") / "arxiv_sample.xml"


@pytest.fixture
def m5_cli_workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ECNU_API_KEY", raising=False)
    monkeypatch.delenv("ZOTERO_LOCAL_API_KEY", raising=False)

    def unexpected(*args, **kwargs):
        pytest.fail("unexpected live source request")

    monkeypatch.setattr(arxiv, "fetch_arxiv", unexpected)
    monkeypatch.setattr(openalex, "fetch_openalex", unexpected)
    monkeypatch.setattr(crossref, "fetch_crossref", unexpected)
    return tmp_path


def _latest(workspace):
    return json.loads((workspace / "data/latest.json").read_text(encoding="utf-8"))


def test_m5_cli_offline_reports_and_fetch_compatibility(m5_cli_workspace):
    workspace = m5_cli_workspace
    cfg = workspace / "config.toml"
    cfg.write_text("[sources.openalex]\nenabled = true\n[sources.crossref]\nenabled = true\n")
    assert main(["--config", str(cfg), "fetch", "--offline", str(ATOM)]) == 0
    fetched = _latest(workspace)
    assert set(fetched) == {"generated_at", "count", "papers"}
    assert fetched["count"] == 2
    for _ in range(2):
        assert main(["--config", str(cfg), "run", "--offline", str(ATOM)]) == 0
    reported = _latest(workspace)
    assert reported["papers"] == fetched["papers"]
    assert {entry["score"]["status"] for entry in reported["processing"]} == {"unscored"}
    for name, expected in (("*.json", 3), ("*.md", 2)):
        assert len(list((workspace / "data/runs").glob(name))) == expected
    latest_md = (workspace / "data/latest.md").read_text(encoding="utf-8")
    assert latest_md.count("状态：未评分") == 2
    assert not (workspace / "data/state").exists()
    assert not (workspace / "data/score-cache").exists()


def test_m5_cli_missing_model_reports_unscored_pending(m5_cli_workspace, monkeypatch):
    workspace = m5_cli_workspace
    monkeypatch.delenv("M5_TEST_MODEL_KEY", raising=False)
    (workspace / "config.local.toml").write_text('[llm]\napi_key_env = "M5_TEST_MODEL_KEY"')
    assert main(["run", "--offline", str(ATOM), "--score", "--apply"]) == 1
    reported = _latest(workspace)
    assert reported["pending"] == 2
    assert all(
        entry["score"]["status"] == "unscored" and "M5_TEST_MODEL_KEY" in entry["score"]["detail"]
        for entry in reported["processing"]
    )
    assert not (workspace / "data/state").exists()
    assert not (workspace / "data/score-cache").exists()


def test_m5_cli_source_failure_keeps_healthy_candidate(m5_cli_workspace, monkeypatch, capsys):
    workspace = m5_cli_workspace
    (workspace / "config.toml").write_text(
        '[sources.openalex]\nenabled = true\nquery = "speech"\n'
        '[sources.crossref]\nenabled = true\nfrom_date = 2025-01-01\n'
        'to_date = "2025-01-31"\n'
    )

    def arxiv_error(config):
        raise HTTPError("https://invalid.example/?secret=fake", 503, "private URL", {}, None)

    def openalex_error(config):
        assert config.query == "speech"
        assert config.api_key == "fake-integration-key"
        raise SourceError("do not publish this error body", status=429)

    def crossref_healthy(config):
        assert config.from_date.isoformat() == "2025-01-01"
        assert config.to_date.isoformat() == "2025-01-31"
        return [Paper("crossref", "10.5555/m5", "Healthy metadata record")]

    monkeypatch.setenv("OPENALEX_API_KEY", "fake-integration-key")
    monkeypatch.setattr(arxiv, "fetch_arxiv", arxiv_error)
    monkeypatch.setattr(openalex, "fetch_openalex", openalex_error)
    monkeypatch.setattr(crossref, "fetch_crossref", crossref_healthy)
    assert main(["run", "--apply"]) == 1
    output = _latest(workspace)
    assert output["count"] == 1
    assert output["processing"][0]["status"] == "reported"
    assert set(output["source_errors"]) == {"arxiv", "openalex"}
    markdown = (workspace / "data/latest.md").read_text(encoding="utf-8")
    errors = capsys.readouterr().err
    for content in (markdown, errors, json.dumps(output)):
        assert "503" in content and "429" in content
        assert "invalid.example" not in content and "publish this" not in content
        assert "fake-integration-key" not in content
    (workspace / "config.toml").write_text(
        '[sources.openalex]\nenabled = true\nquery = "audio"\n'
        '[sources.crossref]\nenabled = true\nfrom_date = 2025-01-01\n'
        'to_date = "2025-01-31"\n'
    )
    monkeypatch.setattr(openalex, "fetch_openalex", lambda config: [])
    assert main(["run", "--apply"]) == 1  # arXiv still fails.
    assert _latest(workspace)["processing"][0]["status"] == "reported"
    assert len(list((workspace / "data/state").glob("*.sqlite3"))) == 2


@pytest.mark.parametrize(
    ("config_text", "expected"),
    [
        ("[scoring\n", "配置格式无效"),
        ('[search]\nlookback_days = "3"', "search.lookback_days"),
        ("[sources]\narxiv = false", "sources.arxiv"),
        ('[zotero]\nbase_url = "https://secret@remote.invalid"', "loopback"),
    ],
)
def test_m5_cli_bad_config_has_clean_exit(m5_cli_workspace, capsys, config_text, expected):
    config = m5_cli_workspace / "config.toml"
    config.write_text(config_text, encoding="utf-8")
    assert main(["run", "--offline", str(ATOM)]) == 1
    err = capsys.readouterr().err
    assert expected in err
    assert "Traceback" not in err and "secret@remote.invalid" not in err


def test_m5_cli_malformed_xml_has_clean_exit(m5_cli_workspace, capsys):
    path = m5_cli_workspace / "bad.xml"
    path.write_text("<feed>private-error-content")
    assert main(["run", "--offline", str(path)]) == 1
    err = capsys.readouterr().err
    assert "UTF-8 Atom XML" in err
    assert "Traceback" not in err and "private-error-content" not in err
    assert _latest(m5_cli_workspace)["count"] == 0


def test_cli_apply_uses_saved_zotero_credential(m5_cli_workspace, monkeypatch, capsys):
    from paper_radar.config import load_config
    from paper_radar.pipeline import _connect_zotero
    from paper_radar.sinks.zotero import ZoteroClient
    from paper_radar.zotero_auth import save_credential

    workspace = m5_cli_workspace
    monkeypatch.setattr("paper_radar.zotero_auth._restrict_permissions", lambda path: None)
    save_credential(workspace / "data/credentials/zotero.json", "K" * 32, "test-instance")
    (workspace / "config.toml").write_text("[project]\ndata_dir = 'data'\n", encoding="utf-8")
    monkeypatch.setattr(ZoteroClient, "read_collections", lambda self: [])
    client, error = _connect_zotero(load_config(workspace / "config.toml"), apply=True)
    assert error == ""
    assert client.config.local_key == "K" * 32
    assert "K" * 32 not in capsys.readouterr().out


def test_cli_apply_reports_corrupt_saved_credential(m5_cli_workspace, capsys):
    workspace = m5_cli_workspace
    path = workspace / "data/credentials/zotero.json"
    path.parent.mkdir(parents=True)
    path.write_text("corrupt", encoding="utf-8")
    assert main(["run", "--offline", str(ATOM), "--zotero", "--apply"]) == 1
    error = capsys.readouterr().err
    assert "损坏" in error and "zotero-auth" in error
    assert _latest(workspace)["zotero_error"]


def test_cli_notes_reports_missing_key_without_blocking_brief(m5_cli_workspace, capsys):
    from paper_radar.notes import NoteResult

    def fail_note(*args, **kwargs):
        return NoteResult(source="arxiv", source_id="2611.12345v1", status="error",
                          detail="未配置模型服务密钥")

    import paper_radar.pipeline as pipeline
    original_generate_note = pipeline.generate_note
    pipeline.generate_note = fail_note
    try:
        assert main(["run", "--offline", str(ATOM), "--notes", "--apply"]) == 1
        report = _latest(m5_cli_workspace)
        assert report["notes_requested"] is True
        assert report["count"] == 2 and report["pending"] == 2
        assert all(entry["note"]["status"] == "error" for entry in report["processing"])
        assert "密钥" in (m5_cli_workspace / "data/latest.md").read_text(encoding="utf-8")
        assert "待处理" in capsys.readouterr().err
    finally:
        pipeline.generate_note = original_generate_note
