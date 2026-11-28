"""命令行入口。整个项目里**只有这个文件**允许制造副作用。

    radar fetch            # 抓一次，写出 data/latest.json
    radar fetch --offline tests/fixtures/arxiv_sample.xml
                           # 拿本地 XML 跑，不发网络请求（调试解析逻辑用）

为什么不引 argparse 之外的 CLI 库（click / typer）？
因为 argparse 够用，而且少一个依赖就少一个别人装不上的理由。
等子命令超过 5 个再说。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import load_config
from .fetch import arxiv as arxiv_source
from .sinks import json_out


def cmd_fetch(args: argparse.Namespace) -> int:
    config = load_config(args.config)

    if not config.arxiv.enabled:
        print("config.toml 里 sources.arxiv.enabled = false，没东西可抓", file=sys.stderr)
        return 1

    if args.offline:
        # 离线模式：走同一条解析路径，只是数据来自本地文件。
        # 这样调试解析时不会碰 arXiv，也不会被 3 秒限速拖慢。
        xml = Path(args.offline).read_text(encoding="utf-8")
        papers = arxiv_source.parse_feed(xml)
        print(f"[离线] 解析 {args.offline}")
    else:
        papers = arxiv_source.fetch_arxiv(config)

    if not papers:
        print("抓到 0 篇。检查一下 search.categories 和 lookback_days？", file=sys.stderr)
        return 1

    path = json_out.write_json(papers, config.resolve_data_dir())
    print(f"抓到 {len(papers)} 篇 -> {path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="radar", description="arXiv 论文雷达")
    p.add_argument("--config", help="配置文件路径，默认读 ./config.toml")
    sub = p.add_subparsers(dest="command", required=True)

    f = sub.add_parser("fetch", help="抓取论文并输出 JSON")
    f.add_argument("--offline", metavar="XML", help="从本地 XML 解析，不联网")
    f.set_defaults(func=cmd_fetch)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
