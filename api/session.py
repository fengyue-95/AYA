"""任务相关 API。"""
from __future__ import annotations

import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field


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
def create_session(payload: CreateSessionRequest) -> CreateSessionResponse:
    """创建一个新的会话，返回 UUID。"""
    session_id = str(uuid.uuid4())
    return CreateSessionResponse(session_id=session_id, user_id=payload.user_id)
