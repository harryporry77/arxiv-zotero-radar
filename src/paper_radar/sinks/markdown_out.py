"""Deterministic Chinese Markdown briefing from papers and score results."""

from __future__ import annotations

from collections.abc import Iterable
from urllib.parse import quote, urlsplit

from ..models import Paper
from ..scoring import ScoreResult

_DIMENSIONS = (("relevance", "相关性"), ("transferable", "方法可迁移性"), ("novelty", "新颖度"))
_ACTIONS = {
    "library_note": "建议入库并生成笔记",
    "library_review": "建议入库并标记待评估",
    "brief": "仅简报",
    "ignore": "建议忽略",
    "review": "待评估",
}


_ESCAPED = frozenset("\\*_`[]()<>#|!{}&~")


def _literal(value: str) -> str:
    """Keep untrusted input on one line and escape Markdown syntax only.

    Dots, hyphens, colons and slashes stay readable; escaping every non-word
    character turned ordinary titles and IDs into unreadable HTML entities.
    """
    return "".join(
        f"\\{char}" if char in _ESCAPED else char for char in " ".join(value.split())
    )


def _source_link(url: str) -> str:
    try:
        parsed = urlsplit(url)
        if parsed.scheme in {"http", "https"} and parsed.hostname and parsed.username is None:
            safe_url = quote(url, safe=":/?#[]@!$&'*+,;=%")
            return f"[原始页面](<{safe_url}>)"
    except ValueError:
        pass
    return "来源链接不可用"


def render_brief(papers: Iterable[Paper], results: Iterable[ScoreResult] = ()) -> str:
    """Render all input papers in order, matching results by (source, source_id).

    Supply previously computed results for offline rendering. Missing results
    are shown as unscored. This function performs no I/O.
    """
    by_id = {(result.source, result.source_id): result for result in results}
    lines = [
        "# 论文雷达简报",
        "",
        "评分反映所用模型与配置下的优先级判断。",
    ]
    for paper in papers:
        result = by_id.get((paper.source, paper.source_id))
        action = _ACTIONS[result.decision if result else "review"]
        lines.extend(
            [
                "",
                f"## {_literal(paper.title) or '标题不可用'}",
                "",
                f"- 来源与 ID：{_literal(paper.source)} / {_literal(paper.source_id)}"
                f" · {_source_link(paper.url)}",
                f"- 建议：{action}",
            ]
        )
        if result is not None and result.status == "scored":
            lines.append(f"- 决策依据：{_literal(result.decision_reason())}")
        if not (paper.abstract or "").strip():
            lines.append("- 摘要：不可用")
        if result is None or result.status != "scored":
            status = "评分失败" if result and result.status == "error" else "未评分"
            lines.append(f"- 状态：{status}")
        else:
            composite = result.composite
            if composite is not None:
                note = "（贴近档位边界，重复评分可能变更档位）" if result.borderline else ""
                lines.append(f"- 综合分：{composite:.2f}{note}")
            for name, label in _DIMENSIONS:
                score = getattr(result, name)
                score = f"{score:.1f}" if isinstance(score, (int, float)) else score
                lines.append(f"- {label}：{score} · {_literal(result.reasons[name])}")
        if result and result.model:
            lines.append(f"- 评分模型：{_literal(result.model)}")
        if result and result.detail:
            lines.append(f"- 说明：{_literal(result.detail)}")
    return "\n".join(lines) + "\n"
