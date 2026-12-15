"""Authorize this application through Zotero's official desktop dialog.

The returned bearer key is a credential. It is stored outside reports and state,
with owner-only permissions, and is never printed by the CLI.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .sinks.zotero import ZoteroConfig, ZoteroError

_KEY = re.compile(r"[a-zA-Z0-9]{32}")
_SERVER_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def credential_path(config: ZoteroConfig, data_dir: Path) -> Path:
    return data_dir / "credentials" / "zotero.json"


def _request(config: ZoteroConfig, path: str, *, body: bytes | None = None,
             server_id: str = "", timeout: float = 15):
    headers = {"Zotero-API-Version": "3", "User-Agent": "arxiv-zotero-radar/0.2"}
    if server_id:
        headers["Zotero-Server-ID"] = server_id
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(config.base_url + path, data=body, headers=headers)
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.read(), response.headers
    except HTTPError as exc:
        status = exc.code
        try:
            response_body = exc.read()
        except (OSError, HTTPException):
            response_body = b""
        finally:
            exc.close()
        if status == 403 and path == "/api/local/authorize":
            try:
                denied = json.loads(response_body)
            except (ValueError, RecursionError):
                denied = None
            if isinstance(denied, dict) and denied.get("denied") is True:
                raise ZoteroError("你拒绝了 Zotero 授权，未进行任何写入", 403) from None
        raise ZoteroError(f"Zotero HTTP {status}", status) from None
    except (OSError, URLError, HTTPException, ValueError):
        raise ZoteroError("无法连接 Zotero 本地 API，请确认桌面端已启动并允许本地 API") from None


def authorize(config: ZoteroConfig, *, timeout: float = 120) -> tuple[str, str, bool]:
    """Ask Zotero to show its official Allow/Always Allow/Deny dialog."""
    if not 1 <= timeout <= 600 or not math.isfinite(timeout):
        raise ZoteroError("授权等待时间必须在 1–600 秒之间")
    payload, headers = _request(config, "/api/")
    # Zotero 10 returns a plain-text status page; some versions return JSON.
    # The instance header, not this body, is the authorization precondition.
    if not payload:
        raise ZoteroError("Zotero 本地 API 返回了空响应")
    server_id = headers.get("Zotero-Server-ID", "")
    if not _SERVER_ID.fullmatch(server_id):
        raise ZoteroError("Zotero 响应缺少有效的实例 ID")
    payload, _ = _request(
        config, "/api/local/authorize",
        body=json.dumps({"appName": "arxiv-zotero-radar"}).encode("utf-8"),
        server_id=server_id, timeout=timeout,
    )
    try:
        result = json.loads(payload)
    except (ValueError, RecursionError):
        raise ZoteroError("Zotero 授权响应无效") from None
    if not isinstance(result, dict) or result.get("denied") is True:
        raise ZoteroError("你拒绝了 Zotero 授权，未进行任何写入", 403)
    key, remember = result.get("key"), result.get("remember")
    if not isinstance(key, str) or not _KEY.fullmatch(key) or type(remember) is not bool:
        raise ZoteroError("Zotero 授权响应缺少有效的密钥或权限标记")
    return key, server_id, remember


def _restrict_permissions(path: Path) -> None:
    """Restrict the credential to the current user; fail closed on Windows."""
    if os.name == "nt":
        # Windows ACL inheritance must be removed before granting this user.
        # A username is passed as data, never through a shell command line.
        domain = os.environ.get("USERDOMAIN", "")
        username = os.environ.get("USERNAME", "")
        user = f"{domain}\\{username}" if domain else username
        if not user or "\\" in username or any(char.isspace() for char in user):
            raise ZoteroError("无法确定 Windows 用户，拒绝保存 Zotero 密钥")
        commands = [
            ["icacls", str(path), "/inheritance:r"],
            ["icacls", str(path), "/grant:r", f"{user}:(F)"],
        ]
        try:
            for command in commands:
                completed = subprocess.run(
                    command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    check=False, timeout=10,
                )
                if completed.returncode != 0:
                    raise ZoteroError("无法限制 Zotero 密钥文件权限，拒绝保存")
        except (OSError, subprocess.TimeoutExpired):
            raise ZoteroError("无法限制 Zotero 密钥文件权限，拒绝保存") from None
    else:
        path.chmod(0o600)


def save_credential(path: Path, key: str, server_id: str) -> None:
    if not _KEY.fullmatch(key) or not _SERVER_ID.fullmatch(server_id):
        raise ZoteroError("拒绝保存无效的 Zotero 凭据")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        if os.name != "nt":
            flags |= os.O_NOFOLLOW
        descriptor = os.open(path, flags, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump({"server_id": server_id, "key": key}, handle)
        _restrict_permissions(path)
    except OSError:
        raise ZoteroError("无法保存 Zotero 凭据，请检查目录权限") from None
    except ZoteroError:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def load_credential(path: Path) -> tuple[str, str]:
    """Return (key, server_id), or an empty pair when no credential exists."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "", ""
    except (OSError, ValueError, RecursionError):
        raise ZoteroError("Zotero 凭据文件损坏，请删除后重新运行 radar zotero-auth") from None
    if not isinstance(raw, dict):
        raise ZoteroError("Zotero 凭据文件损坏，请删除后重新运行 radar zotero-auth")
    key, server_id = raw.get("key"), raw.get("server_id")
    if (not isinstance(key, str) or not _KEY.fullmatch(key)
            or not isinstance(server_id, str) or not _SERVER_ID.fullmatch(server_id)):
        raise ZoteroError("Zotero 凭据文件损坏，请删除后重新运行 radar zotero-auth")
    return key, server_id
