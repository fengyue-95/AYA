"""会话任务管理 API。"""
from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError

from dao.chat_dao import ChatSessionsDAO
from dao.db import dispose_engine, session_scope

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


def _is_lost_connection(exc: OperationalError) -> bool:
    text = str(exc).lower()
    return (
        "lost connection" in text
        or "(2013" in text
        or "(2006" in text
        or "server has gone away" in text
    )


@router.get("/messages/sessions", response_model=SessionTaskListResponse)
def get_user_sessions(
    user_id: int = Query(..., description="用户 ID（long）"),
    limit: int = Query(50, ge=1, le=200, description="返回条数上限"),
) -> SessionTaskListResponse:
    """按用户查询会话任务总数与列表。"""
    rows = []
    total = 0
    for attempt in range(2):
        try:
            with session_scope() as session:
                rows = ChatSessionsDAO.list_by_user(
                    session=session,
                    user_id=str(user_id),
                    limit=limit,
                )
                total = ChatSessionsDAO.count_by_user(session=session, user_id=str(user_id))
            break
        except OperationalError as exc:
            if attempt == 0 and _is_lost_connection(exc):
                # 连接池内可能残留失效连接，先释放再重试。
                try:
                    dispose_engine()
                except Exception:
                    pass
                logger.warning(
                    "get_user_sessions db lost connection, retry once: user_id=%s err=%s",
                    user_id,
                    exc,
                )
                continue
            logger.warning(
                "get_user_sessions db unavailable: user_id=%s err=%s",
                user_id,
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
    return SessionTaskListResponse(user_id=user_id, total=total, sessions=sessions)


@router.delete("/messages/sessions/{session_id}", response_model=DeleteSessionResponse)
def delete_session(
    session_id: str,
    user_id: int = Query(..., description="用户 ID（long）"),
) -> DeleteSessionResponse:
    """删除指定会话任务。"""
    deleted = False
    for attempt in range(2):
        try:
            with session_scope() as session:
                deleted = ChatSessionsDAO.soft_delete_by_session_id(
                    session=session,
                    session_id=session_id,
                    user_id=str(user_id),
                )
            break
        except OperationalError as exc:
            if attempt == 0 and _is_lost_connection(exc):
                # 连接池内可能残留失效连接，先释放再重试。
                try:
                    dispose_engine()
                except Exception:
                    pass
                logger.warning(
                    "delete_session db lost connection, retry once: session_id=%s user_id=%s err=%s",
                    session_id,
                    user_id,
                    exc,
                )
                continue
            logger.warning(
                "delete_session db unavailable: session_id=%s user_id=%s err=%s",
                session_id,
                user_id,
                exc,
            )
            deleted = False
            break
    return DeleteSessionResponse(session_id=session_id, deleted=deleted)
