"""Deduplicate candidates and track papers whose downstream handling succeeded."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable
from contextlib import closing
from dataclasses import astuple
from pathlib import Path

from ..models import Paper
from .identity import Identity


def _unique(papers: Iterable[Paper], known: Iterable[Identity]) -> list[Paper]:
    entries = [(None, identity) for identity in known]
    entries.extend((paper, Identity.from_paper(paper)) for paper in papers)
    parents = list(range(len(entries)))

    def root(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    owners = {}
    for index, (_, identity) in enumerate(entries):
        for key in identity.strong_keys():
            current, previous = root(index), root(owners.setdefault(key, index))
            parents[max(current, previous)] = min(current, previous)

    # Use the exact component for title ambiguity, retaining its other identifiers.
    titles = defaultdict(lambda: defaultdict(set))
    components = defaultdict(set)
    for index, (_, identity) in enumerate(entries):
        component = root(index)
        components[component].add(identity)
        if key := identity.title_key():
            titles[key][component].add(identity)

    title_pairs = set()
    for groups in titles.values():
        if len(groups) != 2:
            continue
        first, second = sorted(groups)
        identities = components[first] | components[second]
        if (
            len({identity.doi for identity in identities if identity.doi}) <= 1
            and len({identity.arxiv_id for identity in identities if identity.arxiv_id}) <= 1
            and any(a.title_matches(b) for a in groups[first] for b in groups[second])
        ):
            title_pairs.add((first, second))
    pair_counts = Counter(index for pair in title_pairs for index in pair)
    suppressed = {
        second for first, second in title_pairs if pair_counts[first] == pair_counts[second] == 1
    }
    return [
        paper
        for index, (paper, _) in enumerate(entries)
        if paper is not None and root(index) == index and index not in suppressed
    ]


def deduplicate(papers: Iterable[Paper]) -> list[Paper]:
    """Keep first representatives in input order, with exact identifiers taking priority."""
    return _unique(papers, ())


class SeenState:
    """SQLite state scoped to a workflow and its destination.

    Inspecting a missing database leaves the filesystem untouched. Pass only completed
    papers to mark_success, including aliases only when their representative succeeded.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def unseen(self, papers: Iterable[Paper]) -> list[Paper]:
        """Return deduplicated pending papers without changing the database."""
        try:
            connection = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        except sqlite3.OperationalError:
            if not self.path.exists():
                return deduplicate(papers)
            raise

        with closing(connection):
            try:
                return self._seen(connection, papers)
            except sqlite3.DatabaseError:
                # A corrupt or foreign file must stop the run with a clear message;
                # silently treating it as empty would resubmit every paper.
                raise ValueError(
                    f"完成状态文件已损坏，请检查或移走该文件后重试: {self.path}"
                ) from None

    def _seen(self, connection: sqlite3.Connection, papers: Iterable[Paper]) -> list[Paper]:
        # An interrupted initial transaction can leave an empty SQLite file.
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='seen'"
        ).fetchone()
        if table is None:
            return deduplicate(papers)
        rows = connection.execute("SELECT identity FROM seen").fetchall()
        known = []
        for row in rows:
            try:
                values = json.loads(row[0])
                if (not isinstance(values, list) or len(values) != 6
                        or not all(isinstance(value, str) for value in values)):
                    raise ValueError
            except (TypeError, ValueError, RecursionError):
                raise ValueError(
                    f"完成状态文件包含无法识别的记录，请检查或移走该文件后重试: {self.path}"
                ) from None
            known.append(Identity(*values))
        return _unique(papers, known)

    def mark_success(self, papers: Iterable[Paper], *, dry_run: bool = False) -> None:
        """Atomically persist completed papers. A dry run never creates a database."""
        if dry_run:
            return
        rows = {
            json.dumps(astuple(identity), ensure_ascii=False)
            for paper in papers
            if (identity := Identity.from_paper(paper)).strong_keys() or identity.title_key()
        }
        if not rows:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("CREATE TABLE IF NOT EXISTS seen (identity TEXT PRIMARY KEY)")
            connection.executemany(
                "INSERT OR IGNORE INTO seen VALUES (?)", ((row,) for row in rows)
            )
