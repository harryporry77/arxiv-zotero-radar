# arxiv-zotero-radar

一个能**直接写进 Zotero** 的 arXiv / OpenAlex 论文雷达。

大多数 arXiv 日报工具止步于「生成一份 Markdown 让你自己看」。这个项目的目标是把最后一公里
也走完：抓取 → 去重 → 三维打分 → 写进 Zotero（分类 + 标签 + PDF）→ 生成中文简报。

> **状态：0.1.0-alpha / 第一周骨架。** 目前只实现了「arXiv 抓取 → JSON 输出」。

---

## 为什么是它

| | arXiv 日报工具 | 文献管理器 | arxiv-zotero-radar |
|---|---|---|---|
| 自动抓取 | ✅ | ❌ | ✅ |
| 跨源去重（arXiv / OpenAlex / Crossref） | ❌ | 部分 | ✅ |
| 按你的研究方向打分 | 关键词 | ❌ | ✅ 三维打分 |
| 直接入库 Zotero | ❌ | 手动 | ✅ |
| 零成本（无付费 API） | — | — | ✅ |

---

## 环境要求

- Python **3.11+**（用到 `tomllib` 和 `dataclass(slots=True)`）
- 零第三方运行时依赖 —— 第一周刻意的选择，见下方「设计取舍」

## 安装

```bash
git clone https://github.com/harryporry77/arxiv-zotero-radar.git
cd arxiv-zotero-radar
uv venv && uv pip install -e ".[dev]"
```

## 使用

```bash
# 真抓一次（会向 arXiv 发一个请求，遵守 3 秒礼貌间隔）
radar fetch

# 输出在 data/runs/<时间戳>.json，同时更新 data/latest.json

# 用本地 XML 跑一遍解析逻辑，完全不联网（调试用）
radar fetch --offline tests/fixtures/arxiv_sample.xml
```

配置在 `config.toml`。想放私密配置就新建 `config.local.toml`，它会覆盖同名项，并且不进 git。

## 开发

```bash
pytest        # 全部离线，不碰网络
ruff check .
```

---

## 设计取舍

**为什么第一周一个依赖都不装？**
一个开源项目最大的劝退点是 `pip install` 失败。arXiv 给的是 Atom XML，
标准库的 `xml.etree.ElementTree` 够用；配置是 TOML，3.11 起标准库自带 `tomllib`；
CLI 用 `argparse`。等某件事标准库真的做不动了（比如 HTTP 重试、并发），再引依赖。

**为什么 `fetch/arxiv.py` 拆成 `build_query` / `parse_feed` / `fetch_arxiv` 三个函数？**
解析和联网混在一起，改一行解析逻辑就得真去打一次 arXiv —— 测试慢、不稳定、还会被限速。
现在 `parse_feed` 是纯函数，拿一段 XML 字符串就能测。

**为什么 `Paper` 只做数据、不含行为？**
它是 3 个数据源和 3 个输出端之间的公共契约。源越多、出口越多，把它固定成
一种形状的收益就越大：N×M 的适配问题退化成 N+M。

**为什么现在不写 Sink / Source 抽象基类？**
只有一个实现的时候写 ABC 是投机，签名八成会猜错。等第三个实现出现、共性真的显现了再抽。
（架构上确实要有 Source 和 Sink 这两个概念，但「概念存在」和「现在就写基类」是两件事。）

---

## 路线图

- [x] **第 1 周** — arXiv 抓取 → JSON，能跑能测
- [ ] 第 2 周 — OpenAlex + Crossref 数据源；三层去重（ID / Zotero 库比对 / 标题指纹）
- [ ] 第 3 周 — 三维 LLM 打分（本领域相关 / 方法可迁移 / 新颖度）
- [ ] 第 4 周 — Zotero sink（本地 API 写入：分类 + 标签 + PDF）
- [ ] 第 5 周 — 中文简报 + 主题聚类

## 许可

MIT
