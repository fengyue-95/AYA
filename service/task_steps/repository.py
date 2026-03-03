"""Repository for persisting run task steps into MongoDB."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from service.task_steps.mongo_client import get_task_step_mongo_client
from service.task_steps.settings import load_task_step_mongo_settings

logger = logging.getLogger(__name__)


def upsert_task_steps(
    *,
    session_id: str,
    task_id: str,
    run_status: str,
    run_seq: int,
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
            doc_id = f"{sid}:{tid}:{step_id}"
            filter_doc = {
                "_id": doc_id,
                "$or": [
                    {"last_seq": {"$exists": False}},
                    {"last_seq": {"$lte": int(run_seq)}},
                ],
            }
            update_doc = {
                "$set": {
                    "session_id": sid,
                    "task_id": tid,
                    "step_id": step_id,
                    "step_order": index,
                    "task_name": task_name,
                    "step_name": objective or task_name or step_id,
                    "objective": objective,
                    "task_status": task_status,
                    "completion_criteria": completion_criteria,
                    "result_summary": result_summary,
                    "run_status": str(run_status or "").strip().lower(),
                    "last_seq": int(run_seq),
                    "updated_at": now,
                },
                "$setOnInsert": {
                    "created_at": now,
                },
            }
            operations.append(UpdateOne(filter_doc, update_doc, upsert=True))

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
