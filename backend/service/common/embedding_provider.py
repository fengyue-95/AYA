"""Embedding 提供方封装（LangChain Embeddings，仅 Ollama）。

异常由调用方处理（通常回退到 hashing embedding）。
"""
from __future__ import annotations

import logging
from typing import List

from backend.service.common.langchain_factory import build_embeddings_from_env
from backend.service.common.langfuse_integration import log_embedding_call

logger = logging.getLogger(__name__)


def get_embedding(text: str, session_id: str | None = None) -> List[float]:
    """获取输入文本的 embedding 向量（LangChain Embeddings）。"""
    embeddings, provider, model = build_embeddings_from_env()
    try:
        vector = embeddings.embed_query(text)
        log_embedding_call(
            session_id=session_id,
            provider=provider,
            model=model,
            input_text=text,
            vector_dim=len(vector),
        )
        return vector
    except Exception as exc:
        log_embedding_call(
            session_id=session_id,
            provider=provider,
            model=model,
            input_text=text,
            vector_dim=None,
            error=str(exc),
        )
        logger.warning("embedding failed: provider=%s model=%s err=%s", provider, model, exc)
        raise
