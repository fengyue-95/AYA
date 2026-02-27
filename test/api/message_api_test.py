from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import pathlib
import sys
from types import SimpleNamespace

from sqlalchemy.exc import OperationalError

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api import message as message_api


@contextmanager
def _fake_session_scope():
    yield object()


def test_get_user_sessions_returns_count_and_items(monkeypatch) -> None:
    rows = [
        SimpleNamespace(
            session_id="s-1",
            title="任务A",
            last_domain="travel",
            created_at=datetime(2026, 2, 1, 10, 0, 0),
            updated_at=datetime(2026, 2, 1, 11, 0, 0),
        ),
        SimpleNamespace(
            session_id="s-2",
            title="",
            last_domain=None,
            created_at=datetime(2026, 2, 2, 10, 0, 0),
            updated_at=datetime(2026, 2, 2, 11, 0, 0),
        ),
    ]
    monkeypatch.setattr(message_api, "session_scope", _fake_session_scope)
    monkeypatch.setattr(
        message_api.ChatSessionsDAO,
        "list_by_user",
        lambda **_kwargs: rows,
    )
    monkeypatch.setattr(
        message_api.ChatSessionsDAO,
        "count_by_user",
        lambda **_kwargs: 2,
    )

    result = message_api.get_user_sessions(user_id=19950617, limit=50)
    assert result.user_id == 19950617
    assert result.total == 2
    assert len(result.sessions) == 2
    assert result.sessions[0].title == "任务A"
    assert result.sessions[1].title.startswith("任务 s-2")


def test_delete_session_returns_deleted_flag(monkeypatch) -> None:
    monkeypatch.setattr(message_api, "session_scope", _fake_session_scope)
    monkeypatch.setattr(
        message_api.ChatSessionsDAO,
        "soft_delete_by_session_id",
        lambda **_kwargs: True,
    )

    result = message_api.delete_session(session_id="s-1", user_id=19950617)
    assert result.session_id == "s-1"
    assert result.deleted is True


def test_get_user_sessions_retries_after_lost_connection(monkeypatch) -> None:
    calls = {"count": 0}

    @contextmanager
    def flaky_scope():
        calls["count"] += 1
        if calls["count"] == 1:
            raise OperationalError("select 1", {}, Exception("(2013, 'Lost connection')"))
        yield object()

    rows = [
        SimpleNamespace(
            session_id="s-ok",
            title="任务恢复",
            last_domain=None,
            created_at=datetime(2026, 2, 1, 10, 0, 0),
            updated_at=datetime(2026, 2, 1, 11, 0, 0),
        )
    ]
    monkeypatch.setattr(message_api, "session_scope", flaky_scope)
    monkeypatch.setattr(
        message_api.ChatSessionsDAO,
        "list_by_user",
        lambda **_kwargs: rows,
    )
    monkeypatch.setattr(
        message_api.ChatSessionsDAO,
        "count_by_user",
        lambda **_kwargs: 1,
    )

    result = message_api.get_user_sessions(user_id=19950617, limit=20)
    assert result.total == 1
    assert result.sessions[0].session_id == "s-ok"


def test_get_session_messages_returns_history_for_owner(monkeypatch) -> None:
    rows = [
        SimpleNamespace(
            role="user",
            content="你好",
            created_at=datetime(2026, 2, 26, 10, 0, 0),
        ),
        SimpleNamespace(
            role="assistant",
            content="你好，我可以帮你规划行程",
            created_at=datetime(2026, 2, 26, 10, 0, 1),
        ),
    ]
    monkeypatch.setattr(message_api, "session_scope", _fake_session_scope)
    monkeypatch.setattr(
        message_api.ChatSessionsDAO,
        "get_by_session_id",
        lambda **_kwargs: SimpleNamespace(session_id="s-1", user_id="19950617", status=1),
    )
    monkeypatch.setattr(
        message_api.ChatMessagesDAO,
        "list_by_session_id",
        lambda **_kwargs: rows,
    )

    result = message_api.get_session_messages(session_id="s-1", user_id=19950617, limit=100)
    assert result.session_id == "s-1"
    assert result.total == 2
    assert result.messages[0].role == "user"
    assert result.messages[1].role == "assistant"


def test_get_session_messages_returns_empty_when_not_owner(monkeypatch) -> None:
    monkeypatch.setattr(message_api, "session_scope", _fake_session_scope)
    monkeypatch.setattr(
        message_api.ChatSessionsDAO,
        "get_by_session_id",
        lambda **_kwargs: SimpleNamespace(session_id="s-1", user_id="other", status=1),
    )
    monkeypatch.setattr(
        message_api.ChatMessagesDAO,
        "list_by_session_id",
        lambda **_kwargs: [SimpleNamespace(role="user", content="should not return", created_at=None)],
    )

    result = message_api.get_session_messages(session_id="s-1", user_id=19950617, limit=100)
    assert result.total == 0
    assert result.messages == []
