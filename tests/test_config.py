"""配置加载测试。重点验证 config.local.toml 的覆盖行为。"""

from paper_radar.config import load_config


def test_explicit_missing_path_raises(tmp_path):
    import pytest

    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "nope.toml")


def test_defaults_when_no_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = load_config()
    assert cfg.arxiv.enabled is True
    assert cfg.arxiv.min_interval_sec == 3.0


def test_local_file_overrides_base(tmp_path, monkeypatch):
    (tmp_path / "config.toml").write_text(
        '[sources.arxiv]\nmax_results = 100\nlookback_days = 1\n'
        "\n[search]\nlookback_days = 3\n",
        encoding="utf-8",
    )
    (tmp_path / "config.local.toml").write_text(
        "[search]\nlookback_days = 7\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    cfg = load_config()
    assert cfg.arxiv.max_results == 100  # 来自 config.toml
    assert cfg.search.lookback_days == 7  # 被 config.local.toml 覆盖


def test_data_dir_resolves_under_root(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = load_config()
    assert cfg.resolve_data_dir() == tmp_path / "data"
