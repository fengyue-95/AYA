"""聊天链路上下文实体。

用于封装 handle_chat 产生的大量中间结果，避免函数返回值过长。
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class DecisionMeta(BaseModel):
    """路由与检索决策元数据。"""

    domain_id: str = Field(description="最终命中的领域 ID")
    s_inertia: float | None = Field(description="语义惯性分值")
    s_offset: float | None = Field(description="语义偏移分值")
    route_type: str = Field(description="路由类型（GLOBAL_CACHE/SESSION_CACHE/LLM_ARBITER/NO_CACHE）")
    reason: str = Field(description="路由原因标识")
    domain_hint: str = Field(description="领域关键词提示")
    standalone_query: str = Field(description="查询压缩后的独立检索语句")
    hit_count: int = Field(description="召回的知识片段数量")
    max_score: float | None = Field(description="召回结果的最高相似度得分")
    doc_ids: list[str] = Field(description="召回关联的文档 ID 列表")


class ChatContext(BaseModel):
    """聊天链路上下文。"""

    domain_id: str = Field(description="命中的领域 ID")
    system_prompt: str = Field(description="组装后的 system prompt")
    user_prompt: str = Field(description="拼接后的用户 prompt")
    tools: list[str] = Field(description="可用工具列表")
    mcp_servers: list[str] = Field(description="可用MCP服务列表")
    current_vector: list[float] = Field(description="当前输入的向量表示")
    s_inertia: float | None = Field(description="语义拉力惯性分值")
    s_offset: float | None = Field(description="语义拉力偏移分值")
    rewrite_strategy: str = Field(description="查询重写策略（none/keyword/llm）")
    standalone_query: str = Field(description="查询压缩后的独立检索语句")
    rag_docs: list[dict] = Field(description="领域知识结构化引用（TopK）")
    memory_docs: list[dict] = Field(description="长期记忆结构化引用（TopK）")
    domain_hint: str = Field(description="领域关键词提示")
    assistant_reply: str = Field(description="LLM 最终回答")
    decision_meta: DecisionMeta = Field(description="决策元数据对象")


class ChatHandleResult(BaseModel):
    """handle_chat 返回实体（基础字段 + 上下文）。"""

    session_id: str = Field(description="会话 ID（UUID 字符串）")
    user_id: int = Field(description="用户 ID（long）")
    message_count: int = Field(description="本次请求对话条数")
    context: ChatContext = Field(description="聊天链路上下文")
