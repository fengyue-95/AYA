"""Shared auth dependencies for HTTP and WebSocket handlers."""
from __future__ import annotations

from fastapi import HTTPException, Request, WebSocket, WebSocketException, status

from backend.service.auth.service import get_authenticated_user
from backend.service.auth.session_cookie import get_auth_cookie_name, parse_auth_cookie_value


def _resolve_user_id_from_cookie_value(value: str | None) -> int:
    payload = parse_auth_cookie_value(value)
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="UNAUTHENTICATED")
    try:
        return int(payload.get("user_id"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="UNAUTHENTICATED") from exc


def get_current_user_from_request(request: Request):
    user_id = _resolve_user_id_from_cookie_value(request.cookies.get(get_auth_cookie_name()))
    user = get_authenticated_user(user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="UNAUTHENTICATED")
    return user


def require_current_user_from_websocket(websocket: WebSocket):
    try:
        user_id = _resolve_user_id_from_cookie_value(websocket.cookies.get(get_auth_cookie_name()))
    except HTTPException as exc:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION, reason=str(exc.detail)) from exc
    user = get_authenticated_user(user_id)
    if user is None:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION, reason="UNAUTHENTICATED")
    return user
