"""Command line entry point for the paper radar."""

from __future__ import annotations

import argparse
import sqlite3
import sys
import tomllib
from dataclasses import replace
from pathlib import Path

from .config import Config, load_config
from .doctor import render, run_checks
from .pipeline import discover, run_pipeline
from .sinks import json_out
from .sinks.console import RunSummary, render_summary
from .sinks.zotero import ZoteroError
from .zotero_auth import authorize, credential_path, save_credential


def _show_source_errors(errors: dict[str, str]) -> None:
    for source, error in errors.items():
        print(f"{source}: {error}", file=sys.stderr)


def cmd_fetch(args: argparse.Namespace, config: Config) -> int:
    if not config.arxiv.enabled:
        print("请启用 sources.arxiv.enabled 后重试。", file=sys.stderr)
        return 1

    # Fetch is the original arXiv-only command, even in a multi-source config.
    papers, errors = discover(replace(config, openalex=None, crossref=None), args.offline)
    if errors:
        _show_source_errors(errors)
        return 1
    if not papers:
        print("抓到 0 篇。请检查 search.categories 和 search.lookback_days。", file=sys.stderr)
        return 1
    path = json_out.write_json(papers, config.resolve_data_dir())
    print(f"抓到 {len(papers)} 篇 -> {path}")
    return 0


def cmd_run(args: argparse.Namespace, config: Config) -> int:
    if getattr(args, "library_context", False):
        config = replace(config, use_library_context=True)
    affiliations = getattr(args, "affiliations", False) or config.affiliations.enabled
    result = run_pipeline(
        config,
        offline=args.offline,
        score=args.score,
        zotero=args.zotero,
        apply=args.apply,
        reconsider=getattr(args, "reconsider", False),
        notes=getattr(args, "notes", False) or config.notes.enabled,
        affiliations=affiliations,
    )
    summary = RunSummary.from_run(result, zotero_requested=args.zotero)
    print(render_summary(summary))
    # Keep machine-readable failures on stderr so scripts and older callers that
    # only read stderr still see them.
    _show_source_errors(result.source_errors)
    _show_source_errors(result.affiliation_errors)
    if result.zotero_error:
        print(f"Zotero: {result.zotero_error}", file=sys.stderr)
    if result.pending:
        print(f"{result.pending} 条代表记录待处理。请查看简报后重试。", file=sys.stderr)
    return int(bool(
        result.source_errors or result.affiliation_errors or result.pending or result.zotero_error
    ))


def cmd_doctor(args: argparse.Namespace, config: Config) -> int:
    report = run_checks(config)
    print(render(report))
    return 0 if report.ok else 1


def cmd_zotero_auth(args: argparse.Namespace, config: Config) -> int:
    if not 1 <= args.timeout <= 600:
        print("授权等待时间必须在 1–600 秒之间。", file=sys.stderr)
        return 1
    try:
        key, server_id, remember = authorize(config.zotero, timeout=args.timeout)
        save_credential(credential_path(config.zotero, config.resolve_data_dir()), key, server_id)
    except ZoteroError as exc:
        print(f"Zotero 授权失败：{exc}", file=sys.stderr)
        return 1
    scope = "持久授权" if remember else "单次授权（下次写入前需重新授权）"
    print(f"Zotero 授权成功：{scope}。密钥已保存到私有 data/credentials 目录（随输出 data_dir）。")
    print("如不希望保留授权，可在 Zotero 设置 → 高级中清除写入授权，并删除该凭据文件。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="radar", description="论文雷达")
    parser.add_argument("--config", type=Path, help="指定 TOML 配置文件")
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="抓取 arXiv 并输出原有格式的 JSON")
    run = commands.add_parser("run", help="发现、生成简报并按需同步到 Zotero")
    doctor = commands.add_parser("doctor", help="检查代理、数据源、Zotero 与模型服务")
    doctor.set_defaults(func=cmd_doctor)
    zotero_auth = commands.add_parser("zotero-auth", help="通过 Zotero 桌面对话框授权本机写入")
    zotero_auth.add_argument(
        "--timeout", type=float, default=120, help="等待桌面确认的最长秒数（默认 120，上限 600）"
    )
    zotero_auth.set_defaults(func=cmd_zotero_auth)
    for command in (fetch, run):
        command.add_argument("--offline", type=Path, metavar="XML", help="从本地 Atom XML 读取候选")
    fetch.set_defaults(func=cmd_fetch)
    run.set_defaults(func=cmd_run)
    run.add_argument("--score", action="store_true", help="请求模型评分")
    run.add_argument(
        "--notes", action="store_true", help="为每篇论文生成结构化中文 Markdown 阅读笔记"
    )
    run.add_argument(
        "--affiliations", action="store_true", help="读取 PDF 首页并调用模型提取缺失的作者单位"
    )
    run.add_argument("--zotero", action="store_true", help="生成 Zotero 同步计划")
    run.add_argument("--apply", action="store_true", help="写状态和缓存，并执行 Zotero 同步")
    run.add_argument(
        "--library-context",
        action="store_true",
        help="评分时附带本地 Zotero 文库摘要（标题、标签、收藏夹名，不含摘要）",
    )
    run.add_argument(
        "--reconsider",
        action="store_true",
        help="忽略完成状态，重新处理全部候选（已评分论文仍会用缓存，不重复花费）",
    )
    return parser


def _tolerate_narrow_console() -> None:
    """Keep CJK output from crashing on a console that cannot encode it.

    Windows defaults to a legacy code page (cp1252, cp936, …) when the locale
    has not been switched to UTF-8. Printing Chinese help or a brief then raises
    UnicodeEncodeError and the CLI dies before doing anything. Replacing
    unrepresentable characters is better than a traceback; on a UTF-8 console
    this is a no-op.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(errors="replace")
        except (ValueError, OSError):
            pass


def main(argv: list[str] | None = None) -> int:
    _tolerate_narrow_console()
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
    except (tomllib.TOMLDecodeError, UnicodeError):
        print("配置格式无效。请检查 UTF-8 TOML 文件。", file=sys.stderr)
        return 1
    except OSError:
        print("无法读取配置文件。请检查 --config 路径和权限。", file=sys.stderr)
        return 1
    except (ValueError, OverflowError) as exc:
        print(f"配置无效。{exc}", file=sys.stderr)
        return 1

    try:
        return args.func(args, config)
    except (ValueError, OverflowError) as exc:
        print(f"运行参数或数据无效。{exc}", file=sys.stderr)
    except (OSError, sqlite3.Error):
        print("无法读写报告或状态。请检查 data_dir、权限和可用空间。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
