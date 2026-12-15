"""Render a run summary for the terminal.

The Markdown file stays the full record; this is the short version a person
wants to read right after a run finishes.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True, slots=True)
class RunSummary:
    """What the terminal report needs, decoupled from the pipeline's own type."""

    count: int
    entries: tuple[dict, ...] = ()
    written: int = 0
    pending: int = 0
    by_decision: dict[str, int] = field(default_factory=dict)
    source_errors: dict[str, str] = field(default_factory=dict)
    zotero_error: str = ""
    zotero_requested: bool = False
    report_json: Path = Path()
    brief_markdown: Path = Path()

    @classmethod
    def from_run(cls, result, *, zotero_requested: bool) -> RunSummary:
        counts = Counter(
            entry["decision"] for entry in result.entries if entry.get("decision")
        )
        return cls(
            count=result.count,
            entries=result.entries,
            written=result.written,
            pending=result.pending,
            by_decision=dict(counts),
            source_errors=result.source_errors,
            zotero_error=result.zotero_error,
            zotero_requested=zotero_requested,
            report_json=result.path,
            brief_markdown=result.path.with_suffix(".md"),
        )

_DECISION_ORDER = ("library_note", "library_review", "brief", "ignore", "review")
_DECISION_MARK = {
    "library_note": "入库+笔记",
    "library_review": "入库",
    "brief": "仅简报",
    "ignore": "忽略",
    "review": "待定",
}
_STATUS_MARK = {
    "zotero_complete": "已写入",
    "zotero_preview": "预览",
    "zotero_pending": "待重试",
    "score_pending": "待评分",
    "reported": "已报告",
}


def _clip(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 1] + "…"


def render_summary(summary: RunSummary, *, width: int = 46) -> str:
    """Build a compact, aligned report of what this run did."""
    lines: list[str] = []
    rule = "─" * (width + 22)

    lines.append(rule)
    lines.append(f"论文雷达 · 本轮处理 {summary.count} 条候选")
    lines.append(rule)

    if summary.by_decision:
        parts = [
            f"{_DECISION_MARK.get(name, name)} {summary.by_decision[name]}"
            for name in _DECISION_ORDER
            if summary.by_decision.get(name)
        ]
        lines.append("分档：" + " · ".join(parts))
    if summary.written:
        lines.append(f"已写入 Zotero：{summary.written} 条")
    elif summary.zotero_requested and summary.count:
        lines.append("Zotero：本次没有写入")
    if summary.pending:
        lines.append(f"待处理：{summary.pending} 条（见简报末尾说明）")
    lines.append("")

    if summary.entries:
        for entry in summary.entries:
            score = entry.get("composite")
            score_text = "—" if score is None else f"{score:.2f}"
            decision = _DECISION_MARK.get(entry.get("decision") or "", "—")
            status = _STATUS_MARK.get(entry.get("status") or "", entry.get("status") or "")
            headline = f"[{entry.get('record', '')}] {score_text:>5} {decision:<6} {status}"
            lines.append(headline)
            lines.append(f"    {_clip(entry.get('title') or '标题不可用', width)}")
            note = entry.get("note") or ""
            if entry.get("note_path"):
                lines.append(f"    阅读笔记：{entry['note_path']}")
            if note:
                lines.append(f"    注：{note}")
    elif summary.count:
        lines.append("本次没有需要逐条汇报的候选。")

    if summary.source_errors:
        lines.append("")
        lines.append("数据源错误：")
        for name, message in summary.source_errors.items():
            lines.append(f"  {name}：{message}")
    if summary.zotero_error:
        lines.append("")
        lines.append(f"Zotero：{summary.zotero_error}")

    lines.append("")
    lines.append(rule)
    lines.append(f"完整简报：{summary.brief_markdown}")
    lines.append(f"数据快照：{summary.report_json}")
    return "\n".join(lines)
