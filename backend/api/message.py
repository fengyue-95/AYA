"""会话任务管理 API。"""
from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError

from backend.api.auth_deps import get_current_user_from_request
from backend.api.entity.chat_message import ChatAttachment
from backend.service.storage.mysql_chat_service import (
    count_user_sessions,
    get_session_by_id,
    list_chat_messages_by_session,
    list_user_sessions,
    soft_delete_session,
)
from backend.service.storage.mysql_dao.db import dispose_engine
from backend.service.task_steps import get_latest_task_plan_by_session, get_task_plan_by_session_task

router = APIRouter()
logger = logging.getLogger(__name__)


class SessionTaskItem(BaseModel):
    """会话任务项。"""

    session_id: str = Field(description="会话 ID")
    title: str = Field(description="任务标题")
    last_domain: str | None = Field(default=None, description="最后命中领域")
    created_at: datetime | None = Field(default=None, description="创建时间")
    updated_at: datetime | None = Field(default=None, description="更新时间")


class SessionTaskListResponse(BaseModel):
    """会话任务列表响应。"""

    user_id: int = Field(description="用户 ID")
    total: int = Field(description="任务总数")
    sessions: list[SessionTaskItem] = Field(description="任务列表")


class DeleteSessionResponse(BaseModel):
    """删除会话响应。"""

    session_id: str = Field(description="会话 ID")
    deleted: bool = Field(description="是否删除成功")


class SessionMessageItem(BaseModel):
    """会话历史消息项。"""

    role: str = Field(description="消息角色")
    content: str = Field(description="消息内容")
    run_id: str | None = Field(default=None, description="任务运行 ID")
    attachments: list[ChatAttachment] = Field(default_factory=list, description="该条消息关联附件")
    generated_files: list[dict] = Field(default_factory=list, description="该条消息关联文件")
    created_at: datetime | None = Field(default=None, description="创建时间")


class SessionMessageListResponse(BaseModel):
    """会话历史消息响应。"""

    session_id: str = Field(description="会话 ID")
    user_id: int = Field(description="用户 ID")
    total: int = Field(description="返回消息条数")
    messages: list[SessionMessageItem] = Field(default_factory=list, description="历史消息列表")
    latest_plan: dict[str, Any] | None = Field(
        default=None,
        description="该 session 最新 run 的任务进度快照（来自 Mongo，不含工具调用明细）",
    )
    task_plans: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description="该 session 内已出现过的 run_id -> 任务进度快照映射",
    )


def _is_lost_connection(exc: OperationalError) -> bool:
    text = str(exc).lower()
    return (
        "lost connection" in text
        or "(2013" in text
        or "(2006" in text
        or "server has gone away" in text
    )


def _db_retry_sleep(attempt: int) -> None:
    """断连重试前短暂退避，给连接恢复留出时间窗口。"""
    time.sleep(0.2 * (attempt + 1))


@router.get("/messages/sessions", response_model=SessionTaskListResponse)
def get_user_sessions(
    user_id: int | None = Query(default=None, description="用户 ID（long，已废弃，优先使用登录态）"),
    current_user=Depends(get_current_user_from_request),
    limit: int = Query(50, ge=1, le=200, description="返回条数上限"),
) -> SessionTaskListResponse:
    """按用户查询会话任务总数与列表。"""
    current_user_id = int(current_user.id)
    rows = []
    total = 0
    for attempt in range(3):
        try:
            rows = list_user_sessions(user_id=current_user_id, limit=limit)
            total = count_user_sessions(user_id=current_user_id)
            break
        except OperationalError as exc:
            if attempt < 2 and _is_lost_connection(exc):
                # 连接池内可能残留失效连接，先释放再重试。
                try:
                    dispose_engine()
                except Exception:
                    pass
                _db_retry_sleep(attempt)
                logger.warning(
                    "get_user_sessions db lost connection, retry: user_id=%s attempt=%s err=%s",
                    current_user_id,
                    attempt + 1,
                    exc,
                )
                continue
            logger.warning(
                "get_user_sessions db unavailable: user_id=%s err=%s",
                current_user_id,
                exc,
            )
            rows = []
            total = 0
            break

    sessions = [
        SessionTaskItem(
            session_id=row.session_id,
            title=(row.title or "").strip() or f"任务 {row.session_id[:8]}",
            last_domain=row.last_domain,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
        for row in rows
    ]
    return SessionTaskListResponse(user_id=current_user_id, total=total, sessions=sessions)


@router.delete("/messages/sessions/{session_id}", response_model=DeleteSessionResponse)
def delete_session(
    session_id: str,
    user_id: int | None = Query(default=None, description="用户 ID（long，已废弃，优先使用登录态）"),
    current_user=Depends(get_current_user_from_request),
) -> DeleteSessionResponse:
    """删除指定会话任务。"""
    current_user_id = int(current_user.id)
    deleted = False
    for attempt in range(3):
        try:
            deleted = soft_delete_session(session_id=session_id, user_id=current_user_id)
            break
        except OperationalError as exc:
            if attempt < 2 and _is_lost_connection(exc):
                # 连接池内可能残留失效连接，先释放再重试。
                try:
                    dispose_engine()
                except Exception:
                    pass
                _db_retry_sleep(attempt)
                logger.warning(
                    "delete_session db lost connection, retry: session_id=%s user_id=%s attempt=%s err=%s",
                    session_id,
                    current_user_id,
                    attempt + 1,
                    exc,
                )
                continue
            logger.warning(
                "delete_session db unavailable: session_id=%s user_id=%s err=%s",
                session_id,
                current_user_id,
                exc,
            )
            deleted = False
            break
    return DeleteSessionResponse(session_id=session_id, deleted=deleted)


@router.get(
    "/messages/sessions/{session_id}/messages",
    response_model=SessionMessageListResponse,
)
def get_session_messages(
    session_id: str,
    user_id: int | None = Query(default=None, description="用户 ID（long，已废弃，优先使用登录态）"),
    current_user=Depends(get_current_user_from_request),
    limit: int = Query(200, ge=1, le=1000, description="返回消息条数上限"),
) -> SessionMessageListResponse:
    """按会话读取历史消息（用于前端点击任务时回显对话）。"""
    current_user_id = int(current_user.id)
    rows = []
    authorized = False
    for attempt in range(3):
        try:
            session_row = get_session_by_id(session_id=session_id)
            if (
                session_row is not None
                and str(session_row.user_id) == str(current_user_id)
                and int(session_row.status) == 1
            ):
                authorized = True
                rows = list_chat_messages_by_session(
                    session_id=session_id,
                    limit=limit,
                )
            else:
                authorized = False
                rows = []
            break
        except OperationalError as exc:
            if attempt < 2 and _is_lost_connection(exc):
                try:
                    dispose_engine()
                except Exception:
                    pass
                _db_retry_sleep(attempt)
                logger.warning(
                    "get_session_messages db lost connection, retry: session_id=%s user_id=%s attempt=%s err=%s",
                    session_id,
                    current_user_id,
                    attempt + 1,
                    exc,
                )
                continue
            logger.warning(
                "get_session_messages db unavailable: session_id=%s user_id=%s err=%s",
                session_id,
                current_user_id,
                exc,
            )
            authorized = False
            rows = []
            break

    if not authorized:
        return SessionMessageListResponse(
            session_id=session_id,
            user_id=current_user_id,
            total=0,
            messages=[],
            latest_plan=None,
            task_plans={},
        )

    messages: list[SessionMessageItem] = []
    # 仅为历史消息里真实出现过的 run_id 回填计划，避免无界扫描整个 session。
    run_ids_in_messages: list[str] = []
    for row in rows:
        content = str(getattr(row, "content", "") or "").strip()
        raw_extra = getattr(row, "extra_info", None)
        extra = raw_extra if isinstance(raw_extra, dict) else {}
        attachments = extra.get("attachments")
        generated_files = extra.get("generated_files")
        has_attachments = isinstance(attachments, list) and bool(attachments)
        if not content and not has_attachments:
            continue
        messages.append(
            SessionMessageItem(
                role=str(getattr(row, "role", "") or ""),
                content=content,
                run_id=(
                    str(getattr(row, "task_id", "") or "").strip()
                    or str(extra.get("run_id") or "").strip()
                    or None
                ),
                attachments=attachments if isinstance(attachments, list) else [],
                generated_files=generated_files if isinstance(generated_files, list) else [],
                created_at=getattr(row, "created_at", None),
            )
        )
        run_id = str(getattr(row, "task_id", "") or "").strip() or str(extra.get("run_id") or "").strip()
        if run_id and run_id not in run_ids_in_messages:
            run_ids_in_messages.append(run_id)
    latest_plan = get_latest_task_plan_by_session(session_id)
    task_plans: dict[str, dict[str, Any]] = {}
    for run_id in run_ids_in_messages:
        snapshot = get_task_plan_by_session_task(session_id, run_id)
        if isinstance(snapshot, dict) and snapshot:
            task_plans[run_id] = snapshot
    return SessionMessageListResponse(
        session_id=session_id,
        user_id=current_user_id,
        total=len(messages),
        messages=messages,
        latest_plan=latest_plan,
        task_plans=task_plans,
    )
