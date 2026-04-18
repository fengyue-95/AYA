"""Task steps 包入口（无副作用导出，避免循环依赖）。

为什么改成懒加载：
- service.storage.mongo_task_step_service 会依赖 service.task_steps.mongo_client；
- 若 __init__ 在导入时立即聚合 query/sync，再反向导入 storage，容易触发环依赖；
- 这里通过函数内 import 延迟加载，避免 import-time 循环。
"""
from __future__ import annotations

from typing import Any


def sync_task_steps_from_run_state(
    run_state: dict[str, Any],
    *,
    fallback_session_id: str = "",
    fallback_task_id: str = "",
    fallback_seq: int = 0,
) -> int:
    """懒加载转发：运行态 -> Mongo 任务步骤快照。"""
    from backend.service.task_steps.sync_service import sync_task_steps_from_run_state as _impl

    return _impl(
        run_state,
        fallback_session_id=fallback_session_id,
        fallback_task_id=fallback_task_id,
        fallback_seq=fallback_seq,
    )


def get_latest_task_plan_by_session(session_id: str) -> dict[str, Any] | None:
    """懒加载转发：按 session 读取最新任务快照。"""
    from backend.service.task_steps.query_service import get_latest_task_plan_by_session as _impl

    return _impl(session_id)


def get_task_plan_by_session_task(session_id: str, task_id: str) -> dict[str, Any] | None:
    """懒加载转发：按 session + task 读取任务快照。"""
    from backend.service.task_steps.query_service import get_task_plan_by_session_task as _impl

    return _impl(session_id, task_id)


__all__ = [
    "sync_task_steps_from_run_state",
    "get_latest_task_plan_by_session",
    "get_task_plan_by_session_task",
]
