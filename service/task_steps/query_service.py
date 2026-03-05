"""Query task-step snapshots from Mongo for history backfill."""
from __future__ import annotations

import logging
from typing import Any

from service.task_steps.mongo_client import get_task_step_mongo_client
from service.task_steps.settings import load_task_step_mongo_settings

logger = logging.getLogger(__name__)


def _safe_int(value: Any, default: int = 1, minimum: int = 1) -> int:
    try:
        parsed = int(value)
    except Exception:
        parsed = default
    return max(minimum, parsed)


def _normalize_calls(raw_calls: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not isinstance(raw_calls, list):
        return rows
    for idx, item in enumerate(raw_calls, start=1):
        if not isinstance(item, dict):
            continue
        request = item.get("request")
        response = item.get("response")
        rows.append(
            {
                "call_id": str(item.get("call_id") or f"call-{idx}").strip() or f"call-{idx}",
                "round_index": _safe_int(item.get("round_index"), default=0, minimum=0),
                "method": str(item.get("method") or "tool.call").strip() or "tool.call",
                "tool_name": str(item.get("tool_name") or "").strip(),
                "request": request if isinstance(request, dict) else {},
                "response": response if isinstance(response, dict) else {},
            }
        )
    rows.sort(key=lambda row: (int(row.get("round_index") or 0), str(row.get("call_id") or "")))
    return rows


def _build_plan_payload(
    *,
    task_id: str,
    run_status: str,
    rows: list[dict[str, Any]],
    base_goal: str = "",
    root_task_id: str = "",
    parent_task_id: str = "",
    attempt_no: int = 1,
    is_resumable: bool = False,
) -> dict[str, Any] | None:
    if not rows:
        return None
    steps: list[dict[str, Any]] = []
    completed = 0
    resolved_run_status = str(run_status or "").strip().lower() or "running"
    for idx, row in enumerate(rows, start=1):
        step_status = str((row or {}).get("task_status") or "pending").strip().lower() or "pending"
        if step_status in {"done", "completed"}:
            completed += 1
        resolved_run_status = (
            str((row or {}).get("run_status") or resolved_run_status or "running").strip().lower()
            or resolved_run_status
        )
        step_id = str((row or {}).get("step_id") or f"s{idx}").strip() or f"s{idx}"
        objective = str((row or {}).get("objective") or (row or {}).get("step_name") or step_id).strip()
        completion_criteria = str((row or {}).get("completion_criteria") or "").strip()
        result_summary = str((row or {}).get("result_summary") or "").strip()
        steps.append(
            {
                "step_id": step_id,
                "objective": objective,
                "completion_criteria": completion_criteria,
                "status": step_status,
                "retry_count": _safe_int((row or {}).get("retry_count"), default=0, minimum=0),
                "fallback_count": _safe_int((row or {}).get("fallback_count"), default=0, minimum=0),
                "result_summary": result_summary,
                "last_error": str((row or {}).get("last_error") or "").strip(),
                "calls": _normalize_calls((row or {}).get("calls")),
            }
        )

    can_continue = bool(is_resumable) or resolved_run_status == "paused"
    return {
        "task_id": task_id,
        "goal": str(base_goal or "").strip(),
        "base_goal": str(base_goal or "").strip(),
        "status": resolved_run_status,
        "can_continue": can_continue,
        "resume_from_task_id": str(parent_task_id or "").strip(),
        "root_task_id": str(root_task_id or "").strip() or task_id,
        "attempt_no": max(1, int(attempt_no or 1)),
        "round_index": 0,
        "completed_steps": completed,
        "replan_count": 0,
        "replan_history": [],
        "failure_reason": "",
        "final_answer": "",
        "steps": steps,
    }


def get_latest_task_plan_by_session(session_id: str) -> dict[str, Any] | None:
    """Return latest run-step snapshot for one session, or None."""
    sid = str(session_id or "").strip()
    if not sid:
        return None

    client = get_task_step_mongo_client()
    if client is None:
        return None

    settings = load_task_step_mongo_settings()
    collection = client[settings.database][settings.collection]
    try:
        latest_doc = collection.find_one(
            {"session_id": sid},
            projection={
                "_id": 0,
                "task_id": 1,
                "run_status": 1,
                "base_goal": 1,
                "root_task_id": 1,
                "parent_task_id": 1,
                "attempt_no": 1,
                "is_resumable": 1,
                "updated_at": 1,
            },
            sort=[("updated_at", -1)],
        )
        if not latest_doc:
            return None

        task_id = str((latest_doc or {}).get("task_id") or "").strip()
        if not task_id:
            return None

        rows = list(
            collection.find(
                {"session_id": sid, "task_id": task_id},
                projection={
                    "_id": 0,
                    "step_id": 1,
                    "step_order": 1,
                    "step_name": 1,
                    "objective": 1,
                    "completion_criteria": 1,
                    "task_status": 1,
                    "result_summary": 1,
                    "retry_count": 1,
                    "fallback_count": 1,
                    "last_error": 1,
                    "calls": 1,
                    "updated_at": 1,
                    "run_status": 1,
                },
                sort=[("step_order", 1), ("step_id", 1)],
            )
        )
        return _build_plan_payload(
            task_id=task_id,
            run_status=str((latest_doc or {}).get("run_status") or ""),
            rows=rows,
            base_goal=str((latest_doc or {}).get("base_goal") or ""),
            root_task_id=str((latest_doc or {}).get("root_task_id") or ""),
            parent_task_id=str((latest_doc or {}).get("parent_task_id") or ""),
            attempt_no=_safe_int((latest_doc or {}).get("attempt_no"), default=1, minimum=1),
            is_resumable=bool((latest_doc or {}).get("is_resumable")),
        )
    except Exception as exc:
        logger.warning("get_latest_task_plan_by_session failed: session_id=%s err=%s", sid, exc)
        return None


def get_task_plan_by_session_task(session_id: str, task_id: str) -> dict[str, Any] | None:
    """Return one run-step snapshot by session_id + task_id."""
    sid = str(session_id or "").strip()
    tid = str(task_id or "").strip()
    if not sid or not tid:
        return None

    client = get_task_step_mongo_client()
    if client is None:
        return None

    settings = load_task_step_mongo_settings()
    collection = client[settings.database][settings.collection]
    try:
        first_doc = collection.find_one(
            {"session_id": sid, "task_id": tid},
            projection={
                "_id": 0,
                "task_id": 1,
                "run_status": 1,
                "base_goal": 1,
                "root_task_id": 1,
                "parent_task_id": 1,
                "attempt_no": 1,
                "is_resumable": 1,
            },
            sort=[("updated_at", -1)],
        )
        if not first_doc:
            return None
        rows = list(
            collection.find(
                {"session_id": sid, "task_id": tid},
                projection={
                    "_id": 0,
                    "step_id": 1,
                    "step_order": 1,
                    "step_name": 1,
                    "objective": 1,
                    "completion_criteria": 1,
                    "task_status": 1,
                    "result_summary": 1,
                    "retry_count": 1,
                    "fallback_count": 1,
                    "last_error": 1,
                    "calls": 1,
                    "run_status": 1,
                },
                sort=[("step_order", 1), ("step_id", 1)],
            )
        )
        return _build_plan_payload(
            task_id=tid,
            run_status=str((first_doc or {}).get("run_status") or ""),
            rows=rows,
            base_goal=str((first_doc or {}).get("base_goal") or ""),
            root_task_id=str((first_doc or {}).get("root_task_id") or ""),
            parent_task_id=str((first_doc or {}).get("parent_task_id") or ""),
            attempt_no=_safe_int((first_doc or {}).get("attempt_no"), default=1, minimum=1),
            is_resumable=bool((first_doc or {}).get("is_resumable")),
        )
    except Exception as exc:
        logger.warning(
            "get_task_plan_by_session_task failed: session_id=%s task_id=%s err=%s",
            sid,
            tid,
            exc,
        )
        return None
