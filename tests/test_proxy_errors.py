"""Proxy-related failure messages must be specific and must not leak credentials."""
from __future__ import annotations

import errno
from urllib.error import URLError

import pytest

from paper_radar.fetch.http import SourceError
from paper_radar.pipeline import _configured_proxy, source_error

PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy",
              "ALL_PROXY", "all_proxy")


def _refused():
    return URLError(ConnectionRefusedError(errno.ECONNREFUSED, "refused"))


@pytest.fixture
def clean_proxy_env(monkeypatch):
    for name in PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_refused_connection_names_the_proxy(clean_proxy_env):
    clean_proxy_env.setenv("HTTPS_PROXY", "http://127.0.0.1:7897")
    message = source_error("arxiv", _refused())
    assert "127.0.0.1:7897" in message
    assert "代理" in message
    assert "HTTP_PROXY" in message


def test_refused_without_proxy_gives_network_advice(clean_proxy_env):
    message = source_error("arxiv", _refused())
    assert "代理" not in message
    assert "连接被拒绝" in message


def test_proxy_credentials_never_appear(clean_proxy_env):
    clean_proxy_env.setenv("HTTPS_PROXY", "http://alice:s3cr3t@127.0.0.1:7897")
    assert _configured_proxy() == "http://127.0.0.1:7897"
    message = source_error("arxiv", _refused())
    assert "s3cr3t" not in message
    assert "alice" not in message
    assert "127.0.0.1:7897" in message


@pytest.mark.parametrize("value", ["not a url", "http://", "://bad", "127.0.0.1:7897", ""])
def test_unparseable_proxy_is_reported_safely(clean_proxy_env, value):
    clean_proxy_env.setenv("HTTPS_PROXY", value)
    proxy = _configured_proxy()
    if value:
        assert proxy == "(已配置，格式无法解析)"
    else:
        assert proxy == ""


def test_non_numeric_port_is_treated_as_unparseable(clean_proxy_env):
    clean_proxy_env.setenv("HTTPS_PROXY", "http://127.0.0.1:notaport")
    assert _configured_proxy() == "(已配置，格式无法解析)"


def test_windows_winerror_10061_is_detected(clean_proxy_env):
    clean_proxy_env.setenv("HTTPS_PROXY", "http://127.0.0.1:7900")

    class FakeReason(OSError):
        winerror = 10061

    message = source_error("arxiv", URLError(FakeReason("refused")))
    assert "127.0.0.1:7900" in message


def test_http_status_error_unchanged(clean_proxy_env):
    clean_proxy_env.setenv("HTTPS_PROXY", "http://127.0.0.1:7897")
    assert source_error("arxiv", SourceError("x", status=503)).startswith("HTTP 503")


def test_generic_network_error_keeps_old_wording(clean_proxy_env):
    message = source_error("arxiv", URLError("timed out"))
    assert message == "连接或读取失败。请检查文件、网络及服务状态后重试。"
