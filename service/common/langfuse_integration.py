"""Langfuse 统一接入封装（可选启用）。

说明：
- 当环境变量缺失或依赖未安装时，自动降级为无追踪模式
- 仅提供最小化封装，避免在业务代码中散落 try/except
"""
from __future__ import annotations

import os
from typing import Any


def _langfuse_enabled() -> bool:
    """判断 Langfuse 是否启用（以密钥是否存在为准）。"""
    return bool(
        os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")
    )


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


def get_langchain_callback() -> Any | None:
    """获取 Langfuse LangChain 回调（用于 ChatOpenAI 等组件）。"""
    if not _langfuse_enabled():
        return None

    try:
        from langfuse.langchain import CallbackHandler  # type: ignore

        return CallbackHandler()
    except Exception:
        return None


def build_langfuse_kwargs(client: Any, session_id: str | None) -> dict[str, Any]:
    """为 Langfuse OpenAI wrapper 构建额外参数（包含 session_id）。"""
    if not session_id:
        return {}
    module_name = getattr(client.__class__, "__module__", "")
    if not module_name.startswith("langfuse"):
        return {}
    # Langfuse OpenAI wrapper 支持 session_id 作为追踪字段
    return {"session_id": session_id}
