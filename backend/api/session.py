"""任务相关 API。"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from backend.api.auth_deps import get_current_user_from_request

router = APIRouter()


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
def create_session(
    payload: CreateSessionRequest,
    current_user=Depends(get_current_user_from_request),
) -> CreateSessionResponse:
    """创建一个新的会话，仅返回 UUID（不写数据库）。

    说明：
    - chat_sessions 的落库时机延后到“首条用户消息发送”时；
    - 由 handle_chat -> ChatSessionsDAO.ensure_session 负责按需创建。
    """
    session_id = str(uuid.uuid4())
    return CreateSessionResponse(session_id=session_id, user_id=int(current_user.id))
