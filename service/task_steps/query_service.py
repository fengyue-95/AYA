"""Query task-step snapshots from Mongo for history backfill."""
from __future__ import annotations

import logging
from typing import Any

from service.task_steps.mongo_client import get_task_step_mongo_client
from service.task_steps.settings import load_task_step_mongo_settings

logger = logging.getLogger(__name__)


def get_latest_task_plan_by_session(session_id: str) -> dict[str, Any] | None:
    """Return latest run-step snapshot for one session, or None.

    Returned payload shape is compatible with frontend ManusPlan.
    It intentionally omits tool request/response call details.
    """
    sid = str(session_id or "").strip()
    if not sid:
        return None

    client = get_task_step_mongo_client()
    if client is None:
        return None

    settings = load_task_step_mongo_settings()
    collection = client[settings.database][settings.collection]
    try:
        # Find latest run(batch) by session updated time.
        latest_doc = collection.find_one(
            {"session_id": sid},
            projection={
                "_id": 0,
                "task_id": 1,
                "run_status": 1,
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
                    "updated_at": 1,
                    "run_status": 1,
                },
                sort=[("step_order", 1), ("step_id", 1)],
            )
        )
        if not rows:
            return None

        steps: list[dict[str, Any]] = []
        completed = 0
        run_status = str((latest_doc or {}).get("run_status") or "").strip().lower() or "running"
        for idx, row in enumerate(rows, start=1):
            step_status = str((row or {}).get("task_status") or "pending").strip().lower() or "pending"
            if step_status in {"done", "completed"}:
                completed += 1
            run_status = str((row or {}).get("run_status") or run_status or "running").strip().lower() or run_status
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
                    "retry_count": 0,
                    "fallback_count": 0,
                    "result_summary": result_summary,
                    "last_error": "",
                    # history backfill does not include tool request/response details
                    "calls": [],
                }
            )

        return {
            "task_id": task_id,
            "goal": "",
            "status": run_status,
            "round_index": 0,
            "completed_steps": completed,
            "replan_count": 0,
            "replan_history": [],
            "failure_reason": "",
            "final_answer": "",
            "steps": steps,
        }
    except Exception as exc:
        logger.warning("get_latest_task_plan_by_session failed: session_id=%s err=%s", sid, exc)
        return None

