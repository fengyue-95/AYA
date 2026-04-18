"""Repository for persisting run task steps into MongoDB."""
from __future__ import annotations

import logging

from backend.service.storage.mongo_task_step_service import upsert_task_step_rows

logger = logging.getLogger(__name__)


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
    steps: list[dict[str, object]],
) -> int:
    """Upsert all step rows for one run snapshot."""
    sid = str(session_id or "").strip()
    tid = str(task_id or "").strip()
    if not sid or not tid or not steps:
        return 0
    try:
        return upsert_task_step_rows(
            session_id=sid,
            task_id=tid,
            run_status=run_status,
            run_seq=run_seq,
            base_goal=base_goal,
            root_task_id=root_task_id,
            parent_task_id=parent_task_id,
            attempt_no=attempt_no,
            is_resumable=is_resumable,
            steps=steps,
        )
    except Exception as exc:
        logger.warning(
            "upsert_task_steps failed: session_id=%s task_id=%s seq=%s err=%s",
            sid,
            tid,
            run_seq,
            exc,
        )
        return 0
