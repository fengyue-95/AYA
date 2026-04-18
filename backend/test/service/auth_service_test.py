from __future__ import annotations

import pathlib
import sys
from types import SimpleNamespace

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.service.auth import service as auth_service
from scripts.generate_invite_codes import build_invite_rows


def test_hash_password_round_trip() -> None:
    password_hash = auth_service.hash_password("Secret123!")
    assert password_hash != "Secret123!"
    assert auth_service.verify_password("Secret123!", password_hash) is True
    assert auth_service.verify_password("Wrong123!", password_hash) is False


def test_register_user_hashes_password_before_persist(monkeypatch) -> None:
    monkeypatch.setattr(auth_service, "get_user_by_mobile", lambda _mobile: None)
    monkeypatch.setattr(auth_service, "get_user_by_email", lambda _email: None)
    monkeypatch.setattr(auth_service, "get_user_by_username", lambda _username: None)
    monkeypatch.setattr(
        auth_service,
        "get_invite_code_by_code",
        lambda _code: SimpleNamespace(id=1, code="AYA-001", max_uses=3, used_count=1, status=1),
    )

    captured: dict[str, object] = {}

    def _register(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            id=7,
            mobile=kwargs["mobile"],
            email=kwargs["email"],
            username=kwargs["username"],
            status=1,
        )

    monkeypatch.setattr(auth_service, "register_user_with_invite", _register)

    user = auth_service.register_user(
        mobile="13800138000",
        email="alice@example.com",
        username="alice",
        password="Secret123!",
        invite_code="AYA-001",
    )

    assert user.username == "alice"
    assert captured["invite_code"] == "AYA-001"
    assert captured["password_hash"] != "Secret123!"
    assert auth_service.verify_password("Secret123!", str(captured["password_hash"])) is True


def test_register_user_rejects_exhausted_invite(monkeypatch) -> None:
    monkeypatch.setattr(auth_service, "get_user_by_mobile", lambda _mobile: None)
    monkeypatch.setattr(auth_service, "get_user_by_email", lambda _email: None)
    monkeypatch.setattr(auth_service, "get_user_by_username", lambda _username: None)
    monkeypatch.setattr(
        auth_service,
        "get_invite_code_by_code",
        lambda _code: SimpleNamespace(id=1, code="AYA-001", max_uses=1, used_count=1, status=1),
    )

    with pytest.raises(auth_service.InviteCodeExhaustedError):
        auth_service.register_user(
            mobile="13800138000",
            email="alice@example.com",
            username="alice",
            password="Secret123!",
            invite_code="AYA-001",
        )


def test_build_invite_rows_respects_prefix_and_max_uses() -> None:
    rows = build_invite_rows(count=2, prefix="AYA", length=8, max_uses=5)

    assert len(rows) == 2
    assert all(item["code"].startswith("AYA-") for item in rows)
    assert all(len(item["code"].split("-", 1)[1]) == 8 for item in rows)
    assert all(item["max_uses"] == 5 for item in rows)
    assert all(item["used_count"] == 0 for item in rows)
    assert all(item["status"] == 1 for item in rows)
