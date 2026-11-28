# 论文雷达使用手册

## 命令

```text
radar [--config TOML] fetch [--offline XML]
radar [--config TOML] run [--offline XML] [--score] [--zotero] [--apply]
```

`--config` 放在子命令前。以下命令可在仓库根目录运行。

```powershell
radar fetch --offline tests/fixtures/arxiv_sample.xml
radar run --offline tests/fixtures/arxiv_sample.xml
radar --config config.toml run
radar --config config.local.toml run --score --zotero
radar --config config.local.toml run --score --zotero --apply
```

- `fetch` 保留 arXiv 和原 JSON 格式，包含 `generated_at`、`count` 和 `papers`。arXiv 禁用、抓取失败或结果为空时返回 1。
- `run` 默认从启用的数据源抓取，生成 JSON 和中文 Markdown。使用 `--offline XML` 时，候选全部来自本地 Atom 文件。只有带上 `--score` 才会访问模型。带上 `--zotero` 会读取明确配置的本地 Zotero 库，带上 `--zotero --apply` 会执行同步。运行离线样例时，单独的 `--offline` 不访问数据源、模型或 Zotero。
- 默认运行和 Zotero 预览可以生成报告。加上 `--apply` 才会提交完成状态并缓存成功评分。缺少模型密钥、评分失败和需要评分但缺少摘要的候选会保留在报告里，供后续处理。省略 `--score` 时，未评分是正常结果。
- `run` 返回 0 表示已完成请求的报告与处理，或已生成请求的预览。有效查询返回零篇时仍生成报告并返回 0。数据源失败、评分待处理、Zotero 审核或同步待处理、配置或文件错误会返回 1。部分失败时仍报告健康来源和候选。命令行语法错误由 argparse 返回 2。

使用默认配置时，当前目录的 `config.local.toml` 逐项覆盖 `config.toml`，缺省值来自代码。显式 `--config config.local.toml` 只读该文件，缺省值仍来自代码。相对 `data_dir` 以配置所在目录为基准。

## 配置

| TOML 段 | 字段 |
| --- | --- |
| `[project]` | `data_dir` 默认 `data`。 |
| `[sources.arxiv]` | `enabled`、`base_url`、`user_agent`、`max_results`、`min_interval_sec`。默认启用。 |
| `[search]` | arXiv 的 `categories` 和 UTC `lookback_days`。公开配置提供音频分类示例。 |
| `[sources.openalex]` | `enabled`、`query`、`from_date`、`to_date`、`max_results`、`page_size`（1–100）、`timeout`、`retries`、`user_agent`、`api_key_env`。默认禁用。 |
| `[sources.crossref]` | `enabled`、`query`、`from_date`、`to_date`、`max_results`、`page_size`（1–1000）、`timeout`、`retries`、`user_agent`、可选 `mailto`。默认禁用。 |
| `[llm]` | `base_url`、`model`（示例 `ecnu-max`）、`api_key_env`（默认 `ECNU_API_KEY`）。`provider` 保留为兼容字段。端点须支持 `POST /chat/completions`。 |
| `[scoring]` | `focus`、`transferable_weight`（默认 0.8）、`novelty_floor`（默认 0.5）、`enabled`、`timeout`、`retries`、`retry_backoff`、`max_retry_delay`。调用模型仍需要 `--score`。 |
| `[zotero]` | `base_url`（默认 `http://127.0.0.1:23119`）、`library`（默认 `users/0`，也可使用 `groups/<ID>`）、可选 `collection_key`、`pdf_mode`（`link`、`store`、`skip`）、`timeout`、`max_pdf_bytes`。 |

OpenAlex 和 Crossref 的发布日期包含两端，接受 TOML 日期或带引号的 `YYYY-MM-DD`。省略任一端代表该方向不限日期。OpenAlex 密钥环境变量默认 `OPENALEX_API_KEY`。匿名访问有有限配额，当前客户端在匿名模式下只处理单页，`max_results` 应小于或等于 `page_size`。Crossref 联系邮箱可写在私有配置中。[OpenAlex 认证说明](https://help.openalex.org/api/authentication/)

模型配置中的名称由服务或用户定义，评分与模型能力取决于配置的后端。公开配置只保留环境变量名。运行时从配置指定的环境变量取模型和 OpenAlex 密钥，执行 Zotero 写入时从 `ZOTERO_LOCAL_API_KEY` 取本地 bearer key。Zotero 写入需要支持本地写 API 的 Zotero 10 或更新版本。当前 CLI 假定调用者已有可复用的授权密钥，需要按官方流程取得并授权。该流程尚未集成到 CLI。[Zotero 本地 API 文档](https://www.zotero.org/support/dev/web_api/v3/local_api)

### 自定义研究兴趣

`scoring.focus` 是给评分模型的研究目标。检索范围由配置中的 arXiv 分类、日期和各来源查询单独设定。比如，可将下面的内容放入 `config.local.toml`，然后运行 `radar run --score`。

```toml
[search]
categories = ["cond-mat.mtrl-sci"]
lookback_days = 7

[sources.openalex]
enabled = true
query = "metal fatigue crack propagation"
from_date = 2025-01-01

[scoring]
focus = "金属材料疲劳与裂纹扩展，优先考虑可验证的寿命预测方法"
```

检索一组固定候选时，也可使用 `--offline XML --score` 来比较不同 `focus` 对评分的影响。改动 `focus` 会重建评分缓存和完成状态所用的作用域。不同模型或政策的评分应视为各自配置下的优先级估计。

## 报告、状态与重试

默认综合分为 `max(相关性, 0.8 × 方法可迁移性) × (0.5 + 0.05 × 新颖度)`。综合分至少 8 时建议入库并生成笔记，6 至不足 8 时建议入库待评估，4 至不足 6 时只进入简报，低于 4 时建议忽略。所有档位及未评分候选均出现在报告中。请求 Zotero 同步时，无评分的默认流程将候选标为待评估。明确要求评分时，无法完成评分的候选会停在评分阶段。

每次运行保存在 `data/runs/`，使用 UTC 时间和随机唯一标识。一次 `run` 的 JSON 和 Markdown 文件使用相同的文件名主体。固定入口 `latest.json` 和 `latest.md` 分别原子替换，两个文件共同更新时存在短暂窗口，并行运行时也可能来自不同批次。按 `runs/` 中的匹配文件名消费成对快照。之后执行 `fetch` 会更新 `latest.json`，Markdown 由 `run` 生成。

JSON 的 `papers` 保存原始候选，`processing` 按相同顺序给出代表记录、处理状态、评分决策和 Zotero 结果，`source_errors` 保留各来源的错误。代表记录成功后才一并提交确认属于同组的原始身份。已完成的候选仍出现在每次报告中，`already_complete` 表示该工作流已处理，既往评分可从原运行报告查看。

每个工作流的 SQLite 完成记录位于 `data/state/`。作用域包括离线或在线、在线来源配置、请求的评分配置与输出端，以及 Zotero 的 loopback 地址、本地服务实例 ID、库、收藏夹和 PDF 处理。Zotero 的预览和执行都会读取库的收藏夹端点以验证实例。只有报告生成成功并完成必要步骤的记录才提交状态。模型评分缓存位于 `data/score-cache/`，以论文证据和评分配置为键，保存成功结果，并允许预览读取。来源身份相同的新版本通常仍匹配既有完成记录。

如果 Zotero 写入后进程退出，或报告、状态保存失败，已执行的 Zotero 写入可能早于完成记录。下一次执行 `--apply` 时，Zotero 同步会查找已有论文和子项，再继续缺失步骤。遇到歧义标题会保留人工审核候选。已有带雷达标记的笔记会保留。PDF 链接模式只创建 URL 附件，存储模式会下载并注册 PDF，下载或上传失败可重试。跨文件和 Zotero 写入没有单一事务，报告中可能留下部分成功的历史记录。

## Python 接口与验证

- `paper_radar.config.load_config(path=None)` 加载配置和各模块适配器配置。环境密钥在主动调用阶段解析。
- `paper_radar.pipeline.discover(config, offline=None)` 返回原始候选和按来源归类的错误。 `run_pipeline(config, *, offline=None, score=False, zotero=False, apply=False)` 执行一次工作流并返回报告路径、候选数、错误和待处理数。
- `paper_radar.pipeline.workflow_state(config, *, offline, score, zotero_server_id="")` 返回相同工作流配置对应的 `SeenState`。
- `paper_radar.sinks.json_out.write_json(papers, data_dir)` 写出兼容的 `fetch` 产物。 `write_reports(payload, data_dir, *, markdown=None)` 写出唯一运行快照并更新最新入口。可使用 `paper_radar.sinks.markdown_out.render_brief(papers, results)` 从内存数据离线重现候选简报。

M5 在 Windows 本地验证。Python 3.11 和 3.14 的整套 pytest 测试各通过 117 项，Ruff 通过，并用 `uv build` 构建 wheel 及 sdist。在干净的 Python 3.11 环境安装 wheel，运行真实 `radar` 入口处理两篇离线样例。模型和 Zotero 集成测试使用回环地址模拟服务，来源失败使用本地替身验证。模型端点、真实 Zotero 写入和托管 CI 结果均未在本次验收中验证。后续真实 arXiv 抓取配合本地兼容网关评分、以及只读 Zotero 预览已单独冒烟，详见[已知问题](known-issues.md)。
