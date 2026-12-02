"""The doctor command must diagnose without touching state or the library."""
from __future__ import annotations

import socket

import pytest

from paper_radar import doctor
from paper_radar.config import Config

PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy",
              "ALL_PROXY", "all_proxy")


@pytest.fixture(autouse=True)
def fast_port_timeout(monkeypatch):
    monkeypatch.setattr(doctor, "_PORT_TIMEOUT", 0.05)


@pytest.fixture
def clean_env(monkeypatch):
    for name in PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("ECNU_API_KEY", raising=False)
    return monkeypatch


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_parse_proxy_handles_common_forms():
    assert doctor._parse_proxy("http://127.0.0.1:7897") == ("127.0.0.1", 7897)
    assert doctor._parse_proxy("127.0.0.1:7897") == ("127.0.0.1", 7897)
    assert doctor._parse_proxy("socks5h://127.0.0.1:7898") == ("127.0.0.1", 7898)
    assert doctor._parse_proxy("not a url") is None
    assert doctor._parse_proxy("http://") is None


def test_dead_https_proxy_is_a_hard_failure(clean_env):
    clean_env.setenv("HTTPS_PROXY", f"http://127.0.0.1:{_free_port()}")
    checks = doctor.check_proxy()
    https = [c for c in checks if c.name == "代理 HTTPS_PROXY"]
    assert https and not https[0].ok and not https[0].optional


def test_dead_all_proxy_is_only_a_warning(clean_env):
    clean_env.setenv("ALL_PROXY", f"socks5h://127.0.0.1:{_free_port()}")
    checks = doctor.check_proxy()
    allp = [c for c in checks if c.name == "代理 ALL_PROXY"]
    assert allp and not allp[0].ok and allp[0].optional


def test_live_proxy_passes(clean_env):
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        clean_env.setenv("HTTPS_PROXY", f"http://127.0.0.1:{port}")
        checks = doctor.check_proxy()
    assert all(c.ok for c in checks if c.name == "代理 HTTPS_PROXY")


def test_proxy_credentials_are_not_reported(clean_env):
    clean_env.setenv("HTTPS_PROXY", f"http://user:{{PASSWORD_a1b2c3d4}}@127.0.0.1:{_free_port()}")
    text = doctor.render(doctor.Report(doctor.check_proxy()))
    assert "secretpass" not in text
    assert "user:" not in text


def test_report_ok_ignores_optional_failures():
    from paper_radar.doctor import Check, Report

    report = Report([Check("a", True, "fine"),
                     Check("b", False, "dead", optional=True)])
    assert report.ok
    assert report.failed() == []
    assert len(report.warnings()) == 1


def test_report_fails_on_required_failure():
    from paper_radar.doctor import Check, Report

    report = Report([Check("a", False, "dead")])
    assert not report.ok
    assert len(report.failed()) == 1


def test_zotero_probe_skips_the_proxy(clean_env, monkeypatch):
    """Zotero must not be reached through the configured proxy."""
    seen = {}

    class Recording(doctor.urllib.request.ProxyHandler):
        def __init__(self, proxies):
            seen["proxies"] = proxies
            super().__init__(proxies)

    monkeypatch.setattr(doctor.urllib.request, "ProxyHandler", Recording)
    clean_env.setenv("HTTPS_PROXY", "http://127.0.0.1:7897")
    config = Config()
    doctor.check_zotero(config)
    assert seen.get("proxies") == {}


def test_arxiv_probe_expects_xml(clean_env, monkeypatch):
    """arXiv returns Atom XML; a JSON-only check would wrongly fail."""
    class Response:
        status = 200
        def read(self, _n=-1):
            return b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"/>'
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False

    monkeypatch.setattr(doctor.urllib.request, "urlopen", lambda *a, **k: Response())
    ok, detail = doctor._probe("https://example.invalid", expect="xml")
    assert ok and "200" in detail


def test_json_probe_rejects_html(clean_env, monkeypatch):
    class Response:
        status = 200
        def read(self, _n=-1):
            return b"<html>blocked by proxy</html>"
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False

    monkeypatch.setattr(doctor.urllib.request, "urlopen", lambda *a, **k: Response())
    ok, detail = doctor._probe("https://example.invalid", expect="json")
    assert not ok and "不是 JSON" in detail


def test_missing_model_key_is_reported(clean_env):
    config = Config()
    check = doctor.check_model(config)
    assert not check.ok
    assert config.llm.api_key_env in check.detail
