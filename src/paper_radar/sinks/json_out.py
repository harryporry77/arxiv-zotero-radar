"""Write immutable run reports and atomically replace the latest reports."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from ..models import Paper


def _replace_text(path: Path, content: str) -> None:
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(content)
    temporary.replace(path)


def _prune(runs_dir: Path, keep: int) -> None:
    """Delete the oldest snapshots beyond `keep` pairs.

    Each run writes a JSON/Markdown pair, so an unpruned directory grows without
    bound. Only files this writer creates are considered, and `keep < 1` leaves
    everything alone.
    """
    if keep < 1:
        return
    # Sort by modification time: two runs can share a second, and the random
    # suffix makes the filename order meaningless within that second.
    snapshots = sorted(runs_dir.glob("*.json"), key=lambda p: (p.stat().st_mtime_ns, p.name))
    for stale in snapshots[:-keep]:
        stale.unlink(missing_ok=True)
        stale.with_suffix(".md").unlink(missing_ok=True)


def write_reports(
    payload: dict, data_dir: Path, *, markdown: str | None = None, keep: int = 200,
) -> Path:
    """Write a unique JSON snapshot, an optional paired brief, and latest copies.

    `keep` caps how many timestamped snapshots remain; 0 disables pruning.
    """
    now = datetime.now(UTC)
    payload = {"generated_at": now.isoformat(timespec="seconds"), **payload}
    json_text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    runs_dir = data_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    path = runs_dir / f"{now:%Y-%m-%dT%H%M%S}-{uuid4().hex}Z.json"

    with path.open("x", encoding="utf-8") as handle:
        handle.write(json_text)
    if markdown is not None:
        with path.with_suffix(".md").open("x", encoding="utf-8") as handle:
            handle.write(markdown)
        _replace_text(data_dir / "latest.md", markdown)
    _replace_text(data_dir / "latest.json", json_text)
    _prune(runs_dir, keep)
    return path


def write_json(papers: list[Paper], data_dir: Path) -> Path:
    """Preserve the fetch command's JSON shape."""
    return write_reports({"count": len(papers), "papers": [p.to_dict() for p in papers]}, data_dir)
