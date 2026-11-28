"""数据源。

每个来源一个模块，对外只暴露一个 fetch_*() 函数：

    fetch_arxiv(config) -> list[Paper]

子模块之间不互相 import。以后加 OpenAlex，就是新加一个 openalex.py，
cli.py 里多一行调用 —— 不用动已有的任何代码。
"""

from .arxiv import build_query, fetch_arxiv, parse_feed

__all__ = ["build_query", "fetch_arxiv", "parse_feed"]
