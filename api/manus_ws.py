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

from api.manus_run_store import (
    load_run_events_after,
    load_run_meta,
    persist_run_event,
    persist_run_init,
)
from service.chat.chat import SessionBusyError, handle_chat

router = APIRouter()
logger = logging.getLogger(__name__)

_RUN_HISTORY_LIMIT = 4000
_RUN_RETAIN_SECONDS = 600
_RUN_CACHE_LIMIT = 128
_TERMINAL_EVENTS = {"run.completed", "run.error"}


@dataclass
class RunRecord:
    """单个 run 的服务端状态与事件历史。"""

    run_id: str
    session_id: str
    user_id: int
    messages: list[dict[str, str]]
    status: str = "running"
    seq: int = 0
    history: list[dict[str, Any]] = field(default_factory=list)
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    cancel_event: Event = field(default_factory=Event)
    worker_task: asyncio.Task | None = None
    terminal_emitted: bool = False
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


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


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
    """写入 run 历史并广播给订阅连接。"""
    async with _RUNS_LOCK:
        record = _RUNS.get(run_id)
        if record is None:
            return
        if record.terminal_emitted:
            return
        record.seq += 1
        record.updated_at = time.time()
        envelope = {
            "type": event_type,
            "run_id": run_id,
            "session_id": record.session_id,
            "seq": record.seq,
            "ts": _now_iso(),
            "payload": payload or {},
        }
        record.history.append(envelope)
        if len(record.history) > _RUN_HISTORY_LIMIT:
            record.history = record.history[-_RUN_HISTORY_LIMIT:]
        if event_type in _TERMINAL_EVENTS:
            record.terminal_emitted = True
            if event_type == "run.completed":
                record.status = "completed"
            else:
                code = str((payload or {}).get("code") or "").upper()
                record.status = "cancelled" if code == "CANCELLED" else "failed"
        subscribers = list(record.subscribers)
        status_snapshot = record.status
        terminal_snapshot = bool(record.terminal_emitted)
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
        terminal_emitted=terminal_snapshot,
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
            if record.session_id == target and not record.terminal_emitted:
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


async def _build_run(
    req: RunStartRequest,
    loop: asyncio.AbstractEventLoop,
) -> RunRecord:
    run_id = str(uuid4())
    record = RunRecord(
        run_id=run_id,
        session_id=req.session_id,
        user_id=req.user_id,
        messages=[msg.model_dump() for msg in req.messages],
    )
    async with _RUNS_LOCK:
        for item in _RUNS.values():
            if item.session_id == req.session_id and not item.terminal_emitted:
                raise SessionBusyError(f"session {req.session_id} already has running task")
        _RUNS[run_id] = record
        await _cleanup_runs_locked()
    await asyncio.to_thread(persist_run_init, run_id, req.session_id, req.user_id)

    async def _worker() -> None:
        passthrough_blocklist = {"run.completed", "run.error"}

        def sink(event_type: str, payload: dict[str, Any]) -> None:
            # cycle 内部会发 run.completed/run.error，但 websocket 层需要在
            # handle_chat 全流程结束后统一收口终态，避免提前终止导致 assistant.final 丢失。
            if event_type in passthrough_blocklist:
                return
            safe_payload = payload if isinstance(payload, dict) else {"value": payload}
            loop.call_soon_threadsafe(
                lambda: asyncio.create_task(_publish_event(run_id, event_type, safe_payload))
            )

        try:
            result = await asyncio.to_thread(
                handle_chat,
                req.user_id,
                req.session_id,
                req.messages,
                "default",
                sink,
                True,
                record.cancel_event,
                req.force_new_intent,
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
        final_text = assistant_reply or plan_final or plan_reason
        if final_text:
            await _publish_event(run_id, "assistant.final", {"text": final_text})
            if not record.terminal_emitted:
                await _publish_event(
                    run_id,
                    "run.completed",
                    {
                        "status": plan_status,
                        "completed_steps": completed_steps,
                        "total_steps": total_steps,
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
    """支持 run.start / run.resume；连接内支持 run.cancel。"""
    await ws.accept()
    run_id = ""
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
            record = await _build_run(req, loop)
            run_id = record.run_id
            await _publish_event(run_id, "run.accepted", {"message": "accepted"})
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
                await ws.send_json(event)
                if str(event.get("type")) in _TERMINAL_EVENTS:
                    return

        async def _receiver() -> None:
            while True:
                command = await ws.receive_json()
                command_type = str(command.get("type") or "")
                if command_type != "run.cancel":
                    continue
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
