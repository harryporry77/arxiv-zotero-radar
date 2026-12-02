"""The terminal summary must be readable and truthful."""
from __future__ import annotations

from pathlib import Path

from paper_radar.sinks.console import RunSummary, render_summary


def _entry(**overrides):
    base = {
        "title": "A Speech Enhancement Paper With A Long Enough Title",
        "record": "1",
        "status": "zotero_complete",
        "composite": 7.65,
        "decision": "library_review",
        "written": True,
        "note": "",
    }
    base.update(overrides)
    return base


def _summary(**overrides):
    base = dict(
        count=1,
        entries=(_entry(),),
        written=1,
        pending=0,
        by_decision={"library_review": 1},
        report_json=Path("data/runs/a.json"),
        brief_markdown=Path("data/runs/a.md"),
    )
    base.update(overrides)
    return RunSummary(**base)


def test_summary_lists_title_score_and_tier():
    text = render_summary(_summary())
    assert "A Speech Enhancement Paper" in text
    assert "7.65" in text
    assert "入库" in text
    assert "已写入" in text


def test_summary_shows_counts_by_tier():
    text = render_summary(_summary(
        count=3,
        by_decision={"library_note": 1, "brief": 2},
        entries=(_entry(decision="library_note"),),
    ))
    assert "入库+笔记 1" in text
    assert "仅简报 2" in text


def test_summary_reports_written_count():
    text = render_summary(_summary(written=3))
    assert "已写入 Zotero：3 条" in text


def test_summary_states_when_nothing_was_written():
    text = render_summary(_summary(written=0, zotero_requested=True))
    assert "本次没有写入" in text


def test_summary_lists_source_errors():
    text = render_summary(_summary(source_errors={"arxiv": "HTTP 403。请检查服务状态。"}))
    assert "数据源错误" in text
    assert "HTTP 403" in text


def test_summary_shows_pending_count():
    text = render_summary(_summary(pending=2))
    assert "待处理：2 条" in text


def test_summary_points_at_both_artifacts():
    text = render_summary(_summary())
    assert "完整简报" in text and "a.md" in text
    assert "数据快照" in text and "a.json" in text


def test_unscored_entry_shows_a_dash():
    text = render_summary(_summary(
        entries=(_entry(composite=None, decision=None, status="reported", written=False),),
        by_decision={}, written=0,
    ))
    assert "—" in text
    assert "已报告" in text


def test_long_titles_are_clipped():
    text = render_summary(_summary(
        entries=(_entry(title="X" * 200),),
    ), width=30)
    assert "X" * 200 not in text
    assert "…" in text


def test_empty_run_says_so():
    text = render_summary(_summary(count=0, entries=(), by_decision={}, written=0))
    assert "本轮处理 0 条候选" in text


def test_summary_from_run_builds_counts():
    class FakeResult:
        count = 3
        entries = (
            {"decision": "library_note", "status": "zotero_complete", "composite": 9.0,
             "title": "A", "record": "1", "written": True, "note": ""},
            {"decision": "brief", "status": "reported", "composite": 5.0,
             "title": "B", "record": "2", "written": False, "note": ""},
            {"decision": "brief", "status": "reported", "composite": 4.5,
             "title": "C", "record": "3", "written": False, "note": ""},
        )
        written = 1
        pending = 0
        source_errors = {}
        zotero_error = ""
        path = Path("data/runs/x.json")

    summary = RunSummary.from_run(FakeResult(), zotero_requested=True)
    assert summary.count == 3
    assert summary.by_decision == {"library_note": 1, "brief": 2}
    assert summary.written == 1
    assert summary.brief_markdown == Path("data/runs/x.md")


def test_entries_without_decision_are_not_counted():
    class FakeResult:
        count = 2
        entries = (
            {"decision": None, "status": "score_pending", "composite": None,
             "title": "A", "record": "1", "written": False, "note": ""},
            {"decision": "ignore", "status": "reported", "composite": 1.0,
             "title": "B", "record": "2", "written": False, "note": ""},
        )
        written = 0
        pending = 1
        source_errors = {}
        zotero_error = ""
        path = Path("d/x.json")

    summary = RunSummary.from_run(FakeResult(), zotero_requested=False)
    assert summary.by_decision == {"ignore": 1}
