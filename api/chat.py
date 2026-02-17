"""聊天相关 API。"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from service.chat.chat import handle_chat

router = APIRouter()


class ChatMessage(BaseModel):
    """对话消息。"""

    role: str = Field(description="消息角色，例如 system/user/assistant/think")
    content: str = Field(description="消息内容")


class ChatRequest(BaseModel):
    """聊天请求。"""

    model_config = ConfigDict(populate_by_name=True)

    user_id: int = Field(
        default=19950617,
        description="用户ID（long）。",
    )
    session_id: str = Field(description="会话 ID（UUID 字符串）")
    messages: list[ChatMessage] = Field(
        alias="dialogue",
        description="对话列表（role/content）",
    )


class ChatResponse(BaseModel):
    """聊天响应。"""

    session_id: str = Field(description="会话 ID（UUID 字符串）")
    user_id: int = Field(description="用户 ID（long）")
    message_count: int = Field(description="本次请求对话条数")
    domain_id: str = Field(description="命中的领域 ID")
    system_prompt: str = Field(description="组装后的 system prompt")
    tools: list[str] = Field(description="可用工具列表")
    mcp_servers: list[str] = Field(description="可用MCP服务列表")


@router.post("/chat", response_model=ChatResponse)
def chat(payload: ChatRequest) -> ChatResponse:
    """接收聊天请求。"""
    session_id, user_id, message_count, domain_id, system_prompt, tools, mcp_servers = handle_chat(
        payload.user_id,
        payload.session_id,
        payload.messages,
    )

    return ChatResponse(
        session_id=session_id,
        user_id=user_id,
        message_count=message_count,
        domain_id=domain_id,
        system_prompt=system_prompt,
        tools=tools,
        mcp_servers=mcp_servers,
    )
