"""JSON 输出端。

第一周的唯一出口。它的价值不只是「有个文件能看」，而是：
下游的 dedup / score / zotero 全都能拿这个 JSON 当 fixture 离线开发，
不用每次都真去戳 arXiv。

输出布局：
    data/runs/2026-11-28T141530Z.json   ← 每次运行一份，带时间戳
    data/latest.json                    ← 软链接式的「最新一份」，方便脚本直接吃
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from ..models import Paper


def write_json(papers: list[Paper], data_dir: Path) -> Path:
    """把论文列表写成带时间戳的 JSON，并更新 latest.json。返回本次文件路径。"""
    runs_dir = data_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now(UTC)
    path = runs_dir / f"{now:%Y-%m-%dT%H%M%SZ}.json"

    payload = {
        "generated_at": now.isoformat(timespec="seconds"),
        "count": len(papers),
        "papers": [p.to_dict() for p in papers],
    }
    # ensure_ascii=False 让中文摘要可读；indent=2 让 diff 好看（很重要的隐性价值）
    text = json.dumps(payload, ensure_ascii=False, indent=2)

    path.write_text(text, encoding="utf-8")
    (data_dir / "latest.json").write_text(text, encoding="utf-8")
    return path
