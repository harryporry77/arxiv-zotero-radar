"""Read-only environment checks for the network, Zotero, and model endpoint.

Every probe is a single attempt with a short timeout. Nothing here writes to
Zotero, the state database, or the score cache; the point is diagnosis.
"""
from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from .config import Config

_PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy",
               "ALL_PROXY", "all_proxy")
_UA = "arxiv-zotero-radar/0.1"
_PROBE_TIMEOUT = 12.0


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    ok: bool
    detail: str
    hint: str = ""
    # Optional checks report a problem without failing the whole run.
    optional: bool = False


@dataclass(slots=True)
class Report:
    checks: list[Check] = field(default_factory=list)

    def add(self, check: Check) -> None:
        self.checks.append(check)

    @property
    def ok(self) -> bool:
        return all(check.ok or check.optional for check in self.checks)

    def failed(self) -> list[Check]:
        return [check for check in self.checks if not check.ok and not check.optional]

    def warnings(self) -> list[Check]:
        return [check for check in self.checks if not check.ok and check.optional]


def _parse_proxy(value: str) -> tuple[str, int] | None:
    """Return (host, port) for a proxy URL, or None if it cannot be parsed.

    A proxy value must look like host:port (optionally with a scheme). Bare
    text such as "not a url" is rejected rather than guessed at.
    """
    text = value if "://" in value else f"http://{value}"
    try:
        parts = urllib.parse.urlsplit(text)
        port = parts.port
    except ValueError:
        return None
    if not parts.hostname or port is None:
        return None
    if any(char in parts.hostname for char in " /"):
        return None
    return parts.hostname, port


_PORT_TIMEOUT = 2.0


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=_PORT_TIMEOUT):
            return True
    except OSError:
        return False


def check_proxy() -> list[Check]:
    """Report which proxy variables are set and whether their ports answer.

    HTTP(S)_PROXY are the ones urllib uses for these sources, so a dead port
    there is a hard failure. ALL_PROXY is only a fallback, so report it as a
    warning: many proxy clients leave it pointing at an unused SOCKS port.
    """
    checks = []
    for name in _PROXY_VARS:
        value = os.environ.get(name, "").strip()
        if not value:
            continue
        optional = name.lower() == "all_proxy"
        parsed = _parse_proxy(value)
        if parsed is None:
            checks.append(Check(
                f"代理 {name}", False, f"无法解析 {value!r}",
                "代理地址应形如 http://127.0.0.1:7897", optional=optional,
            ))
            continue
        host, port = parsed
        if _port_open(host, port):
            checks.append(Check(f"代理 {name}", True, f"{host}:{port} 可连接",
                                optional=optional))
        else:
            checks.append(Check(
                f"代理 {name}", False, f"{host}:{port} 拒绝连接",
                f"{name} 指向的端口没有在监听；确认代理软件端口，"
                f"或清除该环境变量改为直连。", optional=optional,
            ))
    return checks


def _probe(url: str, *, expect: str = "json") -> tuple[bool, str]:
    """Fetch a small response and check it looks like what we expect.

    `expect` is "json" or "xml"; arXiv returns Atom XML, not JSON.
    """
    request = urllib.request.Request(url, headers={"User-Agent": _UA})
    try:
        with urllib.request.urlopen(request, timeout=_PROBE_TIMEOUT) as response:
            payload = response.read(4096)
            status = response.status
    except urllib.error.HTTPError as exc:
        exc.close()
        return False, f"HTTP {exc.code}"
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, ConnectionRefusedError) or getattr(reason, "winerror", None) == 10061:
            return False, "连接被拒绝"
        return False, f"无法连接（{type(reason).__name__}）"
    except (OSError, TimeoutError):
        return False, "超时或连接中断"

    head = payload.lstrip()[:200]
    if expect == "xml":
        if b"<feed" in head or b"<?xml" in head:
            return True, f"HTTP {status}"
        return False, f"HTTP {status} 但响应不是 Atom XML"
    try:
        json.loads(payload)
    except (ValueError, RecursionError):
        return False, f"HTTP {status} 但响应不是 JSON"
    return True, f"HTTP {status}"


def check_sources(config: Config) -> list[Check]:
    """Probe each enabled remote source with a one-item request."""
    targets = []
    if config.arxiv.enabled:
        targets.append(("arXiv", "https://export.arxiv.org/api/query"
                        "?search_query=cat:eess.AS&max_results=1", "xml"))
    if config.openalex is not None:
        targets.append(("OpenAlex", "https://api.openalex.org/works?per-page=1", "json"))
    if config.crossref is not None:
        targets.append(("Crossref", "https://api.crossref.org/works?rows=1", "json"))
    if config.doaj is not None:
        targets.append(("DOAJ", "https://doaj.org/api/search/articles/speech?pageSize=1",
                        "json"))
    checks = []
    for name, url, expect in targets:
        ok, detail = _probe(url, expect=expect)
        hint = "" if ok else "检查代理与网络；也可用 --offline 读取本地 XML"
        checks.append(Check(f"数据源 {name}", ok, detail, hint))
    return checks


def check_zotero(config: Config) -> Check:
    """Read-only check of the local Zotero API. Never writes."""
    base = config.zotero.base_url.rstrip("/")
    url = f"{base}/api/{config.zotero.library}/collections?limit=1"
    request = urllib.request.Request(url, headers={"Zotero-API-Version": "3"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=_PROBE_TIMEOUT) as response:
            version = response.headers.get("X-Zotero-Version", "?")
            server_id = response.headers.get("Zotero-Server-ID", "")
            json.load(response)
        note = f"Zotero {version}"
        if server_id:
            note += "，实例 ID 可用"
        return Check("Zotero 本地 API", True, note)
    except urllib.error.HTTPError as exc:
        exc.close()
        return Check("Zotero 本地 API", False, f"HTTP {exc.code}",
                     "确认 Zotero 桌面端已启动，且已开启本地 API")
    except (urllib.error.URLError, OSError, TimeoutError, ValueError):
        return Check("Zotero 本地 API", False, "无法连接",
                     "确认 Zotero 桌面端正在运行")


def check_model(config: Config) -> Check:
    """Check credentials are present and the endpoint answers. Makes no scoring call."""
    key_name = config.llm.api_key_env
    key = os.environ.get(key_name, "").strip()
    endpoint = config.scoring.endpoint.rstrip("/")
    if not key:
        return Check("模型服务", False, f"未设置 {key_name}",
                     f"设置 {key_name} 后才能评分；不评分可省略 --score")
    request = urllib.request.Request(
        f"{endpoint}/models",
        headers={"User-Agent": _UA, "Authorization": f"Bearer {key}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=_PROBE_TIMEOUT) as response:
            json.load(response)
            status = response.status
        return Check("模型服务", True, f"HTTP {status}")
    except urllib.error.HTTPError as exc:
        exc.close()
        # A 404 here means the endpoint answers but has no /models route; that is
        # still evidence the service is reachable.
        if exc.code in (404, 405):
            return Check("模型服务", True, f"端点可达（HTTP {exc.code}）")
        if exc.code in (401, 403):
            return Check("模型服务", False, f"HTTP {exc.code}，密钥可能无效",
                         f"检查 {key_name} 是否正确")
        return Check("模型服务", False, f"HTTP {exc.code}")
    except (urllib.error.URLError, OSError, TimeoutError, ValueError):
        return Check("模型服务", False, "无法连接", "检查端点和网络")


def run_checks(config: Config) -> Report:
    """Run every probe. Independent checks run concurrently."""
    report = Report()
    for check in check_proxy():
        report.add(check)

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {
            "sources": pool.submit(check_sources, config),
            "zotero": pool.submit(check_zotero, config),
            "model": pool.submit(check_model, config),
        }
        for check in futures["sources"].result():
            report.add(check)
        report.add(futures["zotero"].result())
        report.add(futures["model"].result())
    return report


def render(report: Report) -> str:
    lines = []
    for check in report.checks:
        if check.ok:
            mark = "OK  "
        elif check.optional:
            mark = "WARN"
        else:
            mark = "FAIL"
        lines.append(f"[{mark}] {check.name}：{check.detail}")
        if check.hint and not check.ok:
            lines.append(f"       → {check.hint}")
    failed, warnings = report.failed(), report.warnings()
    lines.append("")
    if failed:
        lines.append(f"{len(failed)} 项未通过。按上面的提示处理后重试。")
    elif warnings:
        lines.append(f"必需项全部通过，另有 {len(warnings)} 项可选项警告，不影响运行。")
    else:
        lines.append("全部检查通过。")
    return "\n".join(lines)
