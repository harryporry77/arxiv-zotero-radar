"""arxiv-zotero-radar —— 抓 arXiv / OpenAlex，打分后写进 Zotero。

分层约定（跟着这个分，就不会写成意大利面）：

    models.py     纯数据：Paper 是什么形状
    fetch/        数据源。一个文件一个来源，统一吐出 list[Paper]
    filter/       过滤与去重（本周空着，第 2-3 周填）
    score/        相关性打分（第 3-4 周）
    sinks/        输出端。Markdown / Zotero / Obsidian 各一个
    config.py     读 config.toml
    cli.py        把上面这些串起来

规矩只有一条：除 cli.py 之外，任何模块都不许自己读写项目目录
（不读配置、不建 data/、不写文件）。数据和副作用都由调用方传进来，
这样每个模块都能在测试里被单独叫起来。
"""

__version__ = "0.2.0a1"
