"""统一的数据形状。

为什么需要一个 models.py？
因为将来会有 3 个数据源（arXiv、OpenAlex、Crossref）和 3 个输出端
（Markdown、Zotero、Obsidian）。如果每个源各自吐自己的 dict，
那问题就从 3+3 变成了 3×3 —— 每个源和每个出口之间都要单独适配一遍。

中间插一个 Paper，形状固定，就退化成 3+3。
这是这个项目里**唯一**一个值得现在就抽象的东西，因为它注定会分叉。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(slots=True)
class Author:
    name: str
    # arXiv 不提供 ORCID，OpenAlex 提供。先留着，将来做「作者追踪」用得上
    affiliation: str | None = None


@dataclass(slots=True)
class Paper:
    """一篇论文。字段够用就好，不要提前想「万一以后要 X」。"""

    # ---- 身份 ----
    # 源内唯一 ID。arXiv 是 "2401.12345v1"，OpenAlex 是 "W1234567890"
    source: str
    source_id: str
    title: str

    # ---- 内容 ----
    abstract: str = ""
    authors: list[Author] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    # ISO 8601 字符串，UTC。存字符串不存 datetime：
    # 方便直接写进 JSON，也避免时区坑在核心逻辑里扩散
    published: str = ""
    updated: str = ""

    # ---- 链接 ----
    url: str = ""  # 摘要页
    pdf_url: str = ""

    # ---- 由后续模块填充（本周留空） ----
    score_relevance: float | None = None
    score_transferable: float | None = None
    score_novelty: float | None = None
    doi: str = ""
    arxiv_id: str = ""

    # ---- 关键方法 ----
    def fingerprint(self) -> str:
        """标题指纹，用于「本机 Zotero 里可能已经有这篇」的模糊匹配。

        统计：arXiv 收录后上了期刊、标题被出版社改了个标点，ID 就对不上了，
        但标题几乎一样。所以去重必须有两道：ID 精确 + 标题模糊。
        """
        return normalize_title(self.title)

    def to_dict(self) -> dict:
        return asdict(self)


def normalize_title(title: str) -> str:
    """把标题压成可比较的指纹。

    做三件事：小写、只留字母数字、去掉所有标点空格。
    "Attention Is All You Need!" 和 "attention is all you need"
    必须得到同一个结果，否则去重会漏。
    """
    return "".join(ch for ch in title.lower() if ch.isalnum())
