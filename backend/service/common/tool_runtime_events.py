"""Runtime tool event context for nested tool calls.

This module lets inner tool handlers emit `tool.request` / `tool.response`
events through the same sink used by orchestration, even when the outer step
tool is `llm`.
"""
from __future__ import annotations

import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Callable, Iterator


ToolEventEmitter = Callable[[str, dict[str, Any]], None]
GeneratedFileSink = Callable[[dict[str, Any]], None]


@dataclass(frozen=True)
class _ToolEventContext:
    emitter: ToolEventEmitter
    step_id: str
    round_index: int
    session_id: str
    run_id: str
    scope_run_id: str
    generated_file_sink: GeneratedFileSink | None = None


_CTX: ContextVar[_ToolEventContext | None] = ContextVar("tool_runtime_event_ctx", default=None)


@contextmanager
def bind_tool_event_context(
    *,
    emitter: ToolEventEmitter | None,
    step_id: str,
    round_index: int,
    session_id: str | None = None,
    run_id: str | None = None,
    scope_run_id: str | None = None,
    generated_file_sink: GeneratedFileSink | None = None,
) -> Iterator[None]:
    """Bind runtime tool event context in current execution scope."""
    if emitter is None:
        yield
        return
    token = _CTX.set(
        _ToolEventContext(
            emitter=emitter,
            step_id=str(step_id or ""),
            round_index=int(round_index or 0),
            session_id=str(session_id or "").strip(),
            run_id=str(run_id or "").strip(),
            scope_run_id=str(scope_run_id or run_id or "").strip(),
            generated_file_sink=generated_file_sink,
        )
    )
    try:
        yield
    finally:
        _CTX.reset(token)


def emit_tool_request(
    tool_name: str,
    request: dict[str, Any],
    *,
    event_meta: dict[str, Any] | None = None,
) -> str:
    """Emit nested tool.request event if context exists; returns call_id."""
    ctx = _CTX.get()
    if ctx is None:
        return ""
    call_id = f"{ctx.step_id}-inner-{time.time_ns()}"
    try:
        ctx.emitter(
            "tool.request",
            {
                "call_id": call_id,
                "step_id": ctx.step_id,
                "round_index": ctx.round_index,
                "tool_name": str(tool_name or ""),
                "request": dict(request or {}),
                **dict(event_meta or {}),
            },
        )
    except Exception:
        return ""
    return call_id


def emit_tool_response(
    *,
    call_id: str,
    tool_name: str,
    success: bool,
    duration_ms: int,
    response: dict[str, Any],
    event_meta: dict[str, Any] | None = None,
) -> None:
    """Emit nested tool.response event if context exists."""
    ctx = _CTX.get()
    if ctx is None:
        return
    try:
        ctx.emitter(
            "tool.response",
            {
                "call_id": str(call_id or ""),
                "step_id": ctx.step_id,
                "round_index": ctx.round_index,
                "tool_name": str(tool_name or ""),
                "success": bool(success),
                "duration_ms": int(duration_ms),
                "response": dict(response or {}),
                **dict(event_meta or {}),
            },
        )
    except Exception:
        return


def get_bound_session_id() -> str:
    """Get current bound session_id for local tool handlers."""
    ctx = _CTX.get()
    if ctx is None:
        return ""
    return str(ctx.session_id or "").strip()


def get_bound_run_id() -> str:
    """Get current bound run_id for local tool handlers."""
    ctx = _CTX.get()
    if ctx is None:
        return ""
    return str(ctx.run_id or "").strip()


def get_bound_scope_run_id() -> str:
    """Get current bound file-scope run_id for local tool handlers."""
    ctx = _CTX.get()
    if ctx is None:
        return ""
    return str(ctx.scope_run_id or "").strip()


def emit_generated_file(file_info: dict[str, Any]) -> None:
    """Emit generated file artifact to current run context if exists."""
    ctx = _CTX.get()
    if ctx is None or ctx.generated_file_sink is None:
        return
    try:
        payload = dict(file_info or {})
        if payload:
            ctx.generated_file_sink(payload)
    except Exception:
        return
