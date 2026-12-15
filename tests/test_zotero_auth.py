import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace

import pytest

from paper_radar.sinks.zotero import ZoteroConfig, ZoteroError
from paper_radar.zotero_auth import authorize, credential_path, load_credential, save_credential

TOKEN = "A" * 32
SERVER = "auth-test-instance"


class AuthServer:
    def __init__(self, result=None, status=200, pre_status=200):
        self.result = {"key": TOKEN, "remember": True} if result is None else result
        self.status = status
        self.pre_status = pre_status
        self.requests = []

    def dispatch(self, method, path, body):
        self.requests.append((method, path, dict(body)))
        if path == "/api/":
            return self.pre_status, "OK", {"Zotero-Server-ID": SERVER}
        assert path == "/api/local/authorize"
        assert body["headers"]["Zotero-Server-ID"] == SERVER
        assert json.loads(body["body"]) == {"appName": "arxiv-zotero-radar"}
        return self.status, self.result, {}


@pytest.fixture
def auth_server():
    def start(**kwargs):
        fake = AuthServer(**kwargs)

        class Handler(BaseHTTPRequestHandler):
            def handle_request(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                status, payload, headers = fake.dispatch(self.command, self.path, {
                    "headers": self.headers, "body": body,
                })
                self.send_response(status)
                content_type = "text/plain" if self.path == "/api/" else "application/json"
                self.send_header("Content-Type", content_type)
                self.send_header("Zotero-Server-ID", SERVER)
                for key, value in headers.items():
                    self.send_header(key, value)
                data = (payload.encode() if isinstance(payload, str)
                        else json.dumps(payload).encode())
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = handle_request

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield fake, ZoteroConfig(f"http://127.0.0.1:{server.server_port}")
        finally:
            server.shutdown()
            thread.join()

    return start


def with_auth_server(auth_server, **kwargs):
    context = auth_server(**kwargs)
    fake, config = next(context)
    return fake, config, context


def test_authorize_uses_desktop_dialog(auth_server):
    fake, config, context = with_auth_server(auth_server)
    try:
        assert authorize(config, timeout=2) == (TOKEN, SERVER, True)
        assert fake.requests[0][0] == "GET"
        assert fake.requests[1][0] == "POST"
    finally:
        context.close()


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"status": 403, "result": {"denied": True}}, "拒绝"),
    ({"status": 429}, "HTTP 429"),
    ({"result": {"key": "short", "remember": True}}, "密钥"),
    ({"result": {"key": TOKEN, "remember": "yes"}}, "权限"),
    ({"pre_status": 403}, "HTTP 403"),
])
def test_authorize_failures_are_sanitized(auth_server, kwargs, message):
    _, config, context = with_auth_server(auth_server, **kwargs)
    try:
        with pytest.raises(ZoteroError, match=message):
            authorize(config)
    finally:
        context.close()


def test_authorize_rejects_bad_timeout(auth_server):
    _, config, context = with_auth_server(auth_server)
    try:
        for timeout in (0, 601, float("nan")):
            with pytest.raises(ZoteroError, match="1–600"):
                authorize(config, timeout=timeout)
    finally:
        context.close()


def test_credential_round_trip_and_paths(tmp_path, monkeypatch):
    monkeypatch.setattr("paper_radar.zotero_auth._restrict_permissions", lambda path: None)
    path = credential_path(ZoteroConfig(), tmp_path / "custom")
    assert path == tmp_path / "custom" / "credentials" / "zotero.json"
    assert load_credential(path) == ("", "")
    save_credential(path, TOKEN, SERVER)
    assert load_credential(path) == (TOKEN, SERVER)
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert set(raw) == {"key", "server_id"}


@pytest.mark.parametrize("content", ["{broken", "[]", '{"key":"x","server_id":"y"}'])
def test_corrupt_credential_fails_closed(tmp_path, content):
    path = tmp_path / "zotero.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ZoteroError, match="损坏"):
        load_credential(path)


def test_credential_rejects_unsafe_key(tmp_path):
    with pytest.raises(ZoteroError, match="无效"):
        save_credential(tmp_path / "zotero.json", "key\ninjected", SERVER)


def test_windows_permission_failure_does_not_leave_readable_key(tmp_path, monkeypatch):
    import subprocess

    from paper_radar import zotero_auth

    def fail(*args, **kwargs):
        return subprocess.CompletedProcess(args, 1)

    # Exercise the Windows ACL branch even when this regression test runs on Linux.
    monkeypatch.setattr(zotero_auth, "os", SimpleNamespace(
        name="nt",
        environ={"USERDOMAIN": "TEST", "USERNAME": "radar"},
        O_WRONLY=os.O_WRONLY,
        O_CREAT=os.O_CREAT,
        O_TRUNC=os.O_TRUNC,
        O_NOFOLLOW=getattr(os, "O_NOFOLLOW", 0),
        open=os.open,
        fdopen=os.fdopen,
    ))
    monkeypatch.setattr(subprocess, "run", fail)
    path = tmp_path / "zotero.json"
    with pytest.raises(ZoteroError, match="拒绝保存"):
        save_credential(path, TOKEN, SERVER)
    # Failed permission hardening must remove the plaintext credential.
    assert not path.exists()
