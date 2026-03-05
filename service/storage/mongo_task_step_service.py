"""Mongo 任务步骤存储服务（task_steps 快照层）。

主要调用入口：
1) service/task_steps/repository.py
   - upsert_task_step_rows（写入/更新步骤快照）
2) service/task_steps/query_service.py
   - get_latest_task_step_run_doc / get_task_step_run_doc / get_task_step_rows
3) service/task_steps/sync_service.py
   - 间接调用 repository -> 本模块，来自 api/manus_ws.py 的事件同步链路

涉及集合与字段（collection 默认: task_steps）：
- 文档主键 _id: "{session_id}:{task_id}:{step_id}"
- run 级字段：
  session_id, task_id, root_task_id, parent_task_id, attempt_no,
  base_goal, is_resumable, run_status, last_seq, created_at, updated_at
- step 级字段：
  step_id, step_order, step_name, task_name, objective, completion_criteria,
  task_status, result_summary, retry_count, fallback_count, last_error, calls

一致性策略：
- 用 last_seq 做门控，低序号事件不会覆盖高序号快照；
- _ensure_indexes 保证 session/task/step 查询与唯一性。
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from service.task_steps.mongo_client import get_task_step_mongo_client
from service.task_steps.settings import load_task_step_mongo_settings

logger = logging.getLogger(__name__)


def _safe_int(value: Any, default: int = 0, minimum: int = 0) -> int:
    """安全 int 转换，带下限保护。"""
    try:
        parsed = int(value)
    except Exception:
        parsed = default
    return max(minimum, parsed)


def _get_collection():
    """获取 task_steps 集合对象。"""
    client = get_task_step_mongo_client()
    if client is None:
        return None
    settings = load_task_step_mongo_settings()
    return client[settings.database][settings.collection]


def _ensure_indexes(collection: Any) -> None:
    """创建索引（进程内仅初始化一次）。"""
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


def upsert_task_step_rows(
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
    """批量 upsert 某次 run 的步骤快照。

    调用入口：
    - service/task_steps/repository.py::upsert_task_steps

    写入数据：
    - collection: task_steps
    - 主键: _id = "{session_id}:{task_id}:{step_id}"
    - 核心更新字段:
      run_status, last_seq, is_resumable, base_goal, root_task_id, parent_task_id,
      attempt_no, step_order, task_status, result_summary, last_error, calls, updated_at
    """
    sid = str(session_id or "").strip()
    tid = str(task_id or "").strip()
    if not sid or not tid or not steps:
        return 0

    collection = _get_collection()
    if collection is None:
        return 0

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
            task_status = (
                str(step.get("task_status") or step.get("status") or "pending").strip().lower()
                or "pending"
            )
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
                            "$cond": [should_apply_expr, index, {"$ifNull": ["$step_order", index]}]
                        },
                        "task_name": {"$cond": [should_apply_expr, task_name, "$task_name"]},
                        "step_name": {
                            "$cond": [
                                should_apply_expr,
                                objective or task_name or step_id,
                                "$step_name",
                            ]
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
                            "$cond": [should_apply_expr, retry_count, {"$ifNull": ["$retry_count", 0]}]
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
                            "$cond": [should_apply_expr, incoming_seq, {"$ifNull": ["$last_seq", 0]}]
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
            "upsert_task_step_rows failed: session_id=%s task_id=%s seq=%s err=%s",
            sid,
            tid,
            run_seq,
            exc,
        )
        return 0


def get_latest_task_step_run_doc(session_id: str) -> dict[str, Any] | None:
    """读取会话最新 run 的摘要文档（按 updated_at 倒序）。

    调用入口：
    - service/task_steps/query_service.py::get_latest_task_plan_by_session

    返回字段：
    - task_id, run_status, base_goal, root_task_id, parent_task_id,
      attempt_no, is_resumable, updated_at
    """
    sid = str(session_id or "").strip()
    if not sid:
        return None
    collection = _get_collection()
    if collection is None:
        return None
    try:
        return collection.find_one(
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
    except Exception as exc:
        logger.warning("get_latest_task_step_run_doc failed: session_id=%s err=%s", sid, exc)
        return None


def get_task_step_run_doc(session_id: str, task_id: str) -> dict[str, Any] | None:
    """读取指定 session_id + task_id 的 run 摘要文档。

    调用入口：
    - service/task_steps/query_service.py::get_task_plan_by_session_task

    返回字段：
    - task_id, run_status, base_goal, root_task_id, parent_task_id,
      attempt_no, is_resumable, updated_at
    """
    sid = str(session_id or "").strip()
    tid = str(task_id or "").strip()
    if not sid or not tid:
        return None
    collection = _get_collection()
    if collection is None:
        return None
    try:
        return collection.find_one(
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
                "updated_at": 1,
            },
            sort=[("updated_at", -1)],
        )
    except Exception as exc:
        logger.warning(
            "get_task_step_run_doc failed: session_id=%s task_id=%s err=%s",
            sid,
            tid,
            exc,
        )
        return None


def get_task_step_rows(session_id: str, task_id: str) -> list[dict[str, Any]]:
    """读取指定 run 的步骤列表（按 step_order/step_id 升序）。

    调用入口：
    - service/task_steps/query_service.py::{get_latest_task_plan_by_session, get_task_plan_by_session_task}

    返回字段：
    - step_id, step_order, step_name, objective, completion_criteria,
      task_status, result_summary, retry_count, fallback_count, last_error, calls, run_status
    """
    sid = str(session_id or "").strip()
    tid = str(task_id or "").strip()
    if not sid or not tid:
        return []
    collection = _get_collection()
    if collection is None:
        return []
    try:
        return list(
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
    except Exception as exc:
        logger.warning(
            "get_task_step_rows failed: session_id=%s task_id=%s err=%s",
            sid,
            tid,
            exc,
        )
        return []
