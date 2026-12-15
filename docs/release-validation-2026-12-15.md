# 发布验收记录：2026-12-15

本记录对应 `0.2.0a1` 工作树，包含 Zotero 桌面授权与 AI Markdown 笔记功能。所有模型评分、笔记和 Zotero 写入均使用独立临时输出目录；Zotero 写入使用专用测试收藏夹，验证后已删除收藏夹并将测试条目移入回收站。原有 129 个顶层条目未被修改。

## 自动化与发行包

| 检查 | 结果 |
| --- | --- |
| Windows Python 3.14 完整测试 | 294 passed |
| Windows Python 3.11 隔离环境完整测试 | 294 passed |
| Ruff | 通过 |
| `git diff --check` | 通过 |
| wheel 与 sdist 构建 | 成功 |
| 仓库外 wheel 安装及离线入口 | 2 篇样例处理成功 |
| 仓库外 sdist 安装及离线入口 | 2 篇样例处理成功 |

最终功能提交 `ea41b1f` 的托管 CI 已通过：GitHub Actions 在 ubuntu-latest 与 windows-latest 上分别运行 Python 3.11、3.14，四个 job 全部通过测试、Ruff、构建及 wheel/sdist 安装冒烟（[运行记录](https://github.com/harryporry77/arxiv-zotero-radar/actions/runs/49495144618)）。首轮 Linux 失败来自测试未进入模拟的 Windows ACL 分支，修复后复验通过。

## 真实服务与全链路

- `radar doctor`：代理、arXiv、Zotero 10.0.10 与 ECNU 模型服务全部通过。
- arXiv、OpenAlex、Crossref：小批真实抓取成功。
- DOAJ：一次返回 HTTP 502，其他来源继续完成；该网络限制未修复或隐瞒。
- OpenAlex 近两个半月“speech enhancement audio language model”查询：12 篇候选。
- 真实 ECNU 评分：11 篇成功；1 篇没有摘要，按设计保持待评分。
- 真实 AI Markdown 笔记：11 篇成功；1 篇因摘要缺失跳过。
- 真实调用暴露模型可能把笔记字段的字符串/列表类型写反；已增加规范化处理与回归测试。
- 评分缓存 11 份、笔记缓存 11 份；中断后续跑复用缓存。

## Zotero 集成

在专用收藏夹 `paper-radar-release-validation-20261215` 中验证：

1. 官方桌面授权对话框申请并取得持久授权。
2. Textraction（6.80 分）创建父条目、标签与 PDF 链接附件。
3. 强制 `--reconsider` 重跑仍只有 1 个父条目和 1 个附件，无重复写入。
4. `pdf_mode = "store"` 将原链接附件就地转换为已存储 PDF，附件数仍为 1。
5. 清理后专用收藏夹已删除，测试条目位于回收站。

## 尚未完成

- 50–100 篇人工标注的推荐质量评估。
- 3–5 名外部研究者试用，至少包含一名非音频方向用户。
- 更广泛的 Zotero 版本与操作系统组合验证。
- 发布标签与 GitHub Release。
