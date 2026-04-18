"""向量存储服务（Qdrant 封装）。

主要调用入口：
1) service/chat/handlers/chat_domain_router.py
   - search_global_domain_match：语义路由阶段查全局 top1 域
2) service/chat/rag_pipeline.py
   - search_domain_knowledge_docs：查领域知识
   - search_user_memory_docs：查用户长期记忆
3) service/chat/chat.py
   - upsert_user_memory_doc：写入 assistant 长期记忆

涉及集合与过滤字段（由环境变量控制）：
- 全局匹配集合: QDRANT_COLLECTION（默认通过调用方传 "domain"）
- 领域知识集合: QDRANT_DOMAIN_COLLECTION（默认 domain_knowledge）
- 长期记忆集合: QDRANT_MEMORY_COLLECTION（默认 memory）
- 常用 payload 字段:
  domain_id(QDRANT_DOMAIN_FIELD), user_id(QDRANT_USER_FIELD), text/source/title/created_at
"""
from __future__ import annotations

from typing import Any, Sequence

from backend.algorithm.semantic_pull_router import VectorMatch
from backend.service.common.vector_search import (
    search_domain_knowledge,
    search_global_match,
    search_user_memory,
    upsert_user_memory,
)


def search_global_domain_match(vector: Sequence[float]) -> VectorMatch | None:
    """查询全局语义最相似域（Top1）。

    调用入口：
    - service/chat/handlers/chat_domain_router.py::resolve_domain_for_chat

    读取数据：
    - Qdrant 全局集合（QDRANT_COLLECTION）
    - 返回: score + domain_id（用于计算 s_offset / 路由决策）
    """
    return search_global_match(vector, "domain")


def search_domain_knowledge_docs(
    vector: Sequence[float],
    domain_id: str,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """查询领域知识文档。

    调用入口：
    - service/chat/rag_pipeline.py::retrieve_rag_context

    读取数据：
    - collection: QDRANT_DOMAIN_COLLECTION
    - filter: domain_id
    - 返回: [{score, payload}]
    """
    return search_domain_knowledge(vector, domain_id, limit=limit)


def search_user_memory_docs(
    vector: Sequence[float],
    domain_id: str,
    user_id: int,
    limit: int = 2,
) -> list[dict[str, Any]]:
    """查询用户长期记忆文档。

    调用入口：
    - service/chat/rag_pipeline.py::retrieve_rag_context

    读取数据：
    - collection: QDRANT_MEMORY_COLLECTION
    - filter: domain_id + user_id
    - 返回: [{score, payload}]
    """
    return search_user_memory(vector, domain_id, user_id, limit=limit)


def upsert_user_memory_doc(
    *,
    vector: Sequence[float],
    domain_id: str,
    user_id: int,
    payload: dict[str, Any] | None = None,
    point_id: str | None = None,
) -> None:
    """写入一条用户长期记忆向量点。

    调用入口：
    - service/chat/chat.py::_persist_assistant_reply

    写入数据：
    - collection: QDRANT_MEMORY_COLLECTION
    - payload 补齐字段: domain_id, user_id（由底层 upsert_user_memory 注入）
    - 常见 payload:
      text, role, session_id, source, created_at
    """
    upsert_user_memory(
        vector=vector,
        domain_id=domain_id,
        user_id=user_id,
        payload=payload,
        point_id=point_id,
    )
