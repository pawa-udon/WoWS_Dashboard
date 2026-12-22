"""APIセキュリティとデモ応答のテスト。実APIには接続しない（デモモード）。"""

import pytest
from fastapi.testclient import TestClient

import core
import security
import server

LOCAL = "http://127.0.0.1:8611"
EVIL_ORIGIN = {"Origin": "https://evil.example"}


@pytest.fixture(scope="module")
def client():
    core.save_config({
        "demo_mode": True,
        "application_id": "TEST-SECRET-ID",
        "region": "ASIA",
    })
    return TestClient(server.app, base_url=LOCAL)


@pytest.fixture(scope="module")
def token(client):
    res = client.get("/api/csrf-token")
    assert res.status_code == 200
    return res.json()["csrf_token"]


def auth(token):
    return {"X-CSRF-Token": token, "Origin": LOCAL}


def test_health_is_public_and_reports_version(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["version"] == "1.0.0"


def test_settings_requires_token(client):
    # Application IDを含む設定はトークン無しでは読めない
    assert client.get("/api/settings").status_code == 403


def test_settings_with_token(client, token):
    res = client.get("/api/settings", headers=auth(token))
    assert res.status_code == 200
    assert res.json()["application_id"] == "TEST-SECRET-ID"
    assert res.json()["demo_mode"] is True
    assert res.json()["shutdown_server_on_close"] is False


def test_external_origin_rejected_even_with_token(client, token):
    headers = {"X-CSRF-Token": token, **EVIL_ORIGIN}
    assert client.get("/api/settings", headers=headers).status_code == 403
    assert client.post("/api/shutdown", headers=headers).status_code == 403
    assert client.get("/api/csrf-token", headers=EVIL_ORIGIN).status_code == 403


def test_evil_host_rejected(client, token):
    headers = {**auth(token), "Host": "evil.example"}
    assert client.get("/api/settings", headers=headers).status_code == 403
    assert client.get("/api/health", headers={"Host": "evil.example"}).status_code == 403


def test_put_settings_requires_token_and_works_with_it(client, token):
    assert client.put("/api/settings", json={"xvm_font_size": 14}).status_code == 403
    res = client.put(
        "/api/settings",
        json={"xvm_font_size": 14, "shutdown_server_on_close": True},
        headers=auth(token),
    )
    assert res.status_code == 200
    assert res.json()["xvm_font_size"] == 14.0
    assert res.json()["shutdown_server_on_close"] is True
    assert client.put(
        "/api/settings",
        json={"shutdown_server_on_close": "false"},
        headers=auth(token),
    ).status_code == 400


def test_mutating_apis_require_token(client, token):
    assert client.post("/api/shutdown").status_code == 403
    assert client.post("/api/replays/toolkit/launch").status_code == 403
    assert client.post(
        "/api/xvm/history/result", json={"match_id": 1, "result": "win"}
    ).status_code == 403
    # デモモードでは実行されず ok:false が返る（正規トークンあり）
    res = client.post("/api/replays/toolkit/launch", headers=auth(token))
    assert res.status_code == 200 and res.json()["ok"] is False
    res = client.post(
        "/api/xvm/history/result",
        json={"match_id": 1, "result": "win"}, headers=auth(token))
    assert res.status_code == 200 and res.json()["ok"] is False


def test_shutdown_with_token(client, token, monkeypatch):
    called = []
    monkeypatch.setattr(server, "_shutdown_everything", lambda: called.append(True))
    monkeypatch.setattr(server, "SHUTDOWN_DELAY_SEC", 0.01)
    server._shutting_down = False
    try:
        res = client.post("/api/shutdown", headers=auth(token))
        assert res.status_code == 200 and res.json()["ok"] is True
        import time
        for _ in range(50):
            if called:
                break
            time.sleep(0.02)
        assert called == [True]
    finally:
        server._shutting_down = False


def test_demo_apis(client, token):
    headers = auth(token)
    res = client.get("/api/search?q=demo", headers=headers)
    assert res.status_code == 200 and res.json()["results"]
    res = client.get("/api/xvm", headers=headers)
    assert res.status_code == 200 and res.json()["status"] == "demo"
    res = client.get("/api/player?nickname=Admiral_Demo&mode=pvp", headers=headers)
    assert res.status_code == 200 and res.json()["demo"] is True
    res = client.get("/api/xvm/history", headers=headers)
    assert res.status_code == 200 and res.json()["demo"] is True
    res = client.get(
        "/api/player/ships.csv?nickname=Admiral_Demo&mode=pvp", headers=headers)
    assert res.status_code == 200
    assert "text/csv" in res.headers["content-type"]
    # CSVもトークン無しでは取得できない
    assert client.get(
        "/api/player/ships.csv?nickname=Admiral_Demo&mode=pvp"
    ).status_code == 403


def test_security_pure_functions():
    assert security.is_local_host("127.0.0.1:8611")
    assert security.is_local_host("localhost:5173")
    assert not security.is_local_host("evil.example")
    assert security.origin_is_local("http://localhost:5173")
    assert not security.origin_is_local("https://evil.example")
    assert not security.origin_is_local("null")
    assert security.requires_csrf_token("POST", "/api/shutdown")
    assert security.requires_csrf_token("GET", "/api/settings")
    assert not security.requires_csrf_token("GET", "/api/health")
    assert security.token_matches("abc", "abc")
    assert not security.token_matches("abc", "abd")
    assert not security.token_matches(None, "abc")
