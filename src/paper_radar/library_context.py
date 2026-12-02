"""Build a compact interest summary from the local Zotero library.

Only titles, tags and collection names are read. Abstracts and personal
metadata are deliberately excluded so nothing bulky or sensitive leaves the
machine when the summary is sent to a model.
"""
from __future__ import annotations

import json
import urllib.request
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

BASE = 'http://127.0.0.1:23119/api/users/0'
_MAX_TITLES = 60


def _get(base_url: str, path: str, timeout: float):
    return json.load(urllib.request.urlopen(base_url + path, timeout=timeout))


def _tag_name(tag) -> str:
    return tag.get('tag', '') if isinstance(tag, dict) else str(tag)


@dataclass(frozen=True, slots=True)
class LibraryInterest:
    """A compact, shareable description of what a library is about."""

    total: int
    tags: tuple[tuple[str, int], ...]
    titles: tuple[str, ...]
    collections: tuple[str, ...]

    def summary(self) -> str:
        """Render as text suitable for a model prompt."""
        parts = [f"本地文库共 {self.total} 条文献。"]
        if self.tags:
            tag_text = "、".join(f"{name}({count})" for name, count in self.tags[:12])
            parts.append(f"高频标签：{tag_text}。")
        if self.collections:
            parts.append("收藏夹：" + "、".join(self.collections[:12]) + "。")
        if self.titles:
            parts.append("近期或代表性标题：")
            parts.extend(f"- {title}" for title in self.titles[:_MAX_TITLES])
        return "\n".join(parts)


def read_library_interest(base_url: str = BASE, *, timeout: float = 30.0) -> LibraryInterest:
    """Read the top-level library and summarise it. Never writes anything."""
    items: list[dict] = []
    start = 0
    while True:
        page = json.load(
            urllib.request.urlopen(f"{base_url}/items/top?limit=100&start={start}", timeout=timeout)
        )
        items.extend(page)
        if len(page) < 100:
            break
        start += len(page)

    tags = Counter()
    titles: list[list[str]] = []
    for item in items:
        data = item.get('data', {})
        for tag in data.get('tags') or []:
            name = _tag_name(tag).strip()
            if name and not name.startswith('paper-radar:'):
                tags[name] += 1
        title = (data.get('title') or '').strip()
        date = (data.get('date') or '')[:4]
        if title:
            titles.append([date, title])

    # Newest first; the year prefix sorts correctly for ISO dates.
    titles.sort(key=lambda pair: pair[0], reverse=True)

    collected = []
    try:
        collections = _get(base_url, '/collections?limit=100', timeout)
        collected = [
            (row.get('data', {}).get('name') or '').strip()
            for row in collections
            if (row.get('data', {}).get('name') or '').strip()
        ]
    except (OSError, ValueError):
        collected = []

    return LibraryInterest(
        total=len(items),
        tags=tuple(tags.most_common(20)),
        titles=tuple(title for _, title in titles[:_MAX_TITLES]),
        collections=tuple(collected),
    )


def write_snapshot(interest: LibraryInterest, path: Path) -> None:
    """Persist the summary so a run can reuse it without re-reading Zotero."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        'total': interest.total,
        'tags': list(interest.tags),
        'titles': list(interest.titles),
        'collections': list(interest.collections),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')


def read_snapshot(path: Path) -> LibraryInterest:
    payload = json.loads(path.read_text(encoding='utf-8'))
    return LibraryInterest(
        total=payload['total'],
        tags=tuple((name, count) for name, count in payload['tags']),
        titles=tuple(payload['titles']),
        collections=tuple(payload['collections']),
    )
