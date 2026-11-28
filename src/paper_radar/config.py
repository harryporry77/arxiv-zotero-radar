"""读 config.toml。

设计取舍：
- Python 3.11+ 的标准库自带 tomllib，所以不需要 tomli/python-dotenv 这类依赖。
- 这一周不引入 pydantic。原因：配置项少、形状稳定，多一个依赖就多一个
  让别人 `pip install` 时翻车的理由。等配置真的变复杂了再换。
- 数据结构用 dataclass。好处是 IDE 有补全、拼错字段能早发现，
  比传 dict 到处 `cfg["sources"]["arxiv"]["max_results"]` 强得多。
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


# ---------------------------------------------------------------- 各段配置
@dataclass(slots=True)
class ArxivConfig:
    enabled: bool = True
    user_agent: str = "arxiv-zotero-radar/0.1"
    base_url: str = "https://export.arxiv.org/api/query"
    max_results: int = 200
    min_interval_sec: float = 3.0


@dataclass(slots=True)
class SearchConfig:
    categories: list[str] = field(default_factory=lambda: ["eess.AS", "cs.SD"])
    lookback_days: int = 3


@dataclass(slots=True)
class LLMConfig:
    provider: str = "ecnu"
    model: str = "ecnu-max"
    api_key_env: str = "ECNU_API_KEY"
    base_url: str = ""


@dataclass(slots=True)
class ProjectConfig:
    data_dir: str = "data"


@dataclass(slots=True)
class Config:
    project: ProjectConfig = field(default_factory=ProjectConfig)
    arxiv: ArxivConfig = field(default_factory=ArxivConfig)
    search: SearchConfig = field(default_factory=SearchConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    # 项目根目录，用来把 data_dir 这类相对路径解释成绝对路径
    root: Path = field(default_factory=Path.cwd)

    def resolve_data_dir(self) -> Path:
        p = Path(self.project.data_dir)
        return p if p.is_absolute() else self.root / p


# ---------------------------------------------------------------- 读取
def _section(raw: dict, *keys: str) -> dict:
    """安全地取嵌套 dict，缺了就返回空 dict，由 dataclass 兜默认值。"""
    node = raw
    for k in keys:
        node = node.get(k, {})
        if not isinstance(node, dict):
            return {}
    return node


def load_config(path: Path | str | None = None) -> Config:
    """加载配置。

    优先级：config.local.toml > config.toml > 代码里的默认值。
    找不到文件不报错，全部走默认值 —— 这样别人 clone 下来直接就能跑。
    """
    root = Path.cwd()
    if path is not None:
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"配置文件不存在: {p}")
        root = p.parent
        files = [p]
    else:
        files = [f for f in (root / "config.toml", root / "config.local.toml") if f.exists()]

    raw: dict = {}
    for f in files:  # 后读的覆盖先读的
        with f.open("rb") as fh:
            _deep_update(raw, tomllib.load(fh))

    proj = _section(raw, "project")
    arx = _section(raw, "sources", "arxiv")
    sear = _section(raw, "search")
    llm = _section(raw, "llm")

    return Config(
        project=ProjectConfig(**{k: v for k, v in proj.items() if k in ProjectConfig.__slots__}),
        arxiv=ArxivConfig(**{k: v for k, v in arx.items() if k in ArxivConfig.__slots__}),
        search=SearchConfig(**{k: v for k, v in sear.items() if k in SearchConfig.__slots__}),
        llm=LLMConfig(**{k: v for k, v in llm.items() if k in LLMConfig.__slots__}),
        root=root,
    )


def _deep_update(base: dict, patch: dict) -> None:
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_update(base[k], v)
        else:
            base[k] = v
