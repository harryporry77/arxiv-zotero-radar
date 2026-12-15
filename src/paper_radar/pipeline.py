"""Coordinate discovery, scoring, reports, and optional Zotero synchronization."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from xml.etree.ElementTree import ParseError

from .affiliations import affiliation_summary
from .config import Config
from .fetch import arxiv, crossref, doaj, openalex
from .fetch.http import SourceError
from .library_context import read_library_interest
from .models import Paper
from .notes import generate_note, render_note
from .scoring import ScoreResult, score_papers
from .sinks.json_out import write_reports
from .sinks.markdown_out import render_brief
from .sinks.zotero import ZoteroClient, ZoteroError, ZoteroResult
from .state import SeenState, deduplicate
from .zotero_auth import credential_path, load_credential

_PDF_NOTES = {
    "missing": "来源未提供 PDF",
    "skipped": "PDF 按配置跳过",
}


def _score_record(result: ScoreResult, *, transferable_weight: float = 0.8) -> dict:
    """Serialize a score with the same rounding the brief uses.

    Decisions keep using the unrounded composite; only the reported numbers
    are rounded, so JSON and Markdown never disagree.
    """
    record = {
        **asdict(result),
        "decision": result.decision,
        "decision_reason": result.decision_reason(transferable_weight=transferable_weight),
    }
    if record["composite"] is not None:
        record["composite"] = round(record["composite"], 2)
    for name in ("relevance", "transferable", "novelty"):
        if record[name] is not None:
            record[name] = round(record[name], 1)
    return record


@dataclass(frozen=True)
class RunResult:
    path: Path
    count: int
    source_errors: dict[str, str]
    pending: int
    zotero_error: str
    # Per-candidate outcome, in candidate order, for the console summary.
    entries: tuple[dict, ...] = ()
    written: int = 0
    brief_text: str = ""
    affiliation_errors: dict[str, str] = field(default_factory=dict)


def _configured_proxy() -> str:
    """Return the proxy that urllib would use, if any, for reporting only."""
    for name in (
        "HTTPS_PROXY",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
        "HTTP_PROXY",
        "http_proxy",
    ):
        value = os.environ.get(name, "").strip()
        if value:
            # Never echo credentials that may be embedded in the URL. urlsplit
            # accepts malformed input without raising, so check hostname and
            # port explicitly rather than relying on an exception.
            try:
                parts = urlsplit(value)
                port = parts.port
            except ValueError:
                return "(已配置，格式无法解析)"
            if not parts.hostname:
                return "(已配置，格式无法解析)"
            suffix = f":{port}" if port else ""
            return f"{parts.scheme or 'http'}://{parts.hostname}{suffix}"
    return ""


def _is_connection_refused(exc: Exception) -> bool:
    """True when the local proxy or host actively refused the connection."""
    if isinstance(exc, URLError) and exc.reason is not None:
        reason = exc.reason
        # Windows reports WinError 10061; POSIX reports ConnectionRefusedError.
        if isinstance(reason, ConnectionRefusedError):
            return True
        return getattr(reason, "winerror", None) == 10061
    return isinstance(exc, ConnectionRefusedError)


def source_error(source: str, exc: Exception) -> str:
    """Describe source failures without copying remote response text or URLs."""
    if isinstance(exc, (SourceError, HTTPError)):
        status = exc.status if isinstance(exc, SourceError) else exc.code
        if status is not None:
            return f"HTTP {status}。请检查服务状态、访问权限和请求配额后重试。"
        if source == "openalex":
            return "请求失败。请检查响应格式、API 密钥和分页配置后重试。"
        if source == "doaj":
            return "请求失败。请检查查询词和响应格式后重试。"
        return "服务返回无效响应。请检查查询条件后重试。"
    if isinstance(exc, (ParseError, UnicodeError)):
        return "输入格式无效。请检查 UTF-8 Atom XML。"
    if _is_connection_refused(exc):
        proxy = _configured_proxy()
        if proxy:
            return (
                f"连接被拒绝，代理 {proxy} 可能未运行或端口已变更。"
                "请确认代理端口，或临时清除 HTTP_PROXY/HTTPS_PROXY 环境变量后重试。"
            )
        return "连接被拒绝。请检查网络，或该服务是否禁止了当前网络访问。"
    return "连接或读取失败。请检查文件、网络及服务状态后重试。"


def discover(config: Config, offline: Path | None = None) -> tuple[list[Paper], dict[str, str]]:
    """Return every original candidate and sanitized per-source errors."""
    if offline is not None:
        sources: dict[str, Callable[[], list[Paper]]] = {
            "arxiv": lambda: arxiv.parse_feed(offline.read_text(encoding="utf-8")),
        }
    else:
        sources = {}
        if config.arxiv.enabled:
            sources["arxiv"] = lambda: arxiv.fetch_arxiv(config)
        alex = config.openalex
        if alex is not None:
            sources["openalex"] = lambda: openalex.fetch_openalex(
                replace(alex, api_key=os.getenv(config.openalex_key_env, ""))
            )
        cross = config.crossref
        if cross is not None:
            sources["crossref"] = lambda: crossref.fetch_crossref(cross)
        doaj_config = config.doaj
        if doaj_config is not None:
            sources["doaj"] = lambda: doaj.fetch_doaj(doaj_config)
    if not sources:
        raise ValueError("请至少启用一个数据源，或使用 --offline")

    papers, errors = [], {}
    for name, fetch in sources.items():
        try:
            papers.extend(fetch())
        except SourceError as exc:
            errors[name] = source_error(name, exc)
        except HTTPError as exc:
            exc.close()
            errors[name] = source_error(name, exc)
        except URLError as exc:
            errors[name] = source_error(name, exc)
        except (OSError, HTTPException, ParseError, UnicodeError) as exc:
            errors[name] = source_error(name, exc)
    return papers, errors


def workflow_state(
    config: Config,
    *,
    offline: bool,
    score: bool,
    zotero_server_id: str = "",
    notes: bool = False,
    affiliations: bool = False,
) -> SeenState:
    """Build a credential-free state namespace for the requested workflow."""
    scope = {"revision": 1, "offline": offline, "sinks": ["json", "markdown"]}
    if not offline:
        scope["arxiv"] = (
            [asdict(config.arxiv), asdict(config.search)] if config.arxiv.enabled else None
        )
        scope["openalex"] = asdict(config.openalex) if config.openalex else None
        scope["crossref"] = asdict(config.crossref) if config.crossref else None
    if score:
        scope["scoring"] = asdict(replace(config.scoring, api_key=None))
    if notes:
        scope["notes"] = asdict(config.notes)
    if affiliations:
        scope["affiliations"] = asdict(config.affiliations)
    if zotero_server_id:
        scope["zotero"] = {
            "server_id": zotero_server_id,
            **asdict(replace(config.zotero, local_key="")),
        }
    serialized = json.dumps(scope, sort_keys=True, default=str)
    fingerprint = hashlib.sha256(serialized.encode()).hexdigest()
    return SeenState(config.resolve_data_dir() / "state" / f"{fingerprint}.sqlite3")


def _candidate_groups(
    papers: list[Paper],
    state: SeenState | None,
) -> tuple[dict[int, list[Paper]], list[Paper]]:
    select = state.unseen if state is not None and state.path.exists() else deduplicate
    representatives = {id(paper): [paper] for paper in select(papers)}
    already_complete = []
    if not representatives:
        return representatives, papers
    for index, paper in enumerate(papers):
        if id(paper) in representatives:
            continue
        # Moving a duplicate to the front reveals its representative without changing
        # the matching evidence, including title ambiguity with already seen identities.
        reordered = select([paper, *papers[:index], *papers[index + 1 :]])
        reordered_ids = {id(candidate) for candidate in reordered}
        replaced = representatives.keys() - reordered_ids
        if len(replaced) == 1 and reordered_ids - representatives.keys() == {id(paper)}:
            representatives[replaced.pop()].append(paper)
        else:
            already_complete.append(paper)
    return representatives, already_complete


def _sync(
    client: ZoteroClient | None,
    paper: Paper,
    result: ScoreResult,
    *,
    apply: bool,
    unavailable: str,
    reading_note: str = "",
    refresh_affiliations: bool = False,
) -> ZoteroResult:
    if client is None:
        return ZoteroResult("retryable", error=unavailable)
    note = ""
    if result.decision == "library_note":
        lines = [paper.title, f"综合分：{result.composite:.2f} · {result.model}"]
        for dimension, label in (
            ("relevance", "相关性"),
            ("transferable", "方法可迁移性"),
            ("novelty", "新颖度"),
        ):
            lines.append(f"{label}：{getattr(result, dimension)} · {result.reasons[dimension]}")
        note = "\n".join(lines)
    return client.sync_paper(
        paper,
        apply=apply,
        classification=result.decision,
        note=note,
        reading_note=reading_note,
        refresh_affiliations=refresh_affiliations,
    )


def _connect_zotero(config: Config, *, apply: bool) -> tuple[ZoteroClient | None, str]:
    key = os.getenv("ZOTERO_LOCAL_API_KEY", "") if apply else ""
    if apply and not key:
        try:
            key, _ = load_credential(credential_path(config.zotero, config.resolve_data_dir()))
        except ZoteroError as exc:
            return None, str(exc)
    if apply and not key:
        return None, "请先运行 radar zotero-auth 完成本机授权，或设置 ZOTERO_LOCAL_API_KEY"
    try:
        client = ZoteroClient(replace(config.zotero, local_key=key))
    except ValueError:
        return None, "请检查 ZOTERO_LOCAL_API_KEY 格式后重试"
    try:
        collections = client.read_collections()
    except ZoteroError as exc:
        return None, f"{exc}。请检查 Zotero 本地 API 和目标库后重试。"
    collection_key = config.zotero.collection_key
    if collection_key and not any(item["key"] == collection_key for item in collections):
        return None, "目标 Zotero 收藏夹不存在。请检查 zotero.collection_key。"
    return client, ""


def run_pipeline(
    config: Config,
    *,
    offline: Path | None = None,
    score: bool = False,
    zotero: bool = False,
    apply: bool = False,
    reconsider: bool = False,
    notes: bool = False,
    affiliations: bool = False,
) -> RunResult:
    """Write reports for all candidates and commit completed identities on apply."""
    papers, errors = discover(config, offline)
    data_dir = config.resolve_data_dir()
    destination, zotero_error = (
        _connect_zotero(config, apply=apply)
        if zotero and papers
        else (
            None,
            "",
        )
    )
    state = None
    if (not zotero or destination is not None) and not reconsider:
        state = workflow_state(
            config,
            offline=offline is not None,
            score=score,
            notes=notes,
            zotero_server_id=destination.server_id if destination else "",
            affiliations=affiliations,
        )
    groups, already_complete = _candidate_groups(papers, state)
    active = [members[0] for members in groups.values()]
    model_key = (
        os.getenv(config.llm.api_key_env, "").strip() if score or notes or affiliations else ""
    )
    scoring = replace(config.scoring, api_key=model_key)
    affiliation_errors = {}
    if affiliations:
        from .affiliations import enrich_affiliations

        if not model_key:
            affiliation_errors = {
                "affiliations": f"未配置 {config.llm.api_key_env}，无法读取 PDF 提取单位"
            }
        else:
            affiliation_errors = enrich_affiliations(
                active,
                config.affiliations,
                scoring,
                endpoint=config.scoring.endpoint,
                cache_dir=data_dir / "affiliation-cache",
                write_cache=apply,
            )
    library_context = ""
    library_error = ""
    if score and config.use_library_context:
        # Only titles, tags and collection names are read, never abstracts.
        try:
            library_context = read_library_interest(
                config.zotero.base_url.rstrip("/") + f"/api/{config.zotero.library}",
            ).summary()
        except (OSError, ValueError):
            library_error = "无法读取本地文库，本轮按未启用文库上下文处理。"
    scored = (
        score_papers(
            # Cache successful scores even in preview: the cache only holds model
            # output, never library or completion state, and skipping it makes every
            # preview rerun pay for the same calls again.
            active,
            scoring,
            cache_dir=data_dir / "score-cache",
            write_cache=True,
            library_context=library_context,
        )
        if score
        else [
            ScoreResult(paper.source, paper.source_id, "unscored", detail="本次未请求评分")
            for paper in active
        ]
    )
    complete = []
    reports = {
        id(paper): {
            "representative": [paper.source, paper.source_id],
            "status": "already_complete",
            "score": None,
            "zotero": None,
        }
        for paper in already_complete
    }
    brief_results = {
        id(paper): ScoreResult(
            paper.source, paper.source_id, "unscored", detail="此工作流已完成，本次未重复评分"
        )
        for paper in already_complete
    }
    brief_notes = []
    pending = 0
    labels = {
        "reported": "已生成报告",
        "score_pending": "等待评分",
        "zotero_preview": "Zotero 预览",
        "zotero_pending": "Zotero 待处理",
        "zotero_complete": "Zotero 已完成",
    }
    position = {id(paper): index for index, paper in enumerate(papers, 1)}
    entries: list[dict] = []
    written = 0
    note_limit = (config.notes.max_notes or None) if notes else None
    for members, result in zip(groups.values(), scored, strict=True):
        representative = members[0]
        sync = None
        status = "reported"
        note_result = None
        if score and result.status != "scored":
            status = "score_pending"
            if (
                result.status == "unscored"
                and scoring.enabled
                and not model_key
                and (representative.abstract or "").strip()
            ):
                result = replace(result, detail=f"请设置 {config.llm.api_key_env} 后重试")
        reading_note = ""
        if notes and note_limit != 0:
            note_result = generate_note(
                representative,
                scoring,
                config.notes,
                endpoint=config.scoring.endpoint,
                output_dir=data_dir / config.notes.output_dir,
                cache_dir=data_dir / "note-cache",
                write_cache=apply,
                limit=note_limit,
            )
            if note_result.completed:
                reading_note = render_note(
                    representative,
                    note_result.sections,
                    model=scoring.model,
                )
                if note_limit is not None and note_limit > 0:
                    note_limit -= 1
        if notes and note_result and not note_result.completed:
            if note_result.status != "skipped":
                pending += 1
        elif zotero and result.decision in {"library_note", "library_review", "review"}:
            sync = _sync(
                destination,
                representative,
                result,
                apply=apply,
                unavailable=zotero_error,
                reading_note=reading_note,
                refresh_affiliations=affiliations,
            )
            if sync.completed:
                status = "zotero_complete"
            elif sync.status == "preview":
                status = "zotero_preview"
            else:
                status = "zotero_pending"
        if status in {"score_pending", "zotero_pending"}:
            pending += 1
        elif status in {"reported", "zotero_complete"}:
            # Only archive work that actually landed somewhere. A brief-only or
            # ignored paper has not been acted on, so it must stay eligible for
            # a later run after thresholds or the focus change.
            note_incomplete = bool(
                notes and note_result and note_result.status not in {"generated", "skipped"}
            )
            if not note_incomplete and (
                not score or result.decision in {"library_note", "library_review"}
            ):
                complete.extend(members)
        for paper in members:
            reports[id(paper)] = {
                "representative": [representative.source, representative.source_id],
                "status": status,
                "score": _score_record(
                    result,
                    transferable_weight=scoring.transferable_weight,
                ),
                "zotero": asdict(sync) if sync else None,
                "note": asdict(note_result) if note_result else None,
            }
            brief_results[id(paper)] = replace(
                result,
                source=paper.source,
                source_id=paper.source_id,
            )
        actions = f"（{', '.join(sync.actions)}）" if sync and sync.actions else ""
        pdf_note = f" · {_PDF_NOTES[sync.pdf]}" if sync and sync.pdf in _PDF_NOTES else ""
        detail = f" · {sync.error}" if sync and sync.error else ""
        records = "、".join(str(position[id(paper)]) for paper in members)
        note_detail = ""
        if note_result:
            note_detail = (
                f" · 笔记：{note_result.path}"
                if note_result.completed
                else f" · 笔记未生成：{note_result.detail or note_result.status}"
            )
        brief_notes.append(
            f"- 报告记录 {records} · {labels[status]}{actions}{pdf_note}{detail}{note_detail}"
        )
        written_here = bool(sync and sync.completed)
        if written_here:
            written += 1
        entries.append(
            {
                "note_path": note_result.path if note_result and note_result.completed else "",
                "title": representative.title,
                "record": records,
                "status": status,
                "composite": result.composite,
                "decision": result.decision,
                "written": written_here,
                "note": f"{actions}{pdf_note}{detail}".strip(" ·"),
            }
        )
    if already_complete:
        records = "、".join(str(position[id(paper)]) for paper in already_complete)
        brief_notes.append(f"- 报告记录 {records} · 此工作流已完成")

    brief = render_brief(papers, brief_results.values())
    if errors:
        brief += "\n## 数据源错误\n\n"
        brief += "".join(f"- {name} · {message}\n" for name, message in errors.items())
    if affiliation_errors:
        brief += "\n## 作者单位提取错误\n\n"
        brief += "".join(f"- {name} · {message}\n" for name, message in affiliation_errors.items())
    if zotero_error:
        brief += f"\n## Zotero 连接错误\n\n{zotero_error}\n"
    if library_error:
        brief += f"\n## 文库上下文\n\n{library_error}\n"
    if brief_notes:
        brief += "\n## 处理状态\n\n" + "\n".join(brief_notes) + "\n"
    path = write_reports(
        {
            "count": len(papers),
            "papers": [paper.to_dict() for paper in papers],
            "processing": [reports[id(paper)] for paper in papers],
            "source_errors": errors,
            "affiliation_errors": affiliation_errors,
            "affiliations": [
                {"source": paper.source, "source_id": paper.source_id, **affiliation_summary(paper)}
                for paper in papers
            ]
            if affiliations
            else [],
            "apply": apply,
            "score_requested": score,
            "zotero_requested": zotero,
            "notes_requested": notes,
            "zotero_error": zotero_error,
            "pending": pending,
        },
        data_dir,
        markdown=brief,
        keep=config.project.keep_reports,
    )
    if state is not None:
        state.mark_success(complete, dry_run=not apply)
    return RunResult(
        path,
        len(papers),
        errors,
        pending,
        zotero_error,
        entries=tuple(entries),
        written=written,
        brief_text=brief,
        affiliation_errors=affiliation_errors,
    )
