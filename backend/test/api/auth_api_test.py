from __future__ import annotations

import pathlib
import sys
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api import auth as auth_api


def _build_client() -> TestClient:
    app = FastAPI()
    app.include_router(auth_api.router, prefix="/api")
    return TestClient(app)


def test_register_returns_success_message(monkeypatch) -> None:
    monkeypatch.setattr(
        auth_api,
        "register_user",
        lambda **_kwargs: SimpleNamespace(id=7, mobile="13800138000", email="alice@example.com", username="alice"),
    )

    client = _build_client()
    resp = client.post(
        "/api/auth/register",
        json={
            "mobile": "13800138000",
            "email": "alice@example.com",
            "username": "alice",
            "password": "Secret123!",
            "invite_code": "AYA-001",
        },
    )

    assert resp.status_code == 200
    assert resp.json()["message"] == "注册成功，请登录"


def test_login_sets_http_only_cookie(monkeypatch) -> None:
    monkeypatch.setattr(
        auth_api,
        "authenticate_user",
        lambda **_kwargs: SimpleNamespace(id=7, mobile="13800138000", email="alice@example.com", username="alice"),
    )
    monkeypatch.setattr(auth_api, "build_auth_cookie_value", lambda user_id: f"cookie-for-{user_id}")

    client = _build_client()
    resp = client.post(
        "/api/auth/login",
        json={"mobile": "13800138000", "password": "Secret123!"},
    )

    assert resp.status_code == 200
    assert "HttpOnly" in resp.headers["set-cookie"]
    assert "aya_auth=cookie-for-7" in resp.headers["set-cookie"]


def test_logout_clears_cookie() -> None:
    client = _build_client()
    resp = client.post("/api/auth/logout")

    assert resp.status_code == 200
    assert "aya_auth=" in resp.headers["set-cookie"]
    assert "Max-Age=0" in resp.headers["set-cookie"]


def test_me_returns_current_user(monkeypatch) -> None:
    monkeypatch.setattr(
        auth_api,
        "get_current_user_from_request",
        lambda _request: SimpleNamespace(id=7, mobile="13800138000", email="alice@example.com", username="alice"),
    )

    client = _build_client()
    resp = client.get("/api/auth/me")

    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == 7
    assert data["username"] == "alice"
