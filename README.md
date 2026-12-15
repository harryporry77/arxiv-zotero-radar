# arxiv-zotero-radar

[English](README.en.md)

可自定义研究兴趣的本地论文雷达：多源发现 → 去重 → 可选三维评分 → 中文简报 → Zotero 增量入库。默认提供语音增强和音频语言模型示例，核心流程不限定学科。

**状态：alpha。** 下列功能已实现并通过本地与托管 CI 验证（Windows 与 Linux，Python 3.11 / 3.14）。真实环境的结果仍取决于网络、代理与账号配额。

| 功能 | 当前范围 |
| --- | --- |
| arXiv、OpenAlex、Crossref、DOAJ | 可配置来源，可组合启用；arXiv 默认启用，其余需显式开启 |
| 去重与完成状态 | 标识优先、保守标题匹配；只有真正入库的论文才归档 |
| 三维评分 | 相关性、方法可迁移性、新颖度；两种后端可选，显式 `--score` |
| 决策依据 | 说明综合分如何算出、哪个维度主导、落在哪一档 |
| 库感知评分 | 可选附带本地文库摘要，判断是延续已有方向还是开新方向；默认关闭 |
| JSON 与中文简报 | 离线可运行，保留未评分候选与处理错误 |
| AI Markdown 笔记 | 每篇独立笔记：研究问题、方法、发现、贡献、局限与可借鉴点；仅基于摘要，不读取 PDF；启用 Zotero 同步时可随论文入库 |
| Zotero | 默认预览；显式执行才写入，含父条目、标签、分析笔记、AI 阅读子笔记与 PDF 附件 |
| PDF | 默认创建链接附件；文件存储模式目前限定直接 arXiv PDF |
| 环境自检 | `radar doctor` 一次检查代理、各数据源、Zotero 与模型服务 |

## 安装与离线演示

需要 Git、[uv](https://docs.astral.sh/uv/) 和 Python 3.11+。在 PowerShell 或 Bash 中执行：

```sh
git clone https://github.com/harryporry77/arxiv-zotero-radar.git
cd arxiv-zotero-radar
uv venv
uv pip install -e .
uv run --no-project radar run --offline tests/fixtures/arxiv_sample.xml
```

示例生成两篇论文的 JSON 与中文 Markdown，不调用模型或 Zotero。安装过程可能下载构建依赖。结果保存在 `data/runs/`，最新入口为 `data/latest.json` 和 `data/latest.md`。配对快照应使用 `runs/` 中同名的 JSON/Markdown；最新入口分别更新。

联网运行 `uv run --no-project radar run`。原命令 `radar fetch` 仍可用于仅抓取 arXiv 并输出 JSON。

## 设置自己的研究兴趣

在 `config.local.toml` 中配置自然语言兴趣：

```toml
[scoring]
focus = "语音增强、实时降噪和音频语言模型，关注可迁移的方法"
```

**兴趣用于评分；检索范围另行配置。** arXiv 使用 `search.categories` 和 `lookback_days`，OpenAlex/Crossref 使用各自的查询与日期。只改兴趣不会自动搜索另一个领域。完整示例见 [音频研究](examples/audio.toml)、[生成建模与可解释性方法](examples/methods.toml) 和 [分子机器学习](examples/molecular-ml.toml)。

用 `uv pip install -e .` 从仓库安装后（示例配置不在 wheel 内），在仓库根目录运行：

```sh
uv run --no-project radar --config examples/audio.toml run
```

示例配置的输出路径相对于示例文件，最终写入仓库 `data/` 下各自的目录。默认读取 `config.toml` 并合并 `config.local.toml`；显式 `--config` 仅读取指定文件及代码默认值，路径相对于当前工作目录解析。

## 可选评分与 Zotero

```sh
# 配置 ECNU_API_KEY 后评分
uv run --no-project radar run --score

# 读取本地 Zotero 并预览预计动作
uv run --no-project radar run --score --zotero

# 配置授权后执行写入，并提交完成状态
uv run --no-project radar run --score --zotero --apply

# 为每篇论文生成结构化中文 Markdown 阅读笔记（不读取 PDF）
uv run --no-project radar run --notes --apply

# 入库时同时创建 Zotero AI 阅读子笔记，并保存本地 Markdown
uv run --no-project radar run --score --notes --zotero --apply

# 可选：读取 PDF 首页，为阅读笔记补充作者单位统计（会把首页文本发送给模型）
uv run --no-project radar run --score --notes --affiliations --zotero --apply
```

数据源包括 arXiv、OpenAlex、Crossref 和 DOAJ，可按需组合启用，跨源按 DOI 与 arXiv ID 去重。arXiv 高频访问可能返回 403，此时其他来源照常工作。

评分有两种后端：`chat` 走 OpenAI 兼容接口并给出中文理由；`decision` 走结构化接口，重复调用结果完全一致，但只返回档位概率与置信度。服务资格与额度取决于用户账户。OpenAlex 匿名访问有有限额度，密钥使用 `OPENALEX_API_KEY`。

先跑 `radar doctor` 可以一次性检查代理、数据源、Zotero 与模型服务，不必等抓取失败才发现配置问题。

Zotero 写入需要 Zotero 10+。先运行 `uv run --no-project radar zotero-auth`，在 Zotero 官方对话框中选择 **Always Allow**；密钥会保存到私有 `data/credentials/zotero.json`（Windows 上仅当前用户可访问），之后可直接使用 `--apply`。也可设置 `ZOTERO_LOCAL_API_KEY` 代替保存凭据；Web API 密钥与本地密钥不同。建议首先在专用测试库验证，预览不会修改库或完成状态。

无 `--score` 时，Zotero 流程将未评分候选列为待评估。`--apply` 也可用于仅生成报告的流程，表示提交完成状态与成功评分缓存。全部候选都会出现在报告中；默认不按评分档位隐藏论文。已标记的分析笔记目前保留，不自动更新。

[使用手册与完整配置](docs/usage.md)说明退出码、失败重跑、状态作用域和当前限制。

## 开发与质量

```sh
uv pip install -e ".[dev]"
uv run --no-project python -m pytest
uv run --no-project ruff check .
uv build
```

已在 Windows Python 3.11/3.14 各通过 294 项测试，并在仓库外验证 wheel 与源码包安装后的离线入口。2026-12-15 验收包括：arXiv/OpenAlex/Crossref/DOAJ 小批抓取、真实模型评分与 Markdown 笔记、Zotero 桌面持久授权、真实写入、PDF 链接转存储、强制重跑幂等及 `radar doctor` 自检。DOAJ 在该网络返回过 502；无摘要记录按设计保留为待处理。完整记录见[发布验收](docs/release-validation-2026-12-15.md)。本地结果不代表最新提交的托管 CI，Linux 仍未经实机验证。

[贡献指南](CONTRIBUTING.md) · [使用手册](docs/usage.md) · [Alpha 验收](docs/alpha-acceptance.md) · [路线图](docs/roadmap.md) · [更新日志](CHANGELOG.md) · [MIT 许可](LICENSE)
