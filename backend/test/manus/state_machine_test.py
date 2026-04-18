from __future__ import annotations

import pathlib
import sys
from datetime import datetime, timezone
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api.entity.manus_event_schema import RunStatus, StepStatus, TurnMode
from backend.core.state_machine import reduce_raw_event


def _event(
    *,
    type_name: str,
    seq: int,
    payload: dict[str, Any],
    run_id: str = "run-1",
    thread_id: str = "thread-1",
    turn_id: str = "turn-1",
) -> dict[str, Any]:
    """构造测试事件，保持字段完整且可复用。"""
    return {
        "event_id": f"evt-{seq}-{type_name.lower()}",
        "type": type_name,
        "run_id": run_id,
        "thread_id": thread_id,
        "turn_id": turn_id,
        "seq": seq,
        "ts": datetime(2026, 2, 27, 12, 0, 0, tzinfo=timezone.utc),
        "source": "test",
        "payload": payload,
    }


def _apply_events(events: list[dict[str, Any]]):
    """顺序执行一组事件，要求全部被 reducer 接纳。"""
    state = None
    result = None
    for raw in events:
        result = reduce_raw_event(state, raw)
        assert result.accepted, result.reason
        state = result.state
    return state, result


def test_state_machine_happy_path() -> None:
    events = [
        _event(
            type_name="RUN_ACCEPTED",
            seq=1,
            payload={"message": "accepted"},
        ),
        _event(
            type_name="PLAN_CREATED",
            seq=2,
            payload={
                "goal": "查询南京天气",
                "status": "running",
                "steps": [
                    {
                        "step_id": "s1",
                        "objective": "获取天气",
                        "completion_criteria": "返回天气数据",
                        "tool_name": "maps_weather",
                        "tool_args": {"city": "南京"},
                        "status": "pending",
                    }
                ],
            },
        ),
        _event(
            type_name="STEP_STARTED",
            seq=3,
            payload={"step_id": "s1", "status": "active", "round_index": 1},
        ),
        _event(
            type_name="TOOL_REQUESTED",
            seq=4,
            payload={
                "call_id": "call-1",
                "step_id": "s1",
                "tool_name": "maps_weather",
                "request": {"city": "南京"},
                "round_index": 1,
            },
        ),
        _event(
            type_name="TOOL_RESPONDED",
            seq=5,
            payload={
                "call_id": "call-1",
                "step_id": "s1",
                "tool_name": "maps_weather",
                "response": {"city": "南京", "weather": "晴"},
                "success": True,
                "duration_ms": 30,
                "round_index": 1,
            },
        ),
        _event(
            type_name="STEP_UPDATED",
            seq=6,
            payload={
                "step_id": "s1",
                "status": "done",
                "result_summary": "南京今天晴",
                "error": "",
            },
        ),
        _event(
            type_name="ASSISTANT_FINAL",
            seq=7,
            payload={"text": "南京今天晴，建议外出。"},
        ),
        _event(
            type_name="RUN_COMPLETED",
            seq=8,
            payload={
                "status": "completed",
                "completed_steps": 1,
                "total_steps": 1,
                "final_answer": "南京今天晴，建议外出。",
            },
        ),
    ]

    state, result = _apply_events(events)
    assert state is not None and result is not None
    assert state.status == RunStatus.COMPLETED
    assert state.final_answer == "南京今天晴，建议外出。"
    assert state.completed_steps == 1
    assert state.total_steps == 1

    step = state.steps["s1"]
    assert step.status == StepStatus.DONE
    assert "call-1" in step.calls
    assert step.calls["call-1"].response["weather"] == "晴"
    assert [effect.type for effect in result.effects] == [
        "persist_event",
        "persist_snapshot",
        "emit_ui",
    ]


def test_reject_invalid_seq_gap() -> None:
    result = reduce_raw_event(
        None,
        _event(
            type_name="RUN_ACCEPTED",
            seq=2,
            payload={"message": "accepted"},
        ),
    )
    assert result.accepted is False
    assert "invalid seq" in result.reason
    assert len(result.effects) == 1
    assert result.effects[0].type == "dead_letter"


def test_reject_non_replay_event_after_terminal() -> None:
    events = [
        _event(type_name="RUN_ACCEPTED", seq=1, payload={"message": "accepted"}),
        _event(
            type_name="PLAN_CREATED",
            seq=2,
            payload={
                "goal": "直接完成",
                "status": "running",
                "steps": [],
            },
        ),
        _event(
            type_name="RUN_COMPLETED",
            seq=3,
            payload={
                "status": "completed",
                "completed_steps": 0,
                "total_steps": 0,
                "final_answer": "done",
            },
        ),
    ]
    state, _ = _apply_events(events)
    reject = reduce_raw_event(
        state,
        _event(
            type_name="STEP_STARTED",
            seq=4,
            payload={"step_id": "s1", "status": "active"},
        ),
    )
    assert reject.accepted is False
    assert "terminal run rejects event" in reject.reason


def test_clarification_flow_waiting_user_to_running() -> None:
    events = [
        _event(type_name="RUN_ACCEPTED", seq=1, payload={"message": "accepted"}),
        _event(
            type_name="PLAN_CREATED",
            seq=2,
            payload={"goal": "缺参数任务", "status": "running", "steps": []},
        ),
        _event(
            type_name="CLARIFICATION_REQUESTED",
            seq=3,
            payload={
                "needs_input": True,
                "reason": "缺少出发日期",
                "missing_slots": ["date", "city"],
                "questions": [{"slot": "date", "question": "请提供日期", "required": True}],
            },
        ),
    ]
    state, _ = _apply_events(events)
    assert state.status == RunStatus.WAITING_USER
    assert state.mode == TurnMode.SUPPLEMENT_INCREMENTAL
    assert state.awaiting_slots == ["date", "city"]

    resume = reduce_raw_event(
        state,
        _event(
            type_name="USER_SUPPLEMENT_RECEIVED",
            seq=4,
            payload={"text": "明天", "resolved_slots": ["date"]},
        ),
    )
    assert resume.accepted is True
    assert resume.state.status == RunStatus.RUNNING
    assert resume.state.awaiting_slots == ["city"]
    assert resume.state.mode == TurnMode.SUPPLEMENT_INCREMENTAL


def test_reject_invalid_step_transition() -> None:
    events = [
        _event(type_name="RUN_ACCEPTED", seq=1, payload={"message": "accepted"}),
        _event(
            type_name="PLAN_CREATED",
            seq=2,
            payload={
                "goal": "测试步骤流转",
                "status": "running",
                "steps": [
                    {
                        "step_id": "s1",
                        "objective": "测试",
                        "completion_criteria": "完成",
                        "status": "pending",
                    }
                ],
            },
        ),
    ]
    state, _ = _apply_events(events)

    reject = reduce_raw_event(
        state,
        _event(
            type_name="STEP_STARTED",
            seq=3,
            payload={"step_id": "s1", "status": "done"},
        ),
    )
    assert reject.accepted is False
    assert "invalid step transition" in reject.reason


def test_waiting_user_accepts_plan_created_and_assistant_final() -> None:
    events = [
        _event(type_name="RUN_ACCEPTED", seq=1, payload={"message": "accepted"}),
        _event(
            type_name="PLAN_CREATED",
            seq=2,
            payload={"goal": "缺参数任务", "status": "running", "steps": []},
        ),
        _event(
            type_name="CLARIFICATION_REQUESTED",
            seq=3,
            payload={
                "needs_input": True,
                "reason": "缺少日期",
                "missing_slots": ["date"],
                "questions": [{"slot": "date", "question": "请提供日期", "required": True}],
            },
        ),
        _event(
            type_name="PLAN_CREATED",
            seq=4,
            payload={"goal": "缺参数任务", "status": "needs_user_input", "steps": []},
        ),
        _event(
            type_name="ASSISTANT_FINAL",
            seq=5,
            payload={"text": "请先补充日期信息。"},
        ),
    ]

    state, _ = _apply_events(events)
    assert state.status == RunStatus.WAITING_USER
    assert state.final_answer == "请先补充日期信息。"


def test_pause_transition_marks_run_resumable() -> None:
    events = [
        _event(type_name="RUN_ACCEPTED", seq=1, payload={"message": "accepted"}),
        _event(
            type_name="PLAN_CREATED",
            seq=2,
            payload={
                "goal": "暂停测试任务",
                "status": "running",
                "steps": [
                    {
                        "step_id": "s1",
                        "objective": "执行步骤",
                        "completion_criteria": "完成",
                        "status": "pending",
                    }
                ],
            },
        ),
        _event(
            type_name="RUN_PAUSED",
            seq=3,
            payload={"code": "PAUSED", "message": "paused by user"},
        ),
    ]
    state, _ = _apply_events(events)
    assert state.status == RunStatus.PAUSED
    assert state.terminal_emitted is True
    assert state.can_continue is True

    reject = reduce_raw_event(
        state,
        _event(
            type_name="STEP_STARTED",
            seq=4,
            payload={"step_id": "s1", "status": "active"},
        ),
    )
    assert reject.accepted is False
    assert "terminal run rejects event" in reject.reason
