"""Langfuse 统一接入封装（可选启用）。

说明：
- 当环境变量缺失或依赖未安装时，自动降级为无追踪模式
- 仅提供最小化封装，避免在业务代码中散落 try/except
"""
from __future__ import annotations

import os
from typing import Any, Dict


def _clean_env(value: str | None) -> str:
    """规范化环境变量文本（去空白/包裹引号）。"""
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        text = text[1:-1].strip()
    return text


def _langfuse_public_key() -> str:
    return _clean_env(os.getenv("LANGFUSE_PUBLIC_KEY"))


def _langfuse_secret_key() -> str:
    return _clean_env(os.getenv("LANGFUSE_SECRET_KEY"))


def _langfuse_host() -> str:
    # 兼容 LANGFUSE_BASE_URL / LANGFUSE_HOST 两种命名
    return _clean_env(os.getenv("LANGFUSE_BASE_URL")) or _clean_env(os.getenv("LANGFUSE_HOST"))


def _is_truthy(raw: str | None, default: bool = True) -> bool:
    text = _clean_env(raw).lower()
    if not text:
        return default
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


def _langfuse_enabled() -> bool:
    """判断 Langfuse 是否启用（开关 + 密钥）。"""
    if not _is_truthy(os.getenv("LANGFUSE_ENABLED"), default=True):
        return False
    return bool(_langfuse_public_key() and _langfuse_secret_key())


_LANGFUSE_CLIENT: Any | None = None


def _get_langfuse_client() -> Any | None:
    """获取 Langfuse 客户端（惰性初始化）。"""
    global _LANGFUSE_CLIENT
    if _LANGFUSE_CLIENT is not None:
        return _LANGFUSE_CLIENT
    if not _langfuse_enabled():
        return None
    try:
        from langfuse import Langfuse  # type: ignore

        _LANGFUSE_CLIENT = Langfuse(
            public_key=_langfuse_public_key(),
            secret_key=_langfuse_secret_key(),
            host=_langfuse_host(),
        )
        return _LANGFUSE_CLIENT
    except Exception:
        return None


def get_openai_client_class() -> type:
    """获取 OpenAI Client 类（优先 Langfuse 包装，失败则回退原生）。"""
    # 未启用 Langfuse，直接使用原生 OpenAI
    if not _langfuse_enabled():
        from openai import OpenAI  # pylint: disable=import-outside-toplevel

        return OpenAI

    # 尝试使用 Langfuse 的 OpenAI wrapper
    try:
        from langfuse.openai import (  # type: ignore
            OpenAI as LangfuseOpenAI,
        )

        return LangfuseOpenAI
    except Exception:
        from openai import OpenAI  # pylint: disable=import-outside-toplevel

        return OpenAI


def get_langchain_callback(
    session_id: str | None = None,
    user_id: str | int | None = None,
) -> Any | None:
    """获取 Langfuse LangChain 回调（用于 ChatOpenAI 等组件）。"""
    if not _langfuse_enabled():
        return None

    try:
        from langfuse.langchain import CallbackHandler  # type: ignore
        import inspect

        # 优先向回调注入 session_id/user_id（若 SDK 支持）
        kwargs = {}
        try:
            signature = inspect.signature(CallbackHandler)
            if session_id and "session_id" in signature.parameters:
                kwargs["session_id"] = session_id
            if user_id is not None and "user_id" in signature.parameters:
                kwargs["user_id"] = str(user_id).strip()
        except Exception:
            # 解析失败时保持空参数
            pass
        handler = CallbackHandler(**kwargs)
        # 兜底：若回调实例暴露 session_id 属性，则显式赋值
        if session_id and hasattr(handler, "session_id"):
            try:
                setattr(handler, "session_id", session_id)
            except Exception:
                pass
        # 兜底：若回调实例暴露 user_id 属性，则显式赋值
        if user_id is not None and hasattr(handler, "user_id"):
            try:
                setattr(handler, "user_id", str(user_id).strip())
            except Exception:
                pass
        return handler
    except Exception:
        return None


def build_langfuse_kwargs(
    *,
    session_id: str | None = None,
    user_id: str | int | None = None,
    name: str | None = None,
    extra_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """为 Langfuse OpenAI wrapper 构建额外参数。

    注意：
    - 当前项目使用的 `langfuse.openai` 会消费 `metadata/name`，但不会安全消费
      `session_id/user_id` 作为顶层 OpenAI kwargs，因此这里统一写入 metadata。
    - 仅在 Langfuse OpenAI wrapper 可用时返回参数，避免把 metadata 透传给模型后端。
    """
    if not _langfuse_enabled():
        return {}
    try:
        import langfuse.openai  # type: ignore  # noqa: F401
    except Exception:
        return {}

    payload: dict[str, Any] = {}
    metadata = build_langchain_session_metadata(session_id, user_id=user_id)
    if isinstance(extra_metadata, dict) and extra_metadata:
        metadata.update(extra_metadata)
    if metadata:
        payload["metadata"] = metadata
    normalized_name = str(name or "").strip()
    if normalized_name:
        payload["name"] = normalized_name
    return payload


def build_langchain_session_metadata(
    session_id: str | None,
    user_id: str | int | None = None,
) -> dict[str, str]:
    """构建 LangChain/Langfuse 通用会话元数据。"""
    metadata: dict[str, str] = {}
    sid = str(session_id or "").strip()
    if sid:
        # Langfuse v3: langfuse_session_id 会映射为顶层 session_id
        # 同时保留 session_id 便于业务日志侧排查。
        metadata["langfuse_session_id"] = sid
        metadata["session_id"] = sid

    uid = str(user_id or "").strip()
    if uid:
        # Langfuse v3: langfuse_user_id 会映射为顶层 user_id
        # 同时保留 user_id 便于业务日志侧排查。
        metadata["langfuse_user_id"] = uid
        metadata["user_id"] = uid
    return metadata


def build_langchain_invoke_config(
    *,
    session_id: str | None = None,
    user_id: str | int | None = None,
    callbacks: list[Any] | None = None,
    extra_metadata: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """构建 LangChain invoke config（callbacks + metadata）。"""
    config: dict[str, Any] = {}
    if callbacks:
        config["callbacks"] = callbacks
    metadata = build_langchain_session_metadata(session_id, user_id=user_id)
    if isinstance(extra_metadata, dict) and extra_metadata:
        metadata.update(extra_metadata)
    if metadata:
        config["metadata"] = metadata
    return config or None


def log_tool_call(
    *,
    session_id: str | None,
    tool_name: str,
    tool_source: str,
    tool_server_id: str | None,
    tool_args: Dict[str, Any],
    tool_result: Any,
    error: str | None = None,
) -> None:
    """记录工具调用到 Langfuse（失败静默）。"""
    if not session_id:
        return
    client = _get_langfuse_client()
    if client is None:
        return

    metadata = {
        "tool_name": tool_name,
        "tool_source": tool_source,
        "tool_server_id": tool_server_id,
    }
    if error:
        metadata["error"] = error

    try:
        trace = client.trace(
            name="tool_call",
            session_id=session_id,
            input=tool_args,
            output=tool_result,
            metadata=metadata,
        )
        # 如果 SDK 支持 event/span，则做一次补充埋点
        if hasattr(trace, "event"):
            trace.event(
                name="tool_call",
                input=tool_args,
                output=tool_result,
                metadata=metadata,
            )
    except Exception:
        # 失败不影响主流程
        return


def log_embedding_call(
    *,
    session_id: str | None,
    provider: str,
    model: str,
    input_text: str,
    vector_dim: int | None,
    error: str | None = None,
) -> None:
    """记录 embedding 调用到 Langfuse（失败静默）。"""
    if not session_id:
        return
    client = _get_langfuse_client()
    if client is None:
        return

    metadata = {
        "provider": provider,
        "model": model,
        "vector_dim": vector_dim,
    }
    if error:
        metadata["error"] = error

    try:
        trace = client.trace(
            name="embedding_call",
            session_id=session_id,
            input={"text": input_text},
            output={"vector_dim": vector_dim},
            metadata=metadata,
        )
        if hasattr(trace, "event"):
            trace.event(
                name="embedding_call",
                input={"text": input_text},
                output={"vector_dim": vector_dim},
                metadata=metadata,
            )
    except Exception:
        return
