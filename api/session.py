"""任务相关 API。"""
from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field

from dao.chat_dao import ChatSessionsDAO
from dao.db import session_scope

router = APIRouter()
logger = logging.getLogger(__name__)


class CreateSessionRequest(BaseModel):
    """新建会话请求。"""

    user_id: int = Field(
        default=19950617,
        description="用户 ID，后端默认 19950617（long）。",
    )


class CreateSessionResponse(BaseModel):
    """新建会话响应。"""

    session_id: str = Field(description="会话 ID（UUID 字符串）")
    user_id: int = Field(description="用户 ID（long）")


@router.post("/sessions", response_model=CreateSessionResponse)
def create_session(payload: CreateSessionRequest) -> CreateSessionResponse:
    """创建一个新的会话，返回 UUID。"""
    session_id = str(uuid.uuid4())
    try:
        with session_scope() as session:
            ChatSessionsDAO.create(
                session=session,
                session_id=session_id,
                user_id=str(payload.user_id),
                title="新任务",
                app_id="default",
            )
    except Exception as exc:
        # 兜底：即使 DB 写入失败也先返回 session_id，不阻塞前端会话创建
        logger.warning("create chat session persisted failed: %s", exc)
    return CreateSessionResponse(session_id=session_id, user_id=payload.user_id)
