"""Project reducer run-state into Mongo task-step documents."""
from __future__ import annotations

import logging
from typing import Any

from service.task_steps.repository import upsert_task_steps

logger = logging.getLogger(__name__)


def _status_text(value: Any, default: str = "pending") -> str:
    if value is None:
        return default
    text = str(getattr(value, "value", value) or "").strip().lower()
    return text or default


def _safe_int(value: Any, default: int = 0, minimum: int = 0) -> int:
    try:
        parsed = int(value)
    except Exception:
        parsed = default
    return max(minimum, parsed)


def _normalize_calls(raw_calls: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if isinstance(raw_calls, dict):
        iterator = raw_calls.values()
    elif isinstance(raw_calls, list):
        iterator = raw_calls
    else:
        return rows

    for idx, item in enumerate(iterator, start=1):
        if not isinstance(item, dict):
            continue
        call_id = str(item.get("call_id") or f"call-{idx}").strip() or f"call-{idx}"
        request = item.get("request")
        response = item.get("response")
        rows.append(
            {
                "call_id": call_id,
                "round_index": _safe_int(item.get("round_index"), default=0, minimum=0),
                "method": str(item.get("method") or "tool.call").strip() or "tool.call",
                "tool_name": str(item.get("tool_name") or "").strip(),
                "request": request if isinstance(request, dict) else {},
                "response": response if isinstance(response, dict) else {},
            }
        )
    rows.sort(key=lambda row: (int(row.get("round_index") or 0), str(row.get("call_id") or "")))
    return rows


def _normalize_steps(raw_steps: Any) -> list[dict[str, Any]]:
    """Normalize run_state.steps payload to ordered step rows."""
    rows: list[dict[str, Any]] = []
    if isinstance(raw_steps, dict):
        iterator = raw_steps.items()
    elif isinstance(raw_steps, list):
        iterator = [(str(item.get("step_id") or ""), item) for item in raw_steps if isinstance(item, dict)]
    else:
        return rows

    for key, item in iterator:
        if not isinstance(item, dict):
            continue
        step_id = str(item.get("step_id") or key or "").strip()
        if not step_id:
            continue
        objective = str(item.get("objective") or "").strip()
        rows.append(
            {
                "step_id": step_id,
                "task_name": objective or step_id,
                "objective": objective or step_id,
                "task_status": _status_text(item.get("status"), default="pending"),
                "completion_criteria": str(item.get("completion_criteria") or "").strip(),
                "result_summary": str(item.get("result_summary") or "").strip(),
                "retry_count": _safe_int(item.get("retry_count"), default=0, minimum=0),
                "fallback_count": _safe_int(item.get("fallback_count"), default=0, minimum=0),
                "last_error": str(item.get("last_error") or "").strip(),
                "calls": _normalize_calls(item.get("calls")),
            }
        )
    return rows


def sync_task_steps_from_run_state(
    run_state_snapshot: dict[str, Any] | None,
    *,
    fallback_session_id: str = "",
    fallback_task_id: str = "",
    fallback_seq: int = 0,
) -> int:
    """Persist task steps from a reducer run-state snapshot.

    Returns upserted/modified count.
    """
    payload = run_state_snapshot if isinstance(run_state_snapshot, dict) else {}
    session_id = str(payload.get("thread_id") or fallback_session_id or "").strip()
    task_id = str(payload.get("run_id") or fallback_task_id or "").strip()
    if not session_id or not task_id:
        return 0

    run_status = _status_text(payload.get("status"), default="running")
    try:
        run_seq = int(payload.get("last_seq") or fallback_seq or 0)
    except Exception:
        run_seq = int(fallback_seq or 0)
    base_goal = str(payload.get("base_goal") or payload.get("goal") or "").strip()
    root_task_id = str(payload.get("root_task_id") or task_id).strip() or task_id
    parent_task_id = str(payload.get("parent_task_id") or "").strip()
    attempt_no = 1
    try:
        attempt_no = max(1, int(payload.get("attempt_no") or 1))
    except Exception:
        attempt_no = 1
    is_resumable = run_status == "paused"

    steps = _normalize_steps(payload.get("steps"))
    if not steps:
        return 0

    count = upsert_task_steps(
        session_id=session_id,
        task_id=task_id,
        run_status=run_status,
        run_seq=run_seq,
        base_goal=base_goal,
        root_task_id=root_task_id,
        parent_task_id=parent_task_id,
        attempt_no=attempt_no,
        is_resumable=is_resumable,
        steps=steps,
    )
    if count:
        logger.debug(
            "task_steps synced: session_id=%s task_id=%s steps=%s affected=%s",
            session_id,
            task_id,
            len(steps),
            count,
        )
    return count
