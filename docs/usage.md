# 论文雷达使用手册

## 命令

```text
radar [--config TOML] fetch [--offline XML]
radar [--config TOML] run [--offline XML] [--score] [--notes] [--affiliations] [--zotero] [--apply] [--library-context]
radar [--config TOML] doctor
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
- `doctor` 检查代理、数据源、Zotero 与模型服务，只读，全部必需项通过时返回 0，否则返回 1。详见下文「网络与代理」。
- `run` 结束时在终端打印简报：分档统计、写入条数、每篇的分数与档位、来源错误，以及完整简报和数据快照的路径。详细内容仍写入 Markdown 文件。
- `run` 默认从启用的数据源抓取，生成 JSON 和中文 Markdown。使用 `--offline XML` 时，候选全部来自本地 Atom 文件。只有带上 `--score` 才会访问模型。带上 `--zotero` 会读取明确配置的本地 Zotero 库，带上 `--zotero --apply` 会执行同步。运行离线样例时，单独的 `--offline` 不访问数据源、模型或 Zotero。
- 默认运行和 Zotero 预览可以生成报告。加上 `--apply` 才会提交完成状态并缓存成功评分。缺少模型密钥、评分失败和需要评分但缺少摘要的候选会保留在报告里，供后续处理。省略 `--score` 时，未评分是正常结果。
- `run` 返回 0 表示已完成请求的报告与处理，或已生成请求的预览。有效查询返回零篇时仍生成报告并返回 0。数据源失败、评分待处理、Zotero 审核或同步待处理、配置或文件错误会返回 1。部分失败时仍报告健康来源和候选。命令行语法错误由 argparse 返回 2。

使用默认配置时，当前目录的 `config.local.toml` 逐项覆盖 `config.toml`，缺省值来自代码。显式 `--config config.local.toml` 只读该文件，缺省值仍来自代码。相对 `data_dir` 以配置所在目录为基准。

## 配置

| TOML 段 | 字段 |
| --- | --- |
| `[project]` | `data_dir` 默认 `data`。 |
| `[sources.arxiv]` | `enabled`、`base_url`、`user_agent`、`max_results`、`min_interval_sec`。默认启用。 |
| `[search]` | arXiv 的 `categories` 和 UTC `lookback_days`。公开配置提供三份示例：`examples/audio.toml`（语音与音频，`eess.AS`/`cs.SD`/`eess.SP`）、`examples/methods.toml`（生成建模与可解释性，`cs.LG`/`cs.CL`/`cs.AI`）、`examples/molecular-ml.toml`（分子机器学习）。 |
| `[sources.openalex]` | `enabled`、`query`、`from_date`、`to_date`、`max_results`、`page_size`（1–100）、`timeout`、`retries`、`user_agent`、`api_key_env`。默认禁用。 |
| `[sources.crossref]` | `enabled`、`query`、`from_date`、`to_date`、`max_results`、`page_size`（1–1000）、`timeout`、`retries`、`user_agent`、可选 `mailto`。默认禁用。 |
| `[sources.doaj]` | `enabled`、`query`、`from_date`、`to_date`、`max_results`、`page_size`（1–100）、`timeout`、`retries`、`user_agent`。默认禁用。 |
| `[llm]` | `base_url`、`model`（示例 `ecnu-max`）、`api_key_env`（默认 `ECNU_API_KEY`）。`provider` 保留为兼容字段。端点须支持 `POST /chat/completions`。 |
| `[scoring]` | `focus`、`transferable_weight`（默认 0.8）、`novelty_floor`（默认 0.5）、`enabled`、`timeout`（默认 60 秒）、`retries`、`retry_backoff`、`max_retry_delay`、`temperature`（默认不发送）、`samples`（默认 1，最多 5）、`decision_margin`（默认 0.5）、`min_interval`（默认 0，最多 300 秒）、`use_library_context`（默认 false）、`backend`（`chat` 或 `decision`）、`note_threshold`（默认 8）、`review_threshold`（默认 6）、`brief_threshold`（默认 4）。调用模型仍需要 `--score`。 |
| `[notes]` | `enabled`（默认 false）、`output_dir`（默认 `notes`）、`timeout`（默认 90 秒）、`retries`、`retry_backoff`、`max_retry_delay`、`min_interval`、`max_notes`（0 表示不限）。 |
| `[affiliations]` | `enabled`（默认 false）、`timeout`（默认 60 秒，上限 180）、`max_pdf_bytes`（默认 25 MiB，上限 100 MiB）、`first_page_only`（默认 true）。 |
| `[zotero]` | `base_url`（默认 `http://127.0.0.1:23119`）、`library`（默认 `users/0`，也可使用 `groups/<ID>`）、可选 `collection_key`、`pdf_mode`（`link`、`store`、`skip`）、`timeout`、`max_pdf_bytes`。 |

OpenAlex 和 Crossref 的发布日期包含两端，接受 TOML 日期或带引号的 `YYYY-MM-DD`。省略任一端代表该方向不限日期。OpenAlex 密钥环境变量默认 `OPENALEX_API_KEY`。匿名访问有有限配额，当前客户端在匿名模式下只处理单页，`max_results` 应小于或等于 `page_size`。Crossref 联系邮箱可写在私有配置中。[OpenAlex 认证说明](https://help.openalex.org/api/authentication/)

模型配置中的名称由服务或用户定义，评分与模型能力取决于配置的后端。公开配置只保留环境变量名。运行时从配置指定的环境变量取模型和 OpenAlex 密钥，执行 Zotero 写入时从 `ZOTERO_LOCAL_API_KEY` 取本地 bearer key。Zotero 写入需要支持本地写 API 的 Zotero 10 或更新版本。推荐运行 `radar zotero-auth`：Zotero 会显示官方授权对话框，选择 **Always Allow** 获得可复用密钥。密钥保存到输出目录下的 `credentials/zotero.json`，Windows 上限制为当前用户访问，不会进入报告或 Git；CLI 不会打印密钥。`run --apply` 优先使用 `ZOTERO_LOCAL_API_KEY`，未设置时读取该文件。拒绝授权会停止写入；单次授权会在首次写入后失效，需要重新运行授权命令。[Zotero 本地 API 文档](https://www.zotero.org/support/dev/web_api/v3/local_api)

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

**评分存在波动。** 实测同一篇论文重复评分，综合分可在 7.65 与 9.0 之间变化，恰好跨过 8.0 档位。三个配置项用于应对：

- `samples`：设为 3 时对每篇采样三次并按维度取中位数，成本为三倍调用。默认 1。
- `temperature`：有值时随请求发送（0 到 2）。实测能降低但不能消除波动。
- `decision_margin`：综合分距 4/6/8 边界不超过该值时，报告标记 `borderline`，Markdown 提示「贴近档位边界」。默认 0.5。该标记只作提示，**不改变决策**；需要保守处理时应人工复核这些条目。
- `min_interval`：两次模型调用之间的最小间隔（秒）。有些端点按累计 token 限流且不返回 `Retry-After`，连续评分会被 429 打断；设置间隔可避免整批失败。默认 0，不额外等待。

遇到 429 且服务端没给等待时间时，客户端至少退避 15 秒再重试，而不是用亚秒级退避白白耗尽重试次数。

`scoring.timeout` 默认 60 秒，上限 120 秒。实测一次真实评分响应约 20 秒，旧的 20 秒默认值会把正常响应判成超时。慢模型或网络较差时可在 `[scoring]` 调高。

### AI Markdown 阅读笔记

`radar run --notes` 为每篇有摘要的论文生成独立 Markdown 文件，默认保存到 `data/notes/`。笔记包含一句话概括、研究问题、方法、主要发现、贡献、局限与证据边界、可借鉴点、待思考与追问，以及原始摘要。标题、作者、日期、DOI、arXiv 和链接由父条目提供，不在笔记头部重复罗列；独立 Markdown 文件可通过文件名和标题识别。可与 `--score`、`--zotero` 同时使用。

同时使用 `--notes --zotero --apply` 时，达到入库档位的论文会附带一篇 Zotero 子笔记，使用 `paper-radar:reading-note` 标签。Zotero 中保留标题、列表和引用等基本结构；本地 Markdown 文件仍会保存。已有 `paper-radar:analysis` 评分分析笔记与阅读笔记相互独立，不会互相覆盖。重跑按标签识别已有阅读笔记，不会重复创建。旧版笔记的重复文献信息头部会在同步时移除；若仍缺少单位章节，则补入新生成的单位统计。已有单位统计和笔记正文不覆盖，供人工核对后自行更新。

笔记只发送标题、摘要、作者、日期、标识和分类给已配置的模型服务，**不读取或发送 PDF、Zotero 摘要正文与附件**。提示词要求不得编造摘要未提供的实验细节，并在证据不足时标为“摘要未说明”。AI 笔记可能有误，引用前应核对原文。

成功笔记会写入 `data/note-cache/` 以便 `--apply` 重跑复用；失败不会缓存，也不会阻止简报或 Zotero 同步，但本轮返回非零退出码。可用 `notes.max_notes` 限制每轮调用量，`notes.output_dir` 更改输出目录。`--notes` 与 `notes.enabled = true` 均可开启，是否开启也计入工作流状态作用域。

### 作者单位统计（可选）

`radar run --affiliations` 会为缺少单位的论文读取首页 PDF，并把首页文本与作者名单发送给已配置的模型服务，提取结果写入 JSON 报告、阅读笔记和 Zotero 阅读子笔记。正文仍只依据摘要；单位统计单独标明证据来源。`[affiliations] enabled = true` 也可开启。该功能需要 `pypdf` 和模型密钥。

提示词只接受首页明确出现的公司、实验室或院校单位，不根据版权声明、邮箱域名或常识猜测；PDF 无法读取时仅在标题与作者顺序都精确匹配的情况下尝试 OpenAlex。单位可能遗漏或识别有误，引用前应核对原文。成功结果保存在 `data/affiliation-cache/`，只有 `--apply` 才写入缓存；单篇失败会记录错误，不阻止其他论文。

### 评分后端

`scoring.backend` 有两个取值：

| 取值 | 接口 | 特点 |
| --- | --- | --- |
| `chat`（默认） | `POST /chat/completions` | 返回自由文本 JSON，含每个维度的中文理由；重复调用会有波动 |
| `decision` | `POST /systemone` | 结构化评分，返回每档概率与置信度；**多次调用结果完全一致**，但没有成段的中文理由 |

`decision` 需要 `model = "ecnu-decision"`，二者不一致时启动即报错。它把每个维度当作 10 档有序量表，客户端映射到 0–10。因为结果是确定性的，`samples` 在该后端下自动按 1 次调用处理，不会浪费配额。

```toml
[llm]
model = "ecnu-decision"

[scoring]
backend = "decision"
```

两种后端共用同一套综合分公式、档位阈值与决策依据，切换不影响报告结构。

### 调整档位阈值

默认分档为：≥8 入库并生成笔记，≥6 入库待评估，≥4 仅简报，其余忽略。如果一轮跑下来几乎没有论文入库，说明阈值对当前条件偏严——可以下调：

```toml
[scoring]
note_threshold = 7.0
review_threshold = 5.0
brief_threshold = 3.5
```

必须满足 `0 ≤ brief < review < note ≤ 10`，否则配置加载时报错。阈值会写入每条评分结果，报告本身即可复现档位判断。

### 决策依据

每篇已评分论文都会附一段**决策依据**，写明综合分怎么算出来、哪个维度主导、落在哪个档位，以及是否贴近档位边界。这段文字由本地算术生成，不额外调用模型，因此不会与分数不一致。JSON 的 `processing[].score.decision_reason` 与 Markdown 的「决策依据」来自同一函数。

### 用本地文库辅助判断（可选）

`--library-context` 会在评分时附带一份本地 Zotero 文库摘要：文献总数、高频标签、收藏夹名、最近 60 篇标题。模型据此判断论文是延续了你已有的方向，还是开启了新方向，理由中会体现。

```sh
radar run --score --library-context
```

也可在配置中常开：

```toml
[scoring]
use_library_context = true
```

**这会把上述内容发送给模型服务**，因此默认关闭，需要显式开启。实现上只读取标题、标签和收藏夹名；**摘要正文和附件内容不会被读取或发送**。雷达自己写入的 `paper-radar:*` 标签会被排除。读取文库失败时不会中断运行，简报末尾会说明本轮按未启用处理。

文库摘要参与缓存键：切换是否附带文库，不会复用旧的评分缓存。

兴趣描述与评分实际效果的实验记录见[兴趣实验](focus-experiment-2026-11-30.md)。

每次运行保存在 `data/runs/`，使用 UTC 时间和随机唯一标识。一次 `run` 的 JSON 和 Markdown 文件使用相同的文件名主体。固定入口 `latest.json` 和 `latest.md` 分别原子替换，两个文件共同更新时存在短暂窗口，并行运行时也可能来自不同批次。按 `runs/` 中的匹配文件名消费成对快照。之后执行 `fetch` 会更新 `latest.json`，Markdown 由 `run` 生成。

JSON 的 `papers` 保存原始候选，`processing` 按相同顺序给出代表记录、处理状态、评分决策和 Zotero 结果，`source_errors` 保留各来源的错误。代表记录成功后才一并提交确认属于同组的原始身份。已完成的候选仍出现在每次报告中，`already_complete` 表示该工作流已处理，既往评分可从原运行报告查看。

Markdown 简报末尾的“处理状态”逐条说明每篇代表记录发生了什么。Zotero 流程还会注明 PDF 情况：`来源未提供 PDF` 表示候选本身没有 PDF 地址，`PDF 按配置跳过` 表示来源有 PDF 但 `pdf_mode = "skip"`。来源失败、摘要不可用、评分失败和未评分同样在这份简报中标出。

每个工作流的 SQLite 完成记录位于 `data/state/`。作用域包括离线或在线、在线来源配置、请求的评分配置与输出端，以及 Zotero 的 loopback 地址、本地服务实例 ID、库、收藏夹和 PDF 处理。Zotero 的预览和执行都会读取库的收藏夹端点以验证实例。只有报告生成成功并完成必要步骤的记录才提交状态。模型评分缓存位于 `data/score-cache/`，以论文证据和评分配置为键，保存成功结果，并允许预览读取。来源身份相同的新版本通常仍匹配既有完成记录。

如果 Zotero 写入后进程退出，或报告、状态保存失败，已执行的 Zotero 写入可能早于完成记录。下一次执行 `--apply` 时，Zotero 同步会查找已有论文和子项，再继续缺失步骤。遇到歧义标题会保留人工审核候选。已有带雷达标记的笔记会保留。PDF 链接模式只创建 URL 附件，存储模式会下载并注册 PDF，下载或上传失败可重试。跨文件和 Zotero 写入没有单一事务，报告中可能留下部分成功的历史记录。

## 数据源选择

| 源 | 覆盖 | 无需密钥 | 备注 |
| --- | --- | --- | --- |
| arXiv | 预印本，以 eess.AS / cs.SD 等分类检索 | 是 | 高频访问可能返回 403，需等待解封 |
| OpenAlex | 跨学科，含期刊与预印本 | 是（匿名有额度） | 摘要是倒排索引，需重建 |
| Crossref | 期刊与会议论文，元数据权威 | 是（可填 `mailto` 进礼貌池） | 部分记录缺摘要 |
| DOAJ | 开放获取期刊全文 | 是 | 摘要完整，适合跨学科补充 |

arXiv、OpenAlex、Crossref、DOAJ 可同时启用，结果会按 DOI 与 arXiv ID 跨源去重。某个源失败时其余照常运行，简报末尾列出失败来源。

DOAJ 示例：

```toml
[sources.doaj]
enabled = true
query = "speech enhancement deep learning"
max_results = 50
page_size = 50
from_date = 2022-01-01
```

注意 DOAJ 只提供年份，日期过滤按年比较。

## 网络与代理

arXiv、OpenAlex、Crossref 通过 Python 标准库发起请求，会遵循 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY` 环境变量（含小写形式）。没有配置时直连。**Zotero 本地 API 始终绕过代理**，因为它只应访问本机 `127.0.0.1`。

如果代理端口变了而环境变量没更新，抓取会失败，报错会明确指出当前配置的代理地址：

```
arxiv: 连接被拒绝，代理 http://127.0.0.1:7897 可能未运行或端口已变更。
请确认代理端口，或临时清除 HTTP_PROXY/HTTPS_PROXY 环境变量后重试。
```

处理方式二选一：

```powershell
# 临时改为实际在监听的端口（仅当前终端）
$env:HTTPS_PROXY = "http://127.0.0.1:7900"
$env:HTTP_PROXY  = "http://127.0.0.1:7900"

# 或临时直连
Remove-Item Env:HTTPS_PROXY, Env:HTTP_PROXY, Env:ALL_PROXY
```

```sh
export HTTPS_PROXY=http://127.0.0.1:7900
export HTTP_PROXY=http://127.0.0.1:7900
```

报错信息只显示代理的协议、主机和端口，**不会输出用户名或密码**。代理地址格式无法解析时显示为「已配置，格式无法解析」，不会回显原值。

确认代理端口是否可用：`Test-NetConnection 127.0.0.1 -Port 7900`（PowerShell）或 `curl -x http://127.0.0.1:7900 https://api.crossref.org/works?rows=1`。

### 自动检查：`radar doctor`

```sh
radar doctor
radar [--config TOML] zotero-auth [--timeout 120]
```

一次性检查代理端口、各数据源连通性、Zotero 本地 API 和模型服务。只发少量只读请求，**不写 Zotero、不提交状态、不写评分缓存**。

```
[OK  ] 代理 HTTPS_PROXY：127.0.0.1:7897 可连接
[WARN] 代理 ALL_PROXY：127.0.0.1:7898 拒绝连接
       → ALL_PROXY 指向的端口没有在监听；确认代理软件端口，或清除该环境变量改为直连。
[OK  ] 数据源 arXiv：HTTP 200
[OK  ] Zotero 本地 API：Zotero 10.0.8，实例 ID 可用
[OK  ] 模型服务：HTTP 200

必需项全部通过，另有 1 项可选项警告，不影响运行。
```

判定规则：

- **FAIL**：`HTTP_PROXY`/`HTTPS_PROXY` 指向的端口不通、数据源不可达、Zotero 连不上、缺少模型密钥。任一项失败时退出码为 1。
- **WARN**：`ALL_PROXY` 失败。它只是回退选项，许多代理软件会把它指向未使用的 SOCKS 端口，因此不影响运行。
- Zotero 探测始终绕过代理；换用坏代理时它仍应显示 OK，否则说明绕代理的逻辑坏了。
- arXiv 返回 Atom XML 而非 JSON，检查按 XML 判定。

## Python 接口与验证

- `paper_radar.config.load_config(path=None)` 加载配置和各模块适配器配置。环境密钥在主动调用阶段解析。
- `paper_radar.pipeline.run_pipeline(config, *, offline=None, score=False, notes=False, zotero=False, apply=False, reconsider=False, affiliations=False)` 执行一次工作流并返回报告路径、候选数、错误和待处理数。
- `paper_radar.pipeline.workflow_state(config, *, offline, score, zotero_server_id="", notes=False, affiliations=False)` 返回相同工作流配置对应的 `SeenState`。
- `paper_radar.zotero_auth.authorize(config, *, timeout=120)` 触发 Zotero 官方授权对话框；`save_credential` / `load_credential` 管理私有本地凭据。
- `paper_radar.pipeline.discover(config, offline=None)` 返回原始候选和按来源归类的错误。
- `paper_radar.sinks.json_out.write_json(papers, data_dir)` 写出兼容的 `fetch` 产物。 `write_reports(payload, data_dir, *, markdown=None)` 写出唯一运行快照并更新最新入口。可使用 `paper_radar.sinks.markdown_out.render_brief(papers, results)` 从内存数据离线重现候选简报。

Windows 本地发布验收中，Python 3.11 和 3.14 的整套 pytest 测试各通过 294 项，Ruff 与 `git diff --check` 通过，`uv build` 构建的 wheel 及 sdist 均在仓库外干净环境安装并处理两篇离线样例。除回环地址模拟测试外，已用真实 ECNU 服务完成评分与 Markdown 笔记，并用 Zotero 10.0.10 验证持久授权、写入、幂等重跑和 PDF 存储转换。完整证据与剩余发布项见[发布验收](release-validation-2026-12-15.md)。
