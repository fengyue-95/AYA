"""Shared chat message schemas."""
from __future__ import annotations

from pydantic import BaseModel, Field


class ChatAttachment(BaseModel):
    """Chat attachment metadata."""

    attachment_id: str = Field(default="", description="附件 ID")
    session_id: str = Field(default="", description="会话 ID")
    name: str = Field(default="", description="文件名")
    mime_type: str = Field(default="", description="文件 MIME")
    size: int = Field(default=0, description="文件大小（字节）")
    kind: str = Field(default="", description="附件类型(image/document)")
    relative_path: str = Field(default="", description="会话目录下相对路径")
    download_url: str = Field(default="", description="下载地址")
    source: str | None = Field(default=None, description="附件来源（picker/paste）")
    extraction_status: str | None = Field(
        default=None,
        description="文档解析支持状态（supported/unsupported）",
    )


class ChatMessagePart(BaseModel):
    """Structured chat message part."""

    type: str = Field(description="片段类型（text/image_attachment/document_attachment）")
    text: str | None = Field(default=None, description="文本内容")
    attachment_id: str | None = Field(default=None, description="关联附件 ID")
    name: str | None = Field(default=None, description="附件名（可选）")
    mime_type: str | None = Field(default=None, description="附件 MIME（可选）")
    kind: str | None = Field(default=None, description="附件种类（可选）")


class ChatMessage(BaseModel):
    """Chat message payload shared by HTTP/WS APIs."""

    role: str = Field(description="消息角色，例如 system/user/assistant/think")
    content: str = Field(default="", description="消息文本内容")
    parts: list[ChatMessagePart] = Field(default_factory=list, description="结构化消息片段")
    attachments: list[ChatAttachment] = Field(default_factory=list, description="附件列表")
