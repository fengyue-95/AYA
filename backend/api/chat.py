"""聊天相关 API。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.api.auth_deps import get_current_user_from_request
from backend.api.entity.chat_context import ChatContext
from backend.api.entity.chat_message import ChatMessage
from backend.service.chat.chat import SessionBusyError, handle_chat

router = APIRouter()


class ChatRequest(BaseModel):
    """聊天请求。"""

    model_config = ConfigDict(populate_by_name=True)

    user_id: int = Field(
        default=19950617,
        description="用户ID（long）。",
    )
    session_id: str = Field(description="会话 ID（UUID 字符串）")
    force_new_intent: bool = Field(
        default=False,
        description="若为 true，则本轮强制视为新提问，不与上一任务补充合并",
    )
    use_manus: bool | None = Field(
        default=None,
        description="是否强制使用 Manus 编排：true=强制编排，false=强制简单 LLM，null=按服务端默认配置",
    )
    messages: list[ChatMessage] = Field(
        alias="dialogue",
        description="对话列表（role/content）",
    )


class ChatResponse(BaseModel):
    """聊天响应。"""

    session_id: str = Field(description="会话 ID（UUID 字符串）")
    user_id: int = Field(description="用户 ID（long）")
    message_count: int = Field(description="本次请求对话条数")
    context: ChatContext = Field(description="聊天链路上下文（封装字段）")


@router.post("/chat", response_model=ChatResponse)
def chat(payload: ChatRequest, current_user=Depends(get_current_user_from_request)) -> ChatResponse:
    """接收聊天请求。"""
    try:
        result = handle_chat(
            int(current_user.id),
            payload.session_id,
            payload.messages,
            force_manus=payload.use_manus,
            force_new_intent=payload.force_new_intent,
        )
    except SessionBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return ChatResponse(
        session_id=result.session_id,
        user_id=result.user_id,
        message_count=result.message_count,
        context=result.context,
    )
