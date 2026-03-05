"""Repository for persisting run task steps into MongoDB."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from service.task_steps.mongo_client import get_task_step_mongo_client
from service.task_steps.settings import load_task_step_mongo_settings

logger = logging.getLogger(__name__)


def _safe_int(value: Any, default: int = 0, minimum: int = 0) -> int:
    try:
        parsed = int(value)
    except Exception:
        parsed = default
    return max(minimum, parsed)


def upsert_task_steps(
    *,
    session_id: str,
    task_id: str,
    run_status: str,
    run_seq: int,
    base_goal: str = "",
    root_task_id: str = "",
    parent_task_id: str = "",
    attempt_no: int = 1,
    is_resumable: bool = False,
    steps: list[dict[str, Any]],
) -> int:
    """Upsert all step rows for one run snapshot.

    Returns number of modified+upserted rows.
    """
    sid = str(session_id or "").strip()
    tid = str(task_id or "").strip()
    if not sid or not tid or not steps:
        return 0

    client = get_task_step_mongo_client()
    if client is None:
        return 0

    settings = load_task_step_mongo_settings()
    collection = client[settings.database][settings.collection]

    try:
        from pymongo import UpdateOne  # type: ignore

        _ensure_indexes(collection)

        now = datetime.now(timezone.utc)
        operations: list[Any] = []
        for index, step in enumerate(steps, start=1):
            step_id = str(step.get("step_id") or "").strip()
            if not step_id:
                continue
            task_name = str(step.get("task_name") or step.get("objective") or "").strip()
            objective = str(step.get("objective") or task_name or "").strip()
            result_summary = str(step.get("result_summary") or "").strip()
            task_status = str(step.get("task_status") or step.get("status") or "pending").strip().lower() or "pending"
            completion_criteria = str(step.get("completion_criteria") or "").strip()
            retry_count = _safe_int(step.get("retry_count"), default=0, minimum=0)
            fallback_count = _safe_int(step.get("fallback_count"), default=0, minimum=0)
            last_error = str(step.get("last_error") or "").strip()
            calls = step.get("calls")
            calls_rows = [dict(item) for item in list(calls or []) if isinstance(item, dict)]
            doc_id = f"{sid}:{tid}:{step_id}"
            incoming_seq = int(run_seq)
            should_apply_expr = {
                "$or": [
                    {"$eq": [{"$ifNull": ["$last_seq", None]}, None]},
                    {"$lte": ["$last_seq", incoming_seq]},
                ]
            }
            # 重要：
            # - 过滤条件仅按 _id，避免 out-of-order 事件触发 upsert 插入同 _id 导致 E11000；
            # - 字段写入通过 last_seq 条件门控，低 seq 事件不会覆盖高 seq 快照。
            update_pipeline = [
                {
                    "$set": {
                        "created_at": {"$ifNull": ["$created_at", now]},
                        "session_id": {"$cond": [should_apply_expr, sid, "$session_id"]},
                        "task_id": {"$cond": [should_apply_expr, tid, "$task_id"]},
                        "root_task_id": {
                            "$cond": [
                                should_apply_expr,
                                str(root_task_id or "").strip() or tid,
                                "$root_task_id",
                            ]
                        },
                        "parent_task_id": {
                            "$cond": [
                                should_apply_expr,
                                str(parent_task_id or "").strip(),
                                "$parent_task_id",
                            ]
                        },
                        "attempt_no": {
                            "$cond": [
                                should_apply_expr,
                                max(1, int(attempt_no or 1)),
                                {"$ifNull": ["$attempt_no", 1]},
                            ]
                        },
                        "base_goal": {
                            "$cond": [
                                should_apply_expr,
                                str(base_goal or "").strip(),
                                "$base_goal",
                            ]
                        },
                        "is_resumable": {
                            "$cond": [
                                should_apply_expr,
                                bool(is_resumable),
                                {"$ifNull": ["$is_resumable", False]},
                            ]
                        },
                        "step_id": {"$cond": [should_apply_expr, step_id, "$step_id"]},
                        "step_order": {
                            "$cond": [
                                should_apply_expr,
                                index,
                                {"$ifNull": ["$step_order", index]},
                            ]
                        },
                        "task_name": {"$cond": [should_apply_expr, task_name, "$task_name"]},
                        "step_name": {
                            "$cond": [should_apply_expr, objective or task_name or step_id, "$step_name"]
                        },
                        "objective": {"$cond": [should_apply_expr, objective, "$objective"]},
                        "task_status": {"$cond": [should_apply_expr, task_status, "$task_status"]},
                        "completion_criteria": {
                            "$cond": [should_apply_expr, completion_criteria, "$completion_criteria"]
                        },
                        "result_summary": {
                            "$cond": [should_apply_expr, result_summary, "$result_summary"]
                        },
                        "retry_count": {
                            "$cond": [
                                should_apply_expr,
                                retry_count,
                                {"$ifNull": ["$retry_count", 0]},
                            ]
                        },
                        "fallback_count": {
                            "$cond": [
                                should_apply_expr,
                                fallback_count,
                                {"$ifNull": ["$fallback_count", 0]},
                            ]
                        },
                        "last_error": {"$cond": [should_apply_expr, last_error, "$last_error"]},
                        "calls": {"$cond": [should_apply_expr, calls_rows, {"$ifNull": ["$calls", []]}]},
                        "run_status": {
                            "$cond": [
                                should_apply_expr,
                                str(run_status or "").strip().lower(),
                                "$run_status",
                            ]
                        },
                        "last_seq": {
                            "$cond": [
                                should_apply_expr,
                                incoming_seq,
                                {"$ifNull": ["$last_seq", 0]},
                            ]
                        },
                        "updated_at": {
                            "$cond": [should_apply_expr, now, {"$ifNull": ["$updated_at", now]}]
                        },
                    }
                }
            ]
            operations.append(UpdateOne({"_id": doc_id}, update_pipeline, upsert=True))

        if not operations:
            return 0

        result = collection.bulk_write(operations, ordered=False)
        return int((result.modified_count or 0) + (result.upserted_count or 0))
    except Exception as exc:
        logger.warning(
            "upsert_task_steps failed: session_id=%s task_id=%s seq=%s err=%s",
            sid,
            tid,
            run_seq,
            exc,
        )
        return 0


def _ensure_indexes(collection: Any) -> None:
    if getattr(collection, "_aya_task_steps_indexes_ready", False):
        return
    from pymongo import ASCENDING, DESCENDING  # type: ignore

    collection.create_index(
        [("session_id", ASCENDING), ("task_id", ASCENDING), ("step_id", ASCENDING)],
        name="idx_session_task_step",
        unique=True,
    )
    collection.create_index(
        [("session_id", ASCENDING), ("task_id", ASCENDING), ("step_order", ASCENDING)],
        name="idx_session_task_order",
    )
    collection.create_index(
        [("session_id", ASCENDING), ("updated_at", DESCENDING)],
        name="idx_session_updated",
    )
    setattr(collection, "_aya_task_steps_indexes_ready", True)
