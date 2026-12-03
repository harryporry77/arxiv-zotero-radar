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
    result = run_pipeline(
        config, offline=args.offline, score=args.score, zotero=args.zotero, apply=args.apply,
        reconsider=getattr(args, "reconsider", False),
    )
    summary = RunSummary.from_run(result, zotero_requested=args.zotero)
    print(render_summary(summary))
    # Keep machine-readable failures on stderr so scripts and older callers that
    # only read stderr still see them.
    _show_source_errors(result.source_errors)
    if result.zotero_error:
        print(f"Zotero: {result.zotero_error}", file=sys.stderr)
    if result.pending:
        print(f"{result.pending} 条代表记录待处理。请查看简报后重试。", file=sys.stderr)
    return int(bool(result.source_errors or result.pending or result.zotero_error))


def cmd_doctor(args: argparse.Namespace, config: Config) -> int:
    report = run_checks(config)
    print(render(report))
    return 0 if report.ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="radar", description="论文雷达")
    parser.add_argument("--config", type=Path, help="指定 TOML 配置文件")
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="抓取 arXiv 并输出原有格式的 JSON")
    run = commands.add_parser("run", help="发现、生成简报并按需同步到 Zotero")
    doctor = commands.add_parser("doctor", help="检查代理、数据源、Zotero 与模型服务")
    doctor.set_defaults(func=cmd_doctor)
    for command in (fetch, run):
        command.add_argument("--offline", type=Path, metavar="XML", help="从本地 Atom XML 读取候选")
    fetch.set_defaults(func=cmd_fetch)
    run.set_defaults(func=cmd_run)
    run.add_argument("--score", action="store_true", help="请求模型评分")
    run.add_argument("--zotero", action="store_true", help="生成 Zotero 同步计划")
    run.add_argument("--apply", action="store_true", help="写状态和缓存，并执行 Zotero 同步")
    run.add_argument(
        "--library-context", action="store_true",
        help="评分时附带本地 Zotero 文库摘要（标题、标签、收藏夹名，不含摘要）",
    )
    run.add_argument(
        "--reconsider", action="store_true",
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
