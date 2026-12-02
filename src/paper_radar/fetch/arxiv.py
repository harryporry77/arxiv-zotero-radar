"""arXiv 数据源。

拆成两个纯函数，是这一周最重要的设计决定：

    build_query()  配置 -> 查询字符串   （纯函数，好测）
    parse_feed()   XML 文本 -> list[Paper]（纯函数，好测）
    fetch_arxiv()  上面两个 + 网络     （薄薄一层，只有一个函数需要联网）

不要让「解析」和「请求网络」搅在一起。否则每次改解析逻辑都得真的去
打一次 arXiv，测试又慢又不稳定，还会被他们的礼貌限速卡住。

arXiv Atom API 文档：https://info.arxiv.org/help/api/user-manual.html
"""

from __future__ import annotations

import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError, URLError

from ..config import Config, SearchConfig
from ..models import Author, Paper
from ..state.identity import normalize_arxiv_id, normalize_doi
from .http import SourceError

# Atom / arXiv 的命名空间。不带命名空间直接找 "entry" 是找不到的，这是新手最常踩的坑
NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
}

# 上一次请求的时间戳，模块级。用来保证两次请求之间至少间隔 min_interval_sec
_last_request_at: float = 0.0


# ---------------------------------------------------------------- 查询
def build_query(search: SearchConfig) -> str:
    """把配置翻译成 arXiv 的查询语法。

    生成形如：
        cat:eess.AS AND submittedDate:[202611250000 TO 202611282359]

    为什么要限 submittedDate 而不是直接用 sortBy=submittedDate？
    因为按提交时间排序只会把新论文排前面，老论文还堆在后面，
    我们只想要「最近 N 天」，得靠日期区间真正切掉。
    """
    if not search.categories:
        raise ValueError("search.categories 不能为空，至少给一个 arXiv 分类")

    # 分类之间是 OR，外面再和日期区间 AND
    cat_part = " OR ".join(f"cat:{c}" for c in search.categories)

    now = datetime.now(UTC)
    start = now - timedelta(days=search.lookback_days)
    # arXiv 的 submittedDate 只认到「日」，格式 YYYYMMDDHHMM
    window = f"submittedDate:[{start:%Y%m%d}0000 TO {now:%Y%m%d}2359]"

    if len(search.categories) > 1:
        return f"({cat_part}) AND {window}"
    return f"{cat_part} AND {window}"


def build_url(config: Config, query: str, start: int = 0) -> str:
    params = {
        "search_query": query,
        "start": str(start),
        "max_results": str(config.arxiv.max_results),
        # 分页时按提交时间倒序，保证每次翻页拿到的是同一批
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    return f"{config.arxiv.base_url}?{urllib.parse.urlencode(params)}"


# ---------------------------------------------------------------- 解析
def _text(node: ET.Element | None, path: str) -> str:
    """取字段文本并压掉换行。摘要里常有换行，直接存进 JSON 会很难看。"""
    if node is None:
        return ""
    el = node.find(path, NS)
    if el is None or el.text is None:
        return ""
    return " ".join(el.text.split())


def _entry_to_paper(entry: ET.Element) -> Paper:
    # <id> 形如 http://arxiv.org/abs/2401.12345v1，末段才是真正的 ID
    raw_id = _text(entry, "atom:id")
    source_id = normalize_arxiv_id(raw_id, keep_version=True)

    authors = []
    for a in entry.findall("atom:author", NS):
        name = _text(a, "atom:name")
        if name:
            # arXiv 的 <arxiv:affiliation> 经常是空的，取到就用、取不到就 None
            authors.append(Author(name=name, affiliation=_text(a, "arxiv:affiliation") or None))

    categories = [c.get("term", "") for c in entry.findall("atom:category", NS)]
    categories = [c for c in categories if c]

    # PDF 链接藏在 <link rel="related" title="pdf"> 里，不是 rel="alternate"
    pdf_url = ""
    for link in entry.findall("atom:link", NS):
        if link.get("title") == "pdf":
            pdf_url = link.get("href", "")
            break

    return Paper(
        source="arxiv",
        source_id=source_id,
        title=_text(entry, "atom:title"),
        abstract=_text(entry, "atom:summary"),
        authors=authors,
        categories=categories,
        published=_text(entry, "atom:published"),
        updated=_text(entry, "atom:updated"),
        url=raw_id,
        pdf_url=pdf_url,
        doi=normalize_doi(_text(entry, "arxiv:doi")),
        arxiv_id=normalize_arxiv_id(source_id),
    )


def parse_feed(xml_text: str) -> list[Paper]:
    """把一段 Atom XML 变成 list[Paper]。不联网，纯函数。

    arXiv API 错误条目使用指向 API 错误文档的 ID。
    """
    root = ET.fromstring(xml_text)
    if root.tag != f"{{{NS['atom']}}}feed":
        raise SourceError("arXiv returned a response without an Atom feed")
    papers = []
    for entry in root.findall("atom:entry", NS):
        entry_id = _text(entry, "atom:id")
        if "/api/errors" in entry_id:
            raise SourceError(f"arXiv API error: {_text(entry, 'atom:summary')}")
        paper = _entry_to_paper(entry)
        if paper.source_id:
            papers.append(paper)
    return papers


# ---------------------------------------------------------------- 抓取
def _respect_rate_limit(min_interval_sec: float) -> None:
    """arXiv 明确要求「请求之间至少 3 秒」，超了会被封 IP。这里老老实实等。"""
    global _last_request_at
    elapsed = time.monotonic() - _last_request_at
    if elapsed < min_interval_sec:
        time.sleep(min_interval_sec - elapsed)
    _last_request_at = time.monotonic()


_RETRYABLE_STATUS = frozenset({408, 429})
_ARXIV_RETRIES = 2
_ARXIV_TIMEOUT = 60.0


def _is_retryable_status(status: int) -> bool:
    return status in _RETRYABLE_STATUS or 500 <= status <= 599


def fetch_arxiv(config: Config, *, sleep: bool = True) -> list[Paper]:
    """主入口：查 arXiv，返回统一格式的论文列表。

    只有一个请求（不分页）。原因：把 max_results 设到 200 已经覆盖了
    eess.AS + cs.SD 三天的量；真到需要翻页那天，再在 cli 里循环 start 参数。
    过早写分页 = 写了没人测的分支。

    请求会重试：arXiv 在高频访问时既可能返回 5xx/429，也可能直接掐断 TLS
    连接（实测出现 `SSL: UNEXPECTED_EOF_WHILE_READING`）。不重试的话，一次
    网络抖动就会让整轮抓取失败，报告里只剩一条来源错误。
    """
    query = build_query(config.search)
    url = build_url(config, query)

    req = urllib.request.Request(url, headers={"User-Agent": config.arxiv.user_agent})
    last_error: Exception | None = None
    for attempt in range(_ARXIV_RETRIES + 1):
        if sleep:
            _respect_rate_limit(config.arxiv.min_interval_sec)
        try:
            with urllib.request.urlopen(req, timeout=_ARXIV_TIMEOUT) as resp:
                raw = resp.read()
            return parse_feed(raw.decode("utf-8"))
        except HTTPError as exc:
            exc.close()
            last_error = exc
            if not _is_retryable_status(exc.code) or attempt == _ARXIV_RETRIES:
                raise
        except (URLError, OSError) as exc:
            # Includes ssl.SSLError / ConnectionResetError during urlopen or read.
            last_error = exc
            if attempt == _ARXIV_RETRIES:
                raise
        if attempt < _ARXIV_RETRIES:
            time.sleep(2 ** (attempt + 1))
    raise last_error  # pragma: no cover - loop always returns or raises
