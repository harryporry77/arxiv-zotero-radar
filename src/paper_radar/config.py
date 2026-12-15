"""Load the public TOML defaults and optional private overrides."""

from __future__ import annotations

import math
import re
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, get_type_hints
from urllib.parse import urlsplit

from .notes import NotesConfig
from .scoring import ScoringConfig
from .sinks.zotero import ZoteroConfig

if TYPE_CHECKING:
    from .fetch.crossref import CrossrefConfig
    from .fetch.doaj import DoajConfig
    from .fetch.openalex import OpenAlexConfig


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
    base_url: str = "https://chat.ecnu.edu.cn/open/api/v1"


@dataclass(slots=True)
class ProjectConfig:
    data_dir: str = "data"
    # Keep the most recent N run snapshots. Each run writes a JSON/Markdown
    # pair, so without a cap the directory grows without bound. 0 disables it.
    keep_reports: int = 200


@dataclass(slots=True)
class AffiliationConfig:
    enabled: bool = False
    timeout: float = 60.0
    max_pdf_bytes: int = 25 * 1024 * 1024
    first_page_only: bool = True

    def __post_init__(self):
        if not 0 < self.timeout <= 180 or not math.isfinite(self.timeout):
            raise ValueError("affiliations.timeout 必须在 (0, 180] 之间")
        if type(self.max_pdf_bytes) is not int or not 0 < self.max_pdf_bytes <= 100 * 1024 * 1024:
            raise ValueError("affiliations.max_pdf_bytes 必须在 1 字节到 100 MiB 之间")
        if type(self.first_page_only) is not bool:
            raise ValueError("affiliations.first_page_only 必须是布尔值")


@dataclass(slots=True)
class Config:
    project: ProjectConfig = field(default_factory=ProjectConfig)
    arxiv: ArxivConfig = field(default_factory=ArxivConfig)
    search: SearchConfig = field(default_factory=SearchConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    root: Path = field(default_factory=Path.cwd)
    openalex: OpenAlexConfig | None = None
    crossref: CrossrefConfig | None = None
    doaj: DoajConfig | None = None
    openalex_key_env: str = "OPENALEX_API_KEY"
    scoring: ScoringConfig = field(default_factory=ScoringConfig)
    notes: NotesConfig = field(default_factory=NotesConfig)
    affiliations: AffiliationConfig = field(default_factory=AffiliationConfig)
    zotero: ZoteroConfig = field(default_factory=ZoteroConfig)
    # Opt-in: when true, a summary of the local library is sent with each
    # scoring request. Off by default because it leaves the machine.
    use_library_context: bool = False

    def resolve_data_dir(self) -> Path:
        return self.root / self.project.data_dir


def _section(raw: dict, *keys: str) -> dict:
    node = raw
    for key in keys:
        node = node.get(key, {})
        if not isinstance(node, dict):
            raise ValueError(f"{'.'.join(keys)} 必须是 TOML 表")
    return dict(node)


def _value(value, annotation, label):
    if annotation == date | None:
        if isinstance(value, str):
            try:
                value = date.fromisoformat(value)
            except ValueError:
                raise ValueError(f"{label} 需要 YYYY-MM-DD 日期") from None
        valid = type(value) is date
    elif annotation == list[str]:
        valid = isinstance(value, list) and all(isinstance(item, str) for item in value)
    elif annotation == float | None:
        valid = value is None or (type(value) in (float, int) and math.isfinite(value))
    elif annotation is float:
        valid = type(value) in (float, int) and math.isfinite(value)
    elif annotation in (bool, int, str):
        valid = type(value) is annotation
    else:
        valid = isinstance(value, str)  # ZoteroConfig validates the allowed PDF modes.
    if not valid:
        raise ValueError(f"{label} 的类型无效")
    return value


def _options(cls, options, label, *, exclude=()):
    return {
        key: _value(options[key], annotation, f"{label}.{key}")
        for key, annotation in get_type_hints(cls).items()
        if key in options and key not in exclude
    }


def _env_name(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ValueError(f"{label} 需要环境变量名")
    return value


def _source(cls, raw, name, page_limit):
    label = f"sources.{name}"
    values = _section(raw, "sources", name)
    enabled = _value(values.get("enabled", False), bool, f"{label}.enabled")
    source = cls(**_options(cls, values, label, exclude=("api_key",)))
    if source.max_results < 1 or not 1 <= source.page_size <= page_limit:
        raise ValueError(f"{label} 的 max_results 或 page_size 超出范围")
    if source.timeout <= 0 or not 0 <= source.retries <= 5:
        raise ValueError(f"{label} 的 timeout 或 retries 超出范围")
    if source.from_date and source.to_date and source.from_date > source.to_date:
        raise ValueError(f"{label}.from_date 必须小于或等于 to_date")
    return source if enabled else None


def load_config(path: Path | str | None = None) -> Config:
    """Load config.local.toml over config.toml, or read a single explicit file."""
    # The fetch package imports arxiv, which uses Config and SearchConfig.
    from .fetch.crossref import CrossrefConfig
    from .fetch.doaj import DoajConfig
    from .fetch.openalex import OpenAlexConfig

    root = Path.cwd()
    if path is not None:
        explicit = Path(path)
        root, files = explicit.parent, [explicit]
    else:
        files = [
            file for name in ("config.toml", "config.local.toml") if (file := root / name).exists()
        ]

    raw: dict = {}
    for file in files:
        with file.open("rb") as handle:
            _deep_update(raw, tomllib.load(handle))

    project = ProjectConfig(**_options(ProjectConfig, _section(raw, "project"), "project"))
    arxiv = ArxivConfig(**_options(ArxivConfig, _section(raw, "sources", "arxiv"), "sources.arxiv"))
    search = SearchConfig(**_options(SearchConfig, _section(raw, "search"), "search"))
    llm = LLMConfig(**_options(LLMConfig, _section(raw, "llm"), "llm"))
    _env_name(llm.api_key_env, "llm.api_key_env")
    arxiv_url = urlsplit(arxiv.base_url)
    if (
        arxiv_url.scheme not in {"http", "https"}
        or not arxiv_url.hostname
        or arxiv_url.username is not None
        or arxiv_url.query
        or arxiv_url.fragment
    ):
        raise ValueError("sources.arxiv.base_url 需要 HTTP(S) URL")
    if arxiv.max_results < 1 or arxiv.min_interval_sec < 0:
        raise ValueError("sources.arxiv 的 max_results 或 min_interval_sec 超出范围")
    if not 0 <= search.lookback_days <= 36500 or (arxiv.enabled and not search.categories):
        raise ValueError("检查 search.categories 和 search.lookback_days")
    if not project.data_dir.strip() or not llm.model.strip():
        raise ValueError("project.data_dir 和 llm.model 不能为空")
    if not 0 <= project.keep_reports <= 100000:
        raise ValueError("project.keep_reports 必须在 0 到 100000 之间")

    scoring = ScoringConfig(
        model=llm.model,
        endpoint=llm.base_url or ScoringConfig().endpoint,
        **_options(
            ScoringConfig,
            _section(raw, "scoring"),
            "scoring",
            exclude=("api_key", "model", "endpoint"),
        ),
    )
    notes = NotesConfig(**_options(NotesConfig, _section(raw, "notes"), "notes"))
    affiliations = AffiliationConfig(
        **_options(AffiliationConfig, _section(raw, "affiliations"), "affiliations"),
    )
    zotero = ZoteroConfig(
        **_options(ZoteroConfig, _section(raw, "zotero"), "zotero", exclude=("local_key",)),
    )
    use_library_context = _value(
        _section(raw, "scoring").get("use_library_context", False),
        bool,
        "scoring.use_library_context",
    )
    return Config(
        project=project,
        arxiv=arxiv,
        search=search,
        llm=llm,
        root=root,
        openalex=_source(OpenAlexConfig, raw, "openalex", 100),
        crossref=_source(CrossrefConfig, raw, "crossref", 1000),
        doaj=_source(DoajConfig, raw, "doaj", 100),
        openalex_key_env=_env_name(
            _section(raw, "sources", "openalex").get("api_key_env", "OPENALEX_API_KEY"),
            "sources.openalex.api_key_env",
        ),
        scoring=scoring,
        notes=notes,
        affiliations=affiliations,
        zotero=zotero,
        use_library_context=use_library_context,
    )


def _deep_update(base: dict, patch: dict) -> None:
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_update(base[key], value)
        else:
            base[key] = value
