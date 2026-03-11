"""Manus 实时执行 WebSocket API（含取消与断线重连补偿）。"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Event
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError

from api.entity.manus_event_schema import RunState, RunStatus
from api.manus_run_store import (
    load_run_events_after,
    load_run_meta,
    persist_run_event,
    persist_run_init,
)
from manus.state_machine import reduce_raw_event
from service.chat.chat import SessionBusyError, handle_chat
from service.chat.llm_generation import build_reassurance_greeting_for_frontend
from service.task_steps import (
    get_task_plan_by_session_task,
    sync_task_steps_from_run_state,
)

router = APIRouter()
logger = logging.getLogger(__name__)

_RUN_HISTORY_LIMIT = 4000
_RUN_RETAIN_SECONDS = 600
_RUN_CACHE_LIMIT = 128
_TERMINAL_EVENTS = {"run.completed", "run.error", "run.paused"}
_GREETING_STREAM_EVENT = "assistant.greeting.delta"
_GREETING_COMPLETED_EVENT = "assistant.greeting.completed"
_GREETING_STREAM_CHUNK_SIZE = 8
_GREETING_STREAM_DELAY_SECONDS = 0.03
_FINAL_STREAM_EVENT = "assistant.final.delta"
_FINAL_COMPLETED_EVENT = "assistant.final.completed"
_FINAL_STREAM_CHUNK_SIZE = 10
_FINAL_STREAM_DELAY_SECONDS = 0.02


@dataclass
class RunRecord:
    """单个 run 的服务端状态与事件历史。

    字段说明：
    - reducer_state: reducer 聚合态快照（RunState），作为统一状态真相；
    - turn_id: 当前会话回合标识，便于多轮串联追踪；
    - status/terminal_emitted: 向旧链路兼容的轻量镜像字段（前端和存储仍在使用）。
    """

    run_id: str
    session_id: str
    user_id: int
    messages: list[dict[str, str]]
    turn_id: str = field(default_factory=lambda: str(uuid4()))
    status: str = "running"
    seq: int = 0
    history: list[dict[str, Any]] = field(default_factory=list)
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    reducer_state: RunState | None = None
    cancel_event: Event = field(default_factory=Event)
    pause_event: Event = field(default_factory=Event)
    start_gate: asyncio.Event = field(default_factory=asyncio.Event)
    worker_task: asyncio.Task | None = None
    terminal_emitted: bool = False
    resume_from_task_id: str = ""
    root_task_id: str = ""
    attempt_no: int = 1
    base_goal: str = ""
    resume_plan_snapshot: dict[str, Any] | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)


_RUNS: dict[str, RunRecord] = {}
_RUNS_LOCK = asyncio.Lock()


class WsChatMessage(BaseModel):
    """WebSocket 聊天消息。"""

    role: str = Field(description="消息角色")
    content: str = Field(description="消息内容")


class RunStartRequest(BaseModel):
    """运行启动请求。"""

    type: Literal["run.start"] = "run.start"
    session_id: str = Field(description="会话 ID")
    user_id: int = Field(default=19950617, description="用户 ID")
    force_new_intent: bool = Field(
        default=False,
        description="若为 true，则本轮强制视为新提问，不与上一任务补充合并",
    )
    use_manus: bool | None = Field(
        default=None,
        description="是否强制使用 Manus 编排：true=强制编排，false=强制简单 LLM，null=按服务端默认配置",
    )
    resume_from_task_id: str | None = Field(
        default=None,
        description="从某个已暂停 task_id 继续（继续动作会创建新的 run_id）",
    )
    messages: list[WsChatMessage] = Field(default_factory=list, description="对话列表")


class RunResumeRequest(BaseModel):
    """断线恢复请求。"""

    type: Literal["run.resume"] = "run.resume"
    run_id: str = Field(description="运行 ID")
    last_seq: int = Field(default=0, ge=0, description="客户端已收到的最后 seq")


class RunCancelRequest(BaseModel):
    """取消运行请求。"""

    type: Literal["run.cancel"] = "run.cancel"
    run_id: str = Field(description="运行 ID")


class RunPauseRequest(BaseModel):
    """暂停运行请求。"""

    type: Literal["run.pause"] = "run.pause"
    run_id: str = Field(description="运行 ID")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _iso_from_datetime(value: datetime) -> str:
    """将 datetime 统一转为前端使用的 ISO UTC 文本。"""
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _to_jsonable_question_rows(value: Any) -> list[dict[str, Any]]:
    """标准化 clarification.questions 为 dict 列表。"""
    rows: list[dict[str, Any]] = []
    for item in list(value or []):
        if isinstance(item, dict):
            rows.append(dict(item))
        elif hasattr(item, "model_dump"):
            rows.append(dict(item.model_dump(mode="json")))
    return rows


def _to_jsonable_messages(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    """标准化输入消息，避免出现非字符串字段污染事件协议。"""
    normalized: list[dict[str, str]] = []
    for item in list(messages or []):
        role = str((item or {}).get("role") or "")
        content = str((item or {}).get("content") or "")
        if not role and not content:
            continue
        normalized.append({"role": role, "content": content})
    return normalized


def _latest_user_message_content(messages: list[dict[str, str]]) -> str:
    for item in reversed(list(messages or [])):
        role = str((item or {}).get("role") or "").strip().lower()
        content = str((item or {}).get("content") or "").strip()
        if role == "user" and content:
            return content
    return ""


def _split_text_for_streaming(text: str, chunk_size: int = _GREETING_STREAM_CHUNK_SIZE) -> list[str]:
    raw = str(text or "").strip()
    if not raw:
        return []
    size = max(1, int(chunk_size or _GREETING_STREAM_CHUNK_SIZE))
    return [raw[index : index + size] for index in range(0, len(raw), size)]


async def _stream_reassurance_greeting(record: RunRecord) -> None:
    user_request = _latest_user_message_content(record.messages)
    if not user_request:
        return

    greeting = (
        await asyncio.to_thread(
            build_reassurance_greeting_for_frontend,
            user_request,
            record.session_id,
            record.user_id,
        )
    ).strip()
    if not greeting:
        return

    accumulated = ""
    for chunk in _split_text_for_streaming(greeting):
        if record.cancel_event.is_set() or record.pause_event.is_set():
            break
        accumulated += chunk
        await _publish_event(
            record.run_id,
            _GREETING_STREAM_EVENT,
            {
                "delta": chunk,
                "text": accumulated,
            },
        )
        await asyncio.sleep(_GREETING_STREAM_DELAY_SECONDS)

    if accumulated:
        await _publish_event(
            record.run_id,
            _GREETING_COMPLETED_EVENT,
            {
                "text": accumulated,
            },
        )


async def _stream_final_summary(run_id: str, text: str) -> str:
    final_text = str(text or "").strip()
    if not final_text:
        return ""

    accumulated = ""
    for chunk in _split_text_for_streaming(final_text, chunk_size=_FINAL_STREAM_CHUNK_SIZE):
        accumulated += chunk
        await _publish_event(
            run_id,
            _FINAL_STREAM_EVENT,
            {
                "delta": chunk,
                "text": accumulated,
            },
        )
        await asyncio.sleep(_FINAL_STREAM_DELAY_SECONDS)

    await _publish_event(
        run_id,
        _FINAL_COMPLETED_EVENT,
        {
            "text": accumulated,
        },
    )
    return accumulated


def _map_run_status_to_legacy(state: RunState) -> tuple[str, bool]:
    """将 reducer 的 RunStatus 映射为当前 WS 兼容状态。"""
    status = state.status
    if status == RunStatus.COMPLETED:
        return "completed", True
    if status == RunStatus.FAILED:
        return "failed", True
    if status == RunStatus.ABORTED:
        return "cancelled", True
    if status == RunStatus.PAUSED:
        return "paused", True
    if status == RunStatus.WAITING_USER:
        return "needs_user_input", False
    return "running", False


def _canonical_type_and_payload(
    event_type: str,
    payload: dict[str, Any],
    record: RunRecord,
) -> tuple[str, dict[str, Any]] | None:
    """将现有 dot 事件转换为 canonical 事件类型与 payload。

    说明：
    - 当前前端和存储仍消费 dot 事件，因此这里是“入口转换层”；
    - reducer 只认 canonical 事件，本函数负责桥接两个协议；
    - 返回 None 表示该事件暂不纳入 reducer（保留旧透传行为）。
    """
    data = payload if isinstance(payload, dict) else {}
    if event_type == "run.accepted":
        return (
            "RUN_ACCEPTED",
            {
                "message": str(data.get("message") or "accepted"),
                "user_id": int(record.user_id),
                "force_new_intent": bool(data.get("force_new_intent") or False),
                "use_manus": data.get("use_manus"),
                "messages": _to_jsonable_messages(record.messages),
                "resume_from_task_id": str(record.resume_from_task_id or "") or None,
                "root_task_id": str(record.root_task_id or "") or None,
                "attempt_no": int(record.attempt_no or 1),
                "base_goal": str(record.base_goal or "") or None,
            },
        )
    if event_type == "plan.created":
        return (
            "PLAN_CREATED",
            {
                "goal": str(data.get("goal") or ""),
                "status": str(data.get("status") or "running"),
                "steps": list(data.get("steps") or []),
                "round_index": int(data.get("round_index") or 0),
                "completed_steps": int(data.get("completed_steps") or 0),
                "replan_count": int(data.get("replan_count") or 0),
                "failure_reason": str(data.get("failure_reason") or ""),
                "final_answer": str(data.get("final_answer") or ""),
                "awaiting_slots": list(data.get("awaiting_slots") or []),
                "clarification_questions": _to_jsonable_question_rows(
                    data.get("clarification_questions")
                ),
                "replan_history": list(data.get("replan_history") or []),
            },
        )
    if event_type == "step.started":
        return (
            "STEP_STARTED",
            {
                "step_id": str(data.get("step_id") or ""),
                "status": str(data.get("status") or "active"),
                "round_index": data.get("round_index"),
            },
        )
    if event_type == "tool.request":
        return (
            "TOOL_REQUESTED",
            {
                "call_id": str(data.get("call_id") or ""),
                "step_id": str(data.get("step_id") or ""),
                "tool_name": str(data.get("tool_name") or ""),
                "request": dict(data.get("request") or {}),
                "round_index": data.get("round_index"),
                "tool_source": str(data.get("tool_source") or ""),
                "tool_server_id": str(data.get("tool_server_id") or ""),
                "risk_level": str(data.get("risk_level") or ""),
                "hitl_required": bool(data.get("hitl_required") or False),
            },
        )
    if event_type == "tool.response":
        return (
            "TOOL_RESPONDED",
            {
                "call_id": str(data.get("call_id") or ""),
                "step_id": str(data.get("step_id") or ""),
                "tool_name": str(data.get("tool_name") or ""),
                "response": dict(data.get("response") or {}),
                "round_index": data.get("round_index"),
                "success": data.get("success"),
                "duration_ms": data.get("duration_ms"),
                "tool_source": str(data.get("tool_source") or ""),
                "tool_server_id": str(data.get("tool_server_id") or ""),
                "risk_level": str(data.get("risk_level") or ""),
                "hitl_required": bool(data.get("hitl_required") or False),
            },
        )
    if event_type == "step.updated":
        return (
            "STEP_UPDATED",
            {
                "step_id": str(data.get("step_id") or ""),
                "status": str(data.get("status") or "pending"),
                "result_summary": str(data.get("result_summary") or ""),
                "error": str(data.get("error") or ""),
            },
        )
    if event_type == "replan.applied":
        return (
            "REPLAN_APPLIED",
            {
                "replaced_step_id": str(data.get("replaced_step_id") or ""),
                "new_step_ids": list(data.get("new_step_ids") or []),
                "reason": str(data.get("reason") or ""),
                "round_index": data.get("round_index"),
            },
        )
    if event_type == "clarification.requested":
        return (
            "CLARIFICATION_REQUESTED",
            {
                "needs_input": bool(data.get("needs_input", True)),
                "reason": str(data.get("reason") or ""),
                "missing_slots": list(data.get("missing_slots") or []),
                "questions": _to_jsonable_question_rows(data.get("questions")),
            },
        )
    if event_type == "assistant.final":
        return (
            "ASSISTANT_FINAL",
            {
                "text": str(data.get("text") or ""),
                "message_id": str(data.get("message_id") or "") or None,
            },
        )
    if event_type == "run.paused":
        return (
            "RUN_PAUSED",
            {
                "code": str(data.get("code") or "PAUSED"),
                "message": str(data.get("message") or "paused by user"),
            },
        )
    if event_type == "run.completed":
        return (
            "RUN_COMPLETED",
            {
                "status": str(data.get("status") or "completed"),
                "completed_steps": int(data.get("completed_steps") or 0),
                "total_steps": int(data.get("total_steps") or 0),
                "final_answer": str(data.get("final_answer") or ""),
            },
        )
    if event_type == "run.error":
        code = str(data.get("code") or "").upper()
        if code == "CANCELLED":
            return (
                "RUN_CANCELLED",
                {
                    "code": code,
                    "message": str(data.get("message") or "cancelled"),
                },
            )
        return (
            "RUN_FAILED",
            {
                "code": code or "UNKNOWN",
                "message": str(data.get("message") or ""),
                "detail": str(data.get("detail") or ""),
            },
        )
    if event_type == "run.replayed":
        return (
            "RUN_REPLAYED",
            {
                "count": int(data.get("count") or 0),
                "source": str(data.get("source") or ""),
                "from_seq": data.get("from_seq"),
                "to_seq": data.get("to_seq"),
            },
        )
    if event_type == "user.supplement.received":
        return (
            "USER_SUPPLEMENT_RECEIVED",
            {
                "text": str(data.get("text") or ""),
                "resolved_slots": list(data.get("resolved_slots") or []),
            },
        )
    if event_type == "user.new_intent.received":
        return (
            "USER_NEW_INTENT_RECEIVED",
            {
                "text": str(data.get("text") or ""),
            },
        )
    return None


def _build_canonical_event(
    record: RunRecord,
    event_type: str,
    payload: dict[str, Any],
    next_seq: int,
) -> dict[str, Any] | None:
    """构造 reducer 所需的 canonical event。"""
    mapped = _canonical_type_and_payload(event_type, payload, record)
    if mapped is None:
        return None
    canonical_type, canonical_payload = mapped
    ts = datetime.now(timezone.utc)
    return {
        "event_id": str(uuid4()),
        "type": canonical_type,
        "run_id": record.run_id,
        "thread_id": record.session_id,
        "turn_id": record.turn_id,
        "seq": int(next_seq),
        "ts": ts,
        "source": "api.manus_ws",
        "payload": canonical_payload,
        "raw_event": {
            "type": event_type,
            "payload": dict(payload or {}),
        },
    }


async def _cleanup_runs_locked() -> None:
    """清理过期的终态 run，避免内存增长。"""
    now = time.time()
    expired = [
        run_id
        for run_id, record in _RUNS.items()
        if record.terminal_emitted
        and not record.subscribers
        and (now - record.updated_at) > _RUN_RETAIN_SECONDS
    ]
    for run_id in expired:
        _RUNS.pop(run_id, None)

    if len(_RUNS) <= _RUN_CACHE_LIMIT:
        return
    terminals = sorted(
        [item for item in _RUNS.values() if item.terminal_emitted and not item.subscribers],
        key=lambda item: item.updated_at,
    )
    overflow = len(_RUNS) - _RUN_CACHE_LIMIT
    for item in terminals[:overflow]:
        _RUNS.pop(item.run_id, None)


async def _publish_event(run_id: str, event_type: str, payload: dict[str, Any]) -> None:
    """写入 run 历史并广播给订阅连接。

    处理链路：
    1) 将 legacy dot 事件映射为 canonical 事件；
    2) 交给 reducer 做合法性校验与状态迁移；
    3) reducer 接纳后才生成 envelope、广播、持久化。
    """
    step_state_snapshot: dict[str, Any] | None = None
    should_sync_task_steps = event_type in {
        "plan.created",
        "step.started",
        "step.updated",
        "replan.applied",
        "run.paused",
        "run.completed",
        "run.error",
    }

    async with _RUNS_LOCK:
        record = _RUNS.get(run_id)
        if record is None:
            return
        if record.terminal_emitted:
            return
        safe_payload = payload if isinstance(payload, dict) else {"value": payload}
        next_seq = record.seq + 1
        canonical_event = _build_canonical_event(record, event_type, safe_payload, next_seq)
        ts = datetime.now(timezone.utc)
        if canonical_event is not None:
            reduced = reduce_raw_event(record.reducer_state, canonical_event)
            if not reduced.accepted:
                logger.warning(
                    "manus event rejected by reducer: run_id=%s type=%s reason=%s",
                    run_id,
                    event_type,
                    reduced.reason,
                )
                return
            record.reducer_state = reduced.state
            record.seq = int(reduced.state.last_seq)
            status_snapshot, terminal_snapshot = _map_run_status_to_legacy(reduced.state)
            record.status = status_snapshot
            record.terminal_emitted = terminal_snapshot
            ts = reduced.state.updated_at
            if should_sync_task_steps:
                try:
                    step_state_snapshot = reduced.state.model_dump(mode="python")
                except Exception:
                    step_state_snapshot = None
        else:
            # 兼容未纳入 canonical 的历史事件，保持原先透传行为。
            record.seq = next_seq
            status_snapshot = record.status
            terminal_snapshot = record.terminal_emitted
            if record.reducer_state is not None:
                # 未纳入 reducer 的透传事件也要推进 last_seq，
                # 否则后续 canonical 事件会因 seq gap 被 reducer 拒绝。
                record.reducer_state.last_seq = record.seq
                record.reducer_state.updated_at = ts
            if event_type in _TERMINAL_EVENTS:
                terminal_snapshot = True
                if event_type == "run.completed":
                    status_snapshot = "completed"
                else:
                    code = str((safe_payload or {}).get("code") or "").upper()
                    status_snapshot = "cancelled" if code == "CANCELLED" else "failed"
                record.status = status_snapshot
                record.terminal_emitted = terminal_snapshot

        record.updated_at = time.time()
        envelope = {
            "type": event_type,
            "run_id": run_id,
            "session_id": record.session_id,
            "seq": record.seq,
            "ts": _iso_from_datetime(ts),
            "payload": safe_payload,
        }
        record.history.append(envelope)
        if len(record.history) > _RUN_HISTORY_LIMIT:
            record.history = record.history[-_RUN_HISTORY_LIMIT:]
        subscribers = list(record.subscribers)
        await _cleanup_runs_locked()

    for queue in subscribers:
        try:
            queue.put_nowait(envelope)
        except Exception:
            continue
    await asyncio.to_thread(
        persist_run_event,
        envelope,
        status=status_snapshot,
        terminal_emitted=bool(terminal_snapshot),
    )
    if should_sync_task_steps and step_state_snapshot:
        await asyncio.to_thread(
            sync_task_steps_from_run_state,
            step_state_snapshot,
            fallback_session_id=str(envelope.get("session_id") or ""),
            fallback_task_id=str(envelope.get("run_id") or ""),
            fallback_seq=int(envelope.get("seq") or 0),
        )


async def _detach_subscriber(run_id: str, queue: asyncio.Queue) -> None:
    async with _RUNS_LOCK:
        record = _RUNS.get(run_id)
        if record is not None:
            record.subscribers.discard(queue)
        await _cleanup_runs_locked()


async def _attach_and_replay(
    run_id: str,
    after_seq: int,
) -> tuple[RunRecord | None, asyncio.Queue, list[dict[str, Any]]]:
    """订阅 run 并返回从指定 seq 之后的历史事件。"""
    queue: asyncio.Queue = asyncio.Queue()
    async with _RUNS_LOCK:
        record = _RUNS.get(run_id)
        if record is None:
            return None, queue, []
        record.subscribers.add(queue)
        record.updated_at = time.time()
        replay = [item for item in record.history if int(item.get("seq", 0)) > after_seq]
        await _cleanup_runs_locked()
    return record, queue, replay


async def _find_active_run_by_session(session_id: str) -> str | None:
    """查找同 session 的活动 run（终态以外）。"""
    target = str(session_id or "").strip()
    if not target:
        return None
    async with _RUNS_LOCK:
        for run_id, record in _RUNS.items():
            if (
                record.session_id == target
                and not record.terminal_emitted
                and not record.cancel_event.is_set()
            ):
                return run_id
    return None


async def _load_resume_events_from_store(
    run_id: str,
    last_seq: int,
) -> tuple[list[dict[str, Any]], str]:
    """内存 run 不存在时，尝试从 Redis 回放历史事件。"""
    meta = await asyncio.to_thread(load_run_meta, run_id)
    replay = await asyncio.to_thread(load_run_events_after, run_id, last_seq)
    if meta is None and not replay:
        return [], "unknown"
    session_id = str(getattr(meta, "session_id", "") or "unknown")
    if session_id == "unknown" and replay:
        session_id = str((replay[-1] or {}).get("session_id") or "unknown")
    return replay, session_id


def _safe_int(value: Any, default: int = 0, minimum: int | None = None) -> int:
    try:
        parsed = int(value)
    except Exception:
        parsed = default
    if minimum is not None:
        return max(minimum, parsed)
    return parsed


async def _load_resume_task_snapshot(
    *,
    session_id: str,
    task_id: str,
) -> dict[str, Any] | None:
    sid = str(session_id or "").strip()
    tid = str(task_id or "").strip()
    if not sid or not tid:
        return None
    snapshot = await asyncio.to_thread(get_task_plan_by_session_task, sid, tid)
    if not isinstance(snapshot, dict):
        return None
    status = str(snapshot.get("status") or "").strip().lower()
    can_continue = bool(snapshot.get("can_continue"))
    if status != "paused" or not can_continue:
        return None
    return snapshot


async def _build_run(
    req: RunStartRequest,
    loop: asyncio.AbstractEventLoop,
) -> RunRecord:
    run_id = str(uuid4())
    resume_from_task_id = str(req.resume_from_task_id or "").strip()
    resume_snapshot: dict[str, Any] | None = None
    root_task_id = run_id
    attempt_no = 1
    base_goal = ""
    if resume_from_task_id:
        resume_snapshot = await _load_resume_task_snapshot(
            session_id=req.session_id,
            task_id=resume_from_task_id,
        )
        if resume_snapshot is None:
            raise ValueError(f"resume source task is not resumable: {resume_from_task_id}")
        root_task_id = (
            str(resume_snapshot.get("root_task_id") or "").strip()
            or resume_from_task_id
        )
        attempt_no = _safe_int(resume_snapshot.get("attempt_no"), default=1, minimum=1) + 1
        base_goal = (
            str(resume_snapshot.get("base_goal") or "").strip()
            or str(resume_snapshot.get("goal") or "").strip()
        )
    else:
        for item in reversed(req.messages):
            if str(item.role or "").strip().lower() == "user":
                base_goal = str(item.content or "").strip()
                if base_goal:
                    break
    record = RunRecord(
        run_id=run_id,
        session_id=req.session_id,
        user_id=req.user_id,
        messages=[msg.model_dump() for msg in req.messages],
        resume_from_task_id=resume_from_task_id,
        root_task_id=root_task_id,
        attempt_no=attempt_no,
        base_goal=base_goal,
        resume_plan_snapshot=resume_snapshot,
    )
    async with _RUNS_LOCK:
        for item in _RUNS.values():
            if (
                item.session_id == req.session_id
                and not item.terminal_emitted
                and not item.cancel_event.is_set()
            ):
                raise SessionBusyError(f"session {req.session_id} already has running task")
        _RUNS[run_id] = record
        await _cleanup_runs_locked()
    await asyncio.to_thread(persist_run_init, run_id, req.session_id, req.user_id)

    async def _worker() -> None:
        passthrough_blocklist = {"run.completed", "run.error", "run.paused"}

        def sink(event_type: str, payload: dict[str, Any]) -> None:
            # cycle 内部会发 run.completed/run.error，但 websocket 层需要在
            # handle_chat 全流程结束后统一收口终态，避免提前终止导致 assistant.final 丢失。
            if event_type in passthrough_blocklist:
                return
            safe_payload = payload if isinstance(payload, dict) else {"value": payload}
            loop.call_soon_threadsafe(
                lambda: asyncio.create_task(_publish_event(run_id, event_type, safe_payload))
            )

        await record.start_gate.wait()
        if record.cancel_event.is_set():
            return
        if record.pause_event.is_set():
            if not record.terminal_emitted:
                await _publish_event(
                    run_id,
                    "run.paused",
                    {
                        "code": "PAUSED",
                        "message": "paused by user",
                        "can_continue": True,
                        "resume_from_task_id": record.resume_from_task_id or None,
                    },
                )
            return

        try:
            result = await asyncio.to_thread(
                handle_chat,
                user_id=req.user_id,
                session_id=req.session_id,
                messages=req.messages,
                domain="default",
                manus_event_sink=sink,
                force_manus=req.use_manus,
                manus_cancel_event=record.cancel_event,
                manus_pause_event=record.pause_event,
                force_new_intent=req.force_new_intent,
                run_id=run_id,
                resume_from_task_id=record.resume_from_task_id,
                resume_plan_snapshot=record.resume_plan_snapshot,
                resume_base_goal=record.base_goal,
            )
        except SessionBusyError as exc:
            await _publish_event(
                run_id,
                "run.error",
                {"code": "SESSION_BUSY", "message": str(exc)},
            )
            return
        except Exception as exc:
            logger.exception("manus run failed: run_id=%s err=%s", run_id, exc)
            await _publish_event(
                run_id,
                "run.error",
                {"code": "INTERNAL_ERROR", "message": str(exc)},
            )
            return

        if record.cancel_event.is_set():
            if not record.terminal_emitted:
                await _publish_event(
                    run_id,
                    "run.error",
                    {"code": "CANCELLED", "message": "cancelled by user"},
                )
            return

        assistant_reply = (result.context.assistant_reply or "").strip()
        plan = result.context.manus_plan
        plan_status = str(getattr(plan, "status", "completed") or "completed")
        completed_steps = int(getattr(plan, "completed_steps", 0) or 0)
        total_steps = len(getattr(plan, "steps", []) or [])
        plan_final = str(getattr(plan, "final_answer", "") or "").strip()
        plan_reason = str(getattr(plan, "failure_reason", "") or "").strip()

        # WebSocket 收口兜底：若 assistant_reply 为空，优先用计划产出的最终答案/失败原因回填，
        # 避免前端出现“发送失败”但实际上后端已完成（或已得出需补充信息）的情况。
        if plan_status.strip().lower() == "paused":
            if not record.terminal_emitted:
                await _publish_event(
                    run_id,
                    "run.paused",
                    {
                        "code": "PAUSED",
                        "message": plan_reason or "paused by user",
                        "can_continue": True,
                        "resume_from_task_id": record.resume_from_task_id or None,
                    },
                )
            return

        final_text = assistant_reply or plan_final or plan_reason
        if final_text:
            streamed_final_text = await _stream_final_summary(run_id, final_text)
            await _publish_event(
                run_id,
                "assistant.final",
                {"text": streamed_final_text or final_text},
            )
            if not record.terminal_emitted:
                if plan_status.strip().lower() == "needs_user_input":
                    # 需要用户补充信息属于本轮未闭环，终态按 run.error 收口，
                    # 避免 reducer 在 WAITING_USER 状态下拒绝 run.completed。
                    await _publish_event(
                        run_id,
                        "run.error",
                        {
                            "code": "NEEDS_USER_INPUT",
                            "message": plan_reason or streamed_final_text or final_text,
                        },
                    )
                else:
                    await _publish_event(
                        run_id,
                        "run.completed",
                        {
                            "status": plan_status,
                            "completed_steps": completed_steps,
                            "total_steps": total_steps,
                            "final_answer": plan_final or streamed_final_text or final_text,
                            "generated_files": [
                                (
                                    item.model_dump()
                                    if hasattr(item, "model_dump")
                                    else dict(item) if isinstance(item, dict) else {}
                                )
                                for item in list(getattr(result.context, "generated_files", []) or [])
                            ],
                        },
                    )
            return

        if not record.terminal_emitted:
            await _publish_event(
                run_id,
                "run.error",
                {"code": "EMPTY_ASSISTANT_REPLY", "message": "assistant reply is empty"},
            )

    record.worker_task = asyncio.create_task(_worker())
    return record


@router.websocket("/ws/manus-run")
async def ws_manus_run(ws: WebSocket) -> None:
    """支持 run.start / run.resume；连接内支持 run.pause / run.cancel。"""
    await ws.accept()
    run_id = ""
    should_stream_reassurance = False
    queue: asyncio.Queue | None = None
    sender_task: asyncio.Task | None = None
    receiver_task: asyncio.Task | None = None

    try:
        first_packet = await ws.receive_json()
        packet_type = str(first_packet.get("type") or "")
        loop = asyncio.get_running_loop()

        if packet_type == "run.start":
            req = RunStartRequest(**first_packet)
            busy_run_id = await _find_active_run_by_session(req.session_id)
            if busy_run_id:
                await ws.send_json(
                    {
                        "type": "run.error",
                        "run_id": "unknown",
                        "session_id": req.session_id,
                        "seq": 0,
                        "ts": _now_iso(),
                        "payload": {
                            "code": "SESSION_BUSY",
                            "message": f"session {req.session_id} already has running task",
                            "busy_run_id": busy_run_id,
                        },
                    }
                )
                return
            try:
                record = await _build_run(req, loop)
            except ValueError as exc:
                await ws.send_json(
                    {
                        "type": "run.error",
                        "run_id": "unknown",
                        "session_id": req.session_id,
                        "seq": 0,
                        "ts": _now_iso(),
                        "payload": {
                            "code": "INVALID_RESUME_SOURCE",
                            "message": str(exc),
                        },
                    }
                )
                return
            run_id = record.run_id
            should_stream_reassurance = True
            await _publish_event(
                run_id,
                "run.accepted",
                {
                    "message": "accepted",
                    "force_new_intent": bool(req.force_new_intent),
                    "use_manus": req.use_manus,
                },
            )
            record, queue, replay = await _attach_and_replay(run_id, after_seq=0)
            if record is None:
                raise RuntimeError("run record disappeared")
        elif packet_type == "run.resume":
            req = RunResumeRequest(**first_packet)
            run_id = req.run_id
            record, queue, replay = await _attach_and_replay(run_id, after_seq=req.last_seq)
            if record is None:
                replay, persisted_session_id = await _load_resume_events_from_store(
                    run_id,
                    req.last_seq,
                )
                if not replay:
                    await ws.send_json(
                        {
                            "type": "run.error",
                            "run_id": run_id,
                            "session_id": "unknown",
                            "seq": 0,
                            "ts": _now_iso(),
                            "payload": {"code": "RUN_NOT_FOUND", "message": "run not found"},
                        }
                    )
                    return
                for event in replay:
                    await ws.send_json(event)
                await ws.send_json(
                    {
                        "type": "run.replayed",
                        "run_id": run_id,
                        "session_id": persisted_session_id,
                        "seq": int((replay[-1] or {}).get("seq") or 0),
                        "ts": _now_iso(),
                        "payload": {"count": len(replay), "source": "redis"},
                    }
                )
                return
        else:
            await ws.send_json(
                {
                    "type": "run.error",
                    "run_id": "unknown",
                    "session_id": "unknown",
                    "seq": 0,
                    "ts": _now_iso(),
                    "payload": {
                        "code": "INVALID_PACKET",
                        "message": "unsupported packet type",
                    },
                }
            )
            return

        for event in replay:
            await ws.send_json(event)

        if record.terminal_emitted:
            if not replay:
                terminal = next(
                    (item for item in reversed(record.history) if item.get("type") in _TERMINAL_EVENTS),
                    None,
                )
                if terminal is not None:
                    await ws.send_json(terminal)
            return

        async def _sender() -> None:
            if queue is None:
                return
            while True:
                event = await queue.get()
                try:
                    await ws.send_json(event)
                except Exception:
                    # 客户端已断开或连接已关闭：停止发送循环，避免抛出 RuntimeError 污染日志。
                    return
                if str(event.get("type")) in _TERMINAL_EVENTS:
                    return

        async def _receiver() -> None:
            while True:
                command = await ws.receive_json()
                command_type = str(command.get("type") or "")
                if command_type == "run.pause":
                    pause_req = RunPauseRequest(**command)
                    if pause_req.run_id != run_id:
                        continue
                    async with _RUNS_LOCK:
                        record = _RUNS.get(run_id)
                        if record is None or record.terminal_emitted:
                            continue
                        record.pause_event.set()
                    return
                if command_type == "run.cancel":
                    cancel_req = RunCancelRequest(**command)
                    if cancel_req.run_id != run_id:
                        continue
                    async with _RUNS_LOCK:
                        record = _RUNS.get(run_id)
                        if record is None or record.terminal_emitted:
                            continue
                        record.cancel_event.set()
                    await _publish_event(
                        run_id,
                        "run.error",
                        {"code": "CANCELLED", "message": "cancelled by user"},
                    )
                    return

        sender_task = asyncio.create_task(_sender())
        receiver_task = asyncio.create_task(_receiver())
        if should_stream_reassurance:
            try:
                await _stream_reassurance_greeting(record)
            except Exception as exc:
                logger.exception(
                    "stream reassurance greeting failed: run_id=%s err=%s",
                    run_id,
                    exc,
                )
            finally:
                record.start_gate.set()
        await sender_task
    except WebSocketDisconnect:
        return
    except SessionBusyError as exc:
        await ws.send_json(
            {
                "type": "run.error",
                "run_id": run_id or "unknown",
                "session_id": "unknown",
                "seq": 0,
                "ts": _now_iso(),
                "payload": {"code": "SESSION_BUSY", "message": str(exc)},
            }
        )
    except ValidationError as exc:
        await ws.send_json(
            {
                "type": "run.error",
                "run_id": run_id or "unknown",
                "session_id": "unknown",
                "seq": 0,
                "ts": _now_iso(),
                "payload": {"code": "INVALID_PACKET", "message": str(exc)},
            }
        )
    except Exception as exc:
        logger.exception("ws manus run failed: run_id=%s err=%s", run_id, exc)
        try:
            await ws.send_json(
                {
                    "type": "run.error",
                    "run_id": run_id or "unknown",
                    "session_id": "unknown",
                    "seq": 0,
                    "ts": _now_iso(),
                    "payload": {"code": "INTERNAL_ERROR", "message": str(exc)},
                }
            )
        except Exception:
            pass
    finally:
        if run_id:
            async with _RUNS_LOCK:
                record = _RUNS.get(run_id)
            if record is not None:
                record.start_gate.set()
        if receiver_task is not None and not receiver_task.done():
            receiver_task.cancel()
        if sender_task is not None and not sender_task.done():
            sender_task.cancel()
        if run_id and queue is not None:
            await _detach_subscriber(run_id, queue)
        try:
            await ws.close()
        except Exception:
            return
