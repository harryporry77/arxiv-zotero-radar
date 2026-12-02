"""Run snapshots must not accumulate without bound."""
from __future__ import annotations

import json

from paper_radar.sinks.json_out import write_reports


def _write(data_dir, keep):
    return write_reports({"count": 1, "papers": []}, data_dir,
                         markdown="# brief\n", keep=keep)


def test_old_snapshots_are_pruned(tmp_path):
    for _ in range(5):
        _write(tmp_path, keep=3)
    runs = tmp_path / "runs"
    assert len(list(runs.glob("*.json"))) == 3
    assert len(list(runs.glob("*.md"))) == 3


def test_newest_snapshot_is_kept(tmp_path):
    paths = [_write(tmp_path, keep=2) for _ in range(4)]
    runs = tmp_path / "runs"
    remaining = {p.name for p in runs.glob("*.json")}
    assert paths[-1].name in remaining
    assert paths[0].name not in remaining


def test_keep_zero_disables_pruning(tmp_path):
    for _ in range(4):
        _write(tmp_path, keep=0)
    assert len(list((tmp_path / "runs").glob("*.json"))) == 4


def test_latest_pointers_survive_pruning(tmp_path):
    _write(tmp_path, keep=1)
    _write(tmp_path, keep=1)
    assert (tmp_path / "latest.json").exists()
    assert (tmp_path / "latest.md").exists()
    report = json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))
    assert report["count"] == 1


def test_pruning_does_not_touch_unrelated_files(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    unrelated = runs / "notes.txt"
    unrelated.write_text("keep me", encoding="utf-8")
    for _ in range(3):
        _write(tmp_path, keep=1)
    assert unrelated.exists()


def test_keep_reports_is_configurable(tmp_path):
    from paper_radar.config import load_config

    config_file = tmp_path / "config.toml"
    config_file.write_text("[project]\nkeep_reports = 50\n", encoding="utf-8")
    assert load_config(config_file).project.keep_reports == 50


def test_invalid_keep_reports_is_rejected(tmp_path):
    import pytest

    from paper_radar.config import load_config

    config_file = tmp_path / "config.toml"
    config_file.write_text("[project]\nkeep_reports = -1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="keep_reports"):
        load_config(config_file)
