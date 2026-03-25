"""Signed auth cookie helpers."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from typing import Any

_AUTH_COOKIE_NAME = "aya_auth"


def get_auth_cookie_name() -> str:
    return _AUTH_COOKIE_NAME


def _get_secret() -> str:
    return str(os.getenv("AUTH_COOKIE_SECRET", "aya-dev-auth-secret") or "aya-dev-auth-secret")


def build_auth_cookie_value(user_id: int) -> str:
    payload = {"user_id": int(user_id)}
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    body = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(_get_secret().encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def parse_auth_cookie_value(value: str | None) -> dict[str, Any] | None:
    token = str(value or "").strip()
    if not token or "." not in token:
        return None
    body, sig = token.rsplit(".", 1)
    expected = hmac.new(_get_secret().encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return None
    padding = "=" * (-len(body) % 4)
    try:
        raw = base64.urlsafe_b64decode(f"{body}{padding}".encode("ascii"))
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload

