from __future__ import annotations

import asyncio
import pathlib
import sys
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api import manus_ws


def test_load_resume_events_from_store_prefers_meta_session(monkeypatch) -> None:
    monkeypatch.setattr(
        manus_ws,
        "load_run_meta",
        lambda _run_id: SimpleNamespace(session_id="s-meta"),
    )
    monkeypatch.setattr(
        manus_ws,
        "load_run_events_after",
        lambda _run_id, _last_seq: [
            {"type": "run.accepted", "run_id": "r-1", "session_id": "s-event", "seq": 1}
        ],
    )

    replay, session_id = asyncio.run(manus_ws._load_resume_events_from_store("r-1", 0))
    assert len(replay) == 1
    assert session_id == "s-meta"


def test_load_resume_events_from_store_uses_event_session_when_meta_missing(monkeypatch) -> None:
    monkeypatch.setattr(manus_ws, "load_run_meta", lambda _run_id: None)
    monkeypatch.setattr(
        manus_ws,
        "load_run_events_after",
        lambda _run_id, _last_seq: [
            {"type": "step.updated", "run_id": "r-2", "session_id": "s-event", "seq": 4}
        ],
    )

    replay, session_id = asyncio.run(manus_ws._load_resume_events_from_store("r-2", 3))
    assert len(replay) == 1
    assert session_id == "s-event"


def test_publish_event_accepts_valid_event_and_persists(monkeypatch) -> None:
    persisted: list[dict] = []

    def _fake_persist(event: dict, *, status: str, terminal_emitted: bool) -> None:
        persisted.append(
            {
                "event": dict(event),
                "status": status,
                "terminal_emitted": terminal_emitted,
            }
        )

    monkeypatch.setattr(manus_ws, "persist_run_event", _fake_persist)

    async def _case() -> manus_ws.RunRecord:
        manus_ws._RUNS_LOCK = asyncio.Lock()
        run_id = "r-valid"
        record = manus_ws.RunRecord(
            run_id=run_id,
            session_id="s-valid",
            user_id=19950617,
            messages=[{"role": "user", "content": "你好"}],
        )
        async with manus_ws._RUNS_LOCK:
            manus_ws._RUNS.clear()
            manus_ws._RUNS[run_id] = record
        await manus_ws._publish_event(
            run_id,
            "run.accepted",
            {"message": "accepted", "force_new_intent": False},
        )
        return record

    record = asyncio.run(_case())
    assert record.seq == 1
    assert record.reducer_state is not None
    assert record.reducer_state.status.value == "accepted"
    assert len(record.history) == 1
    assert record.history[0]["type"] == "run.accepted"
    assert len(persisted) == 1
    assert persisted[0]["event"]["seq"] == 1


def test_publish_event_rejects_invalid_transition(monkeypatch) -> None:
    persisted: list[dict] = []

    def _fake_persist(event: dict, *, status: str, terminal_emitted: bool) -> None:
        persisted.append(
            {
                "event": dict(event),
                "status": status,
                "terminal_emitted": terminal_emitted,
            }
        )

    monkeypatch.setattr(manus_ws, "persist_run_event", _fake_persist)

    async def _case() -> manus_ws.RunRecord:
        manus_ws._RUNS_LOCK = asyncio.Lock()
        run_id = "r-invalid"
        record = manus_ws.RunRecord(
            run_id=run_id,
            session_id="s-invalid",
            user_id=19950617,
            messages=[{"role": "user", "content": "你好"}],
        )
        async with manus_ws._RUNS_LOCK:
            manus_ws._RUNS.clear()
            manus_ws._RUNS[run_id] = record
        # 首事件直接 step.started：对 RunFSM 来说是非法转移，应该被 reducer 拒绝。
        await manus_ws._publish_event(
            run_id,
            "step.started",
            {"step_id": "s1", "status": "active", "round_index": 1},
        )
        return record

    record = asyncio.run(_case())
    assert record.seq == 0
    assert record.reducer_state is None
    assert record.history == []
    assert persisted == []


def test_publish_event_pause_marks_terminal(monkeypatch) -> None:
    persisted: list[dict] = []

    def _fake_persist(event: dict, *, status: str, terminal_emitted: bool) -> None:
        persisted.append(
            {
                "event": dict(event),
                "status": status,
                "terminal_emitted": terminal_emitted,
            }
        )

    monkeypatch.setattr(manus_ws, "persist_run_event", _fake_persist)

    async def _case() -> manus_ws.RunRecord:
        manus_ws._RUNS_LOCK = asyncio.Lock()
        run_id = "r-pause"
        record = manus_ws.RunRecord(
            run_id=run_id,
            session_id="s-pause",
            user_id=19950617,
            messages=[{"role": "user", "content": "你好"}],
        )
        async with manus_ws._RUNS_LOCK:
            manus_ws._RUNS.clear()
            manus_ws._RUNS[run_id] = record
        await manus_ws._publish_event(
            run_id,
            "run.accepted",
            {"message": "accepted"},
        )
        await manus_ws._publish_event(
            run_id,
            "plan.created",
            {"goal": "test", "status": "running", "steps": []},
        )
        await manus_ws._publish_event(
            run_id,
            "run.paused",
            {"code": "PAUSED", "message": "paused by user"},
        )
        return record

    record = asyncio.run(_case())
    assert record.status == "paused"
    assert record.terminal_emitted is True
    assert len(record.history) == 3
    assert record.history[-1]["type"] == "run.paused"
    assert persisted[-1]["status"] == "paused"
    assert persisted[-1]["terminal_emitted"] is True


def test_publish_event_unmapped_event_keeps_reducer_seq_contiguous(monkeypatch) -> None:
    persisted: list[dict] = []

    def _fake_persist(event: dict, *, status: str, terminal_emitted: bool) -> None:
        persisted.append(
            {
                "event": dict(event),
                "status": status,
                "terminal_emitted": terminal_emitted,
            }
        )

    monkeypatch.setattr(manus_ws, "persist_run_event", _fake_persist)

    async def _case() -> manus_ws.RunRecord:
        manus_ws._RUNS_LOCK = asyncio.Lock()
        run_id = "r-greeting-seq"
        record = manus_ws.RunRecord(
            run_id=run_id,
            session_id="s-greeting-seq",
            user_id=19950617,
            messages=[{"role": "user", "content": "你好"}],
        )
        async with manus_ws._RUNS_LOCK:
            manus_ws._RUNS.clear()
            manus_ws._RUNS[run_id] = record
        await manus_ws._publish_event(run_id, "run.accepted", {"message": "accepted"})
        await manus_ws._publish_event(
            run_id,
            "assistant.greeting.delta",
            {"delta": "已收到", "text": "已收到"},
        )
        await manus_ws._publish_event(
            run_id,
            "plan.created",
            {"goal": "test", "status": "running", "steps": []},
        )
        return record

    record = asyncio.run(_case())
    assert record.seq == 3
    assert record.reducer_state is not None
    assert int(record.reducer_state.last_seq) == 3
    assert record.reducer_state.status.value == "planning"
    assert [item["type"] for item in record.history] == [
        "run.accepted",
        "assistant.greeting.delta",
        "plan.created",
    ]
    assert len(persisted) == 3


def test_find_active_run_ignores_cancel_requested_record() -> None:
    async def _case() -> str | None:
        manus_ws._RUNS_LOCK = asyncio.Lock()
        record = manus_ws.RunRecord(
            run_id="r-cancelled-pending",
            session_id="s-1",
            user_id=19950617,
            messages=[{"role": "user", "content": "hello"}],
        )
        record.cancel_event.set()
        async with manus_ws._RUNS_LOCK:
            manus_ws._RUNS.clear()
            manus_ws._RUNS[record.run_id] = record
        return await manus_ws._find_active_run_by_session("s-1")

    busy = asyncio.run(_case())
    assert busy is None


def test_find_active_run_returns_non_terminal_non_cancelled() -> None:
    async def _case() -> str | None:
        manus_ws._RUNS_LOCK = asyncio.Lock()
        record = manus_ws.RunRecord(
            run_id="r-active",
            session_id="s-2",
            user_id=19950617,
            messages=[{"role": "user", "content": "hello"}],
        )
        async with manus_ws._RUNS_LOCK:
            manus_ws._RUNS.clear()
            manus_ws._RUNS[record.run_id] = record
        return await manus_ws._find_active_run_by_session("s-2")

    busy = asyncio.run(_case())
    assert busy == "r-active"


def test_stream_reassurance_greeting_emits_incremental_events(monkeypatch) -> None:
    async def _fast_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(manus_ws, "persist_run_event", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        manus_ws,
        "build_reassurance_greeting_for_frontend",
        lambda user_request, session_id=None, user_id=None: f"已收到您的需求，正在处理：{user_request}",
    )
    monkeypatch.setattr(manus_ws.asyncio, "sleep", _fast_sleep)

    async def _case() -> manus_ws.RunRecord:
        manus_ws._RUNS_LOCK = asyncio.Lock()
        record = manus_ws.RunRecord(
            run_id="r-greeting",
            session_id="s-greeting",
            user_id=19950617,
            messages=[{"role": "user", "content": "写一份白皮书"}],
        )
        async with manus_ws._RUNS_LOCK:
            manus_ws._RUNS.clear()
            manus_ws._RUNS[record.run_id] = record
        await manus_ws._publish_event(record.run_id, "run.accepted", {"message": "accepted"})
        await manus_ws._stream_reassurance_greeting(record)
        return record

    record = asyncio.run(_case())
    event_types = [item["type"] for item in record.history]
    assert event_types[0] == "run.accepted"
    assert manus_ws._GREETING_STREAM_EVENT in event_types
    assert event_types[-1] == manus_ws._GREETING_COMPLETED_EVENT

    delta_events = [item for item in record.history if item["type"] == manus_ws._GREETING_STREAM_EVENT]
    assert len(delta_events) >= 2
    assert delta_events[0]["payload"]["text"] != delta_events[-1]["payload"]["text"]
    assert delta_events[-1]["payload"]["text"] == "已收到您的需求，正在处理：写一份白皮书"
    assert record.history[-1]["payload"]["text"] == "已收到您的需求，正在处理：写一份白皮书"


def test_stream_final_summary_emits_incremental_events(monkeypatch) -> None:
    async def _fast_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(manus_ws, "persist_run_event", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(manus_ws.asyncio, "sleep", _fast_sleep)
    final_text = "这是最终总结输出，并且还包含额外信息用于验证流式分片"

    async def _case() -> tuple[manus_ws.RunRecord, str]:
        manus_ws._RUNS_LOCK = asyncio.Lock()
        record = manus_ws.RunRecord(
            run_id="r-final-stream",
            session_id="s-final-stream",
            user_id=19950617,
            messages=[{"role": "user", "content": "hello"}],
        )
        async with manus_ws._RUNS_LOCK:
            manus_ws._RUNS.clear()
            manus_ws._RUNS[record.run_id] = record
        await manus_ws._publish_event(record.run_id, "run.accepted", {"message": "accepted"})
        streamed = await manus_ws._stream_final_summary(record.run_id, final_text)
        return record, streamed

    record, streamed = asyncio.run(_case())
    assert streamed == final_text
    event_types = [item["type"] for item in record.history]
    assert event_types[0] == "run.accepted"
    assert manus_ws._FINAL_STREAM_EVENT in event_types
    assert event_types[-1] == manus_ws._FINAL_COMPLETED_EVENT

    delta_events = [item for item in record.history if item["type"] == manus_ws._FINAL_STREAM_EVENT]
    assert len(delta_events) >= 2
    assert delta_events[-1]["payload"]["text"] == final_text
    assert record.history[-1]["payload"]["text"] == final_text


def test_build_run_start_request_prefers_authenticated_user() -> None:
    req = manus_ws.build_run_start_request(
        {
            "type": "run.start",
            "session_id": "s-auth",
            "user_id": 19950617,
            "messages": [{"role": "user", "content": "你好"}],
        },
        authenticated_user_id=7,
    )

    assert req.user_id == 7
    assert req.session_id == "s-auth"
