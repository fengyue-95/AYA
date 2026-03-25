from __future__ import annotations

from datetime import datetime
import pathlib
import sys
from types import SimpleNamespace

from sqlalchemy.exc import OperationalError

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api import message as message_api


def test_get_user_sessions_returns_count_and_items(monkeypatch) -> None:
    captured: dict[str, int] = {}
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
    def _list_user_sessions(**kwargs):
        captured["list_user_id"] = int(kwargs["user_id"])
        return rows

    def _count_user_sessions(**kwargs):
        captured["count_user_id"] = int(kwargs["user_id"])
        return 2

    monkeypatch.setattr(message_api, "list_user_sessions", _list_user_sessions)
    monkeypatch.setattr(message_api, "count_user_sessions", _count_user_sessions)

    result = message_api.get_user_sessions(
        user_id=1,
        current_user=SimpleNamespace(id=19950617),
        limit=50,
    )
    assert result.user_id == 19950617
    assert result.total == 2
    assert len(result.sessions) == 2
    assert result.sessions[0].title == "任务A"
    assert result.sessions[1].title.startswith("任务 s-2")
    assert captured["list_user_id"] == 19950617
    assert captured["count_user_id"] == 19950617


def test_delete_session_returns_deleted_flag(monkeypatch) -> None:
    monkeypatch.setattr(message_api, "soft_delete_session", lambda **_kwargs: True)

    result = message_api.delete_session(
        session_id="s-1",
        user_id=1,
        current_user=SimpleNamespace(id=19950617),
    )
    assert result.session_id == "s-1"
    assert result.deleted is True


def test_get_user_sessions_retries_after_lost_connection(monkeypatch) -> None:
    calls = {"count": 0}

    def flaky_list(**_kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise OperationalError("select 1", {}, Exception("(2013, 'Lost connection')"))
        return rows

    rows = [
        SimpleNamespace(
            session_id="s-ok",
            title="任务恢复",
            last_domain=None,
            created_at=datetime(2026, 2, 1, 10, 0, 0),
            updated_at=datetime(2026, 2, 1, 11, 0, 0),
        )
    ]
    monkeypatch.setattr(message_api, "list_user_sessions", flaky_list)
    monkeypatch.setattr(message_api, "count_user_sessions", lambda **_kwargs: 1)

    result = message_api.get_user_sessions(
        user_id=1,
        current_user=SimpleNamespace(id=19950617),
        limit=20,
    )
    assert result.total == 1
    assert result.sessions[0].session_id == "s-ok"


def test_get_session_messages_returns_history_for_owner(monkeypatch) -> None:
    rows = [
        SimpleNamespace(
            role="user",
            content="你好",
            task_id="run-1",
            extra_info={
                "run_id": "run-1",
                "attachments": [
                    {
                        "attachment_id": "att-1",
                        "session_id": "s-1",
                        "name": "photo.png",
                        "mime_type": "image/png",
                        "size": 128,
                        "kind": "image",
                        "relative_path": "uploads/att-1/photo.png",
                        "download_url": "/api/files/download?session_id=s-1&path=uploads/att-1/photo.png",
                    }
                ],
            },
            created_at=datetime(2026, 2, 26, 10, 0, 0),
        ),
        SimpleNamespace(
            role="assistant",
            content="你好，我可以帮你规划行程",
            task_id="run-1",
            extra_info={"run_id": "run-1"},
            created_at=datetime(2026, 2, 26, 10, 0, 1),
        ),
    ]
    monkeypatch.setattr(
        message_api,
        "get_session_by_id",
        lambda **_kwargs: SimpleNamespace(session_id="s-1", user_id="19950617", status=1),
    )
    monkeypatch.setattr(message_api, "list_chat_messages_by_session", lambda **_kwargs: rows)
    monkeypatch.setattr(
        message_api,
        "get_latest_task_plan_by_session",
        lambda _session_id: {"task_id": "run-1", "steps": [{"step_id": "s1", "status": "done"}]},
    )
    monkeypatch.setattr(
        message_api,
        "get_task_plan_by_session_task",
        lambda _session_id, task_id: {"task_id": task_id, "steps": [{"step_id": "s1", "status": "done"}]},
    )

    result = message_api.get_session_messages(
        session_id="s-1",
        user_id=1,
        current_user=SimpleNamespace(id=19950617),
        limit=100,
    )
    assert result.session_id == "s-1"
    assert result.total == 2
    assert result.user_id == 19950617
    assert result.messages[0].role == "user"
    assert result.messages[1].role == "assistant"
    assert result.messages[0].run_id == "run-1"
    assert result.messages[0].attachments[0].name == "photo.png"
    assert result.latest_plan == {"task_id": "run-1", "steps": [{"step_id": "s1", "status": "done"}]}
    assert result.task_plans["run-1"]["task_id"] == "run-1"


def test_get_session_messages_keeps_attachment_only_user_message(monkeypatch) -> None:
    rows = [
        SimpleNamespace(
            role="user",
            content="",
            task_id="run-1",
            extra_info={
                "run_id": "run-1",
                "attachments": [
                    {
                        "attachment_id": "att-1",
                        "session_id": "s-1",
                        "name": "paper.pdf",
                        "mime_type": "application/pdf",
                        "size": 512,
                        "kind": "document",
                        "relative_path": "uploads/att-1/paper.pdf",
                        "download_url": "/api/files/download?session_id=s-1&path=uploads/att-1/paper.pdf",
                    }
                ],
            },
            created_at=datetime(2026, 2, 26, 10, 0, 0),
        ),
    ]
    monkeypatch.setattr(
        message_api,
        "get_session_by_id",
        lambda **_kwargs: SimpleNamespace(session_id="s-1", user_id="19950617", status=1),
    )
    monkeypatch.setattr(message_api, "list_chat_messages_by_session", lambda **_kwargs: rows)
    monkeypatch.setattr(message_api, "get_latest_task_plan_by_session", lambda _session_id: None)
    monkeypatch.setattr(message_api, "get_task_plan_by_session_task", lambda _session_id, task_id: None)

    result = message_api.get_session_messages(
        session_id="s-1",
        user_id=1,
        current_user=SimpleNamespace(id=19950617),
        limit=100,
    )
    assert result.total == 1
    assert result.messages[0].content == ""
    assert result.messages[0].attachments[0].name == "paper.pdf"


def test_get_session_messages_returns_empty_when_not_owner(monkeypatch) -> None:
    monkeypatch.setattr(
        message_api,
        "get_session_by_id",
        lambda **_kwargs: SimpleNamespace(session_id="s-1", user_id="other", status=1),
    )
    monkeypatch.setattr(
        message_api,
        "list_chat_messages_by_session",
        lambda **_kwargs: [SimpleNamespace(role="user", content="should not return", created_at=None)],
    )

    result = message_api.get_session_messages(
        session_id="s-1",
        user_id=1,
        current_user=SimpleNamespace(id=19950617),
        limit=100,
    )
    assert result.total == 0
    assert result.messages == []
    assert result.task_plans == {}
