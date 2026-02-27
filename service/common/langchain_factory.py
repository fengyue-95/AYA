"""LangChain LLM/Embeddings 构建器（基于环境变量）。

说明：
- 统一构建 ChatOpenAI 兼容模型（OpenAI/DeepSeek/Qwen 等）
- 自动注入 Langfuse 回调与 session_id
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Any, Tuple

# 兼容补丁：部分 langchain_openai 版本依赖 ContextOverflowError，
# 旧版 langchain_core 不包含该异常定义，导致 import 失败。
try:  # pragma: no cover - 环境兼容补丁
    import langchain_core.exceptions as _lc_exc

    if not hasattr(_lc_exc, "ContextOverflowError"):
        class ContextOverflowError(Exception):
            """兼容占位异常（用于旧版 langchain_core）。"""

        _lc_exc.ContextOverflowError = ContextOverflowError  # type: ignore[attr-defined]
except Exception:
    # 兜底：若 langchain_core 不可用，延迟到真实调用时报错
    pass

from langchain_openai import ChatOpenAI
from langchain_openai import OpenAIEmbeddings

from langchain_community.embeddings import OllamaEmbeddings

from service.common.langfuse_integration import get_langchain_callback


def build_default_chat_llm(
    session_id: str | None = None,
    callbacks: list[Any] | None = None,
) -> ChatOpenAI | None:
    """零参数默认 LLM 构建入口。

    统一约定：
    - CHAT_PROVIDER 默认 deepseek
    - deepseek 模型优先 DEEPSEEK_CHAT_MODEL，再回退 DEEPSEEK_MODEL/deepseek-chat
    - openai 模型优先 CHAT_MODEL，再回退 OPENAI_MODEL/gpt-4o
    - 温度来自 CHAT_TEMPERATURE（默认 0.2）
    - 最大输出来自 CHAT_MAX_TOKENS（未配置则不限制）
    """
    provider = os.getenv("CHAT_PROVIDER", "deepseek").strip().lower()
    if provider == "deepseek":
        api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        base_url = os.getenv("DEEPSEEK_BASE_URL", "").strip() or None
        model = os.getenv("DEEPSEEK_CHAT_MODEL", "deepseek-chat").strip() or os.getenv(
            "DEEPSEEK_MODEL", "deepseek-chat"
        )
    else:
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
        model = os.getenv("CHAT_MODEL", "").strip() or os.getenv(
            "OPENAI_MODEL", "gpt-4o"
        )
    if not api_key:
        return None

    temperature_raw = os.getenv("CHAT_TEMPERATURE", "").strip()
    try:
        temperature = float(temperature_raw) if temperature_raw else 0.2
    except Exception:
        temperature = 0.2

    max_tokens_raw = os.getenv("CHAT_MAX_TOKENS", "").strip()
    try:
        max_tokens = int(max_tokens_raw) if max_tokens_raw else None
    except Exception:
        max_tokens = None

    return build_chat_llm(
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=temperature,
        max_tokens=max_tokens,
        session_id=session_id,
        callbacks=callbacks,
    )


def build_chat_llm(
    *,
    model: str,
    api_key: str,
    base_url: str | None,
    temperature: float,
    max_tokens: int | None,
    session_id: str | None = None,
    callbacks: list[Any] | None = None,
) -> ChatOpenAI | None:
    """构建 ChatOpenAI 模型实例。

    - 未配置 api_key 时返回 None
    - max_tokens 映射到 max_completion_tokens
    """
    if not api_key:
        return None

    if callbacks is None:
        callbacks = []
        callback = get_langchain_callback(session_id)
        if callback is not None:
            callbacks.append(callback)

    kwargs: dict[str, Any] = {
        "model": model,
        "api_key": api_key,
        "temperature": temperature,
    }
    if base_url:
        kwargs["base_url"] = base_url
    if max_tokens is not None:
        kwargs["max_completion_tokens"] = max_tokens
    if callbacks:
        kwargs["callbacks"] = callbacks
    if session_id:
        # Langfuse v3 需要 metadata.langfuse_session_id 才会落到顶层 session_id
        # 同时保留 session_id 作为业务侧调试字段。
        kwargs["metadata"] = {"langfuse_session_id": session_id, "session_id": session_id}

    return ChatOpenAI(**kwargs)


def resolve_chat_provider_config(
    *,
    provider: str,
    default_model: str,
    api_key_env: str,
    base_url_env: str,
    model_env: str,
) -> tuple[str, str, str | None]:
    """根据 provider + 环境变量解析 (api_key, model, base_url)。"""
    api_key = os.getenv(api_key_env, "").strip()
    base_url = os.getenv(base_url_env, "").strip() or None
    model = os.getenv(model_env, "").strip() or default_model
    return api_key, model, base_url


@lru_cache(maxsize=4)
def _build_openai_embeddings(
    api_key: str,
    base_url: str | None,
    model: str,
) -> OpenAIEmbeddings:
    """构建并缓存 OpenAI Embeddings 客户端。"""
    return OpenAIEmbeddings(
        api_key=api_key,
        base_url=base_url,
        model=model,
    )


@lru_cache(maxsize=4)
def _build_ollama_embeddings(
    base_url: str,
    model: str,
) -> OllamaEmbeddings:
    """构建并缓存 Ollama Embeddings 客户端。"""
    return OllamaEmbeddings(
        base_url=base_url,
        model=model,
    )


def build_embeddings_from_env() -> Tuple[Any, str, str]:
    """根据环境变量构建 LangChain Embeddings 实例。

    返回：(embeddings, provider, model)
    """
    provider = os.getenv("CHAT_EMBEDDING_PROVIDER", "").strip().lower()

    ollama_url = os.getenv("OLLAMA_EMBED_BASE_URL", "").strip()
    ollama_model = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text:latest").strip()

    openai_base_url = os.getenv("EMBEDDING_BASE_URL", "").strip() or None
    if not openai_base_url:
        openai_base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
    openai_api_key = os.getenv("EMBEDDING_API_KEY", "").strip()
    if not openai_api_key:
        openai_api_key = os.getenv("OPENAI_API_KEY", "").strip()
    openai_model = os.getenv("EMBEDDING_MODEL", "").strip()
    if not openai_model:
        openai_model = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small").strip()

    if provider == "ollama" or (not provider and ollama_url):
        if not ollama_url:
            raise RuntimeError("OLLAMA_EMBED_BASE_URL 未配置")
        embeddings = _build_ollama_embeddings(ollama_url, ollama_model)
        return embeddings, "ollama", ollama_model

    if provider == "openai" or not provider:
        if not openai_api_key:
            raise RuntimeError("OPENAI_API_KEY/EMBEDDING_API_KEY 未配置")
        embeddings = _build_openai_embeddings(openai_api_key, openai_base_url, openai_model)
        return embeddings, "openai", openai_model

    raise RuntimeError(f"未知 embedding provider: {provider}")


def reset_embeddings_cache() -> None:
    """清理 Embeddings 缓存（测试场景使用）。"""
    _build_openai_embeddings.cache_clear()
    _build_ollama_embeddings.cache_clear()
