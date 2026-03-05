from __future__ import annotations

from contextlib import contextmanager
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api.entity.chat_context import DecisionMeta
from service.chat import chat as chat_service


@contextmanager
def _fake_session_scope():
    yield object()


def _decision_meta() -> DecisionMeta:
    return DecisionMeta(
        domain_id="default",
        s_inertia=0.0,
        s_offset=0.0,
        route_type="NO_CACHE",
        reason="test",
        domain_hint="hint",
        standalone_query="query",
        orchestration_goal="goal",
        turn_type="new_intent",
        supplement_mode="none",
        effective_goal="goal",
        mode_reason="test",
        hit_count=0,
        max_score=None,
        doc_ids=[],
    )


def test_persist_user_message_on_start_writes_once(monkeypatch) -> None:
    created: list[dict] = []

    monkeypatch.setattr(chat_service, "session_scope", _fake_session_scope)
    monkeypatch.setattr(
        chat_service.ChatMessagesDAO,
        "create",
        lambda **kwargs: created.append(kwargs),
    )

    chat_service._persist_user_message_on_start(
        session_id="s-1",
        run_id="r-1",
        domain_id="default",
        user_content="你好",
    )

    assert len(created) == 1
    assert created[0]["role"] == "user"
    assert created[0]["content"] == "你好"
    assert created[0]["task_id"] == "r-1"


def test_persist_assistant_reply_only_writes_assistant(monkeypatch) -> None:
    created: list[dict] = []

    monkeypatch.setattr(chat_service, "session_scope", _fake_session_scope)
    monkeypatch.setattr(
        chat_service.ChatMessagesDAO,
        "create",
        lambda **kwargs: created.append(kwargs),
    )
    monkeypatch.setattr(chat_service.memory_store, "append_message", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(chat_service, "get_redis_clients", lambda: (None, object()))
    monkeypatch.setattr(chat_service, "get_embedding", lambda _text, session_id=None: [0.1])
    monkeypatch.setattr(chat_service, "upsert_user_memory", lambda **_kwargs: None)

    chat_service._persist_assistant_reply(
        session_id="s-1",
        run_id="r-1",
        user_id=19950617,
        domain_id="default",
        assistant_reply="这是助手回复",
        decision_meta=_decision_meta(),
        assistant_thinking="",
        generated_files=[],
    )

    assert len(created) == 1
    assert created[0]["role"] == "assistant"
    assert created[0]["content"] == "这是助手回复"
    assert created[0]["task_id"] == "r-1"
