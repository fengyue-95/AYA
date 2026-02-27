from __future__ import annotations

import pathlib
import sys

import pytest
from fastapi import HTTPException

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import api.chat as chat_api
from service.chat.chat import SessionBusyError


def test_chat_returns_409_when_session_busy(monkeypatch) -> None:
    def _raise_busy(*_args, **_kwargs):
        raise SessionBusyError("session abc already has running task")

    monkeypatch.setattr(chat_api, "handle_chat", _raise_busy)
    payload = chat_api.ChatRequest(
        user_id=19950617,
        session_id="abc",
        dialogue=[chat_api.ChatMessage(role="user", content="你好")],
    )
    with pytest.raises(HTTPException) as exc_info:
        chat_api.chat(payload)
    assert exc_info.value.status_code == 409
