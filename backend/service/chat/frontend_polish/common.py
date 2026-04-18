"""前端文本润色公共能力。

职责：
1. 统一文本规整与截断；
2. 统一小模型配置读取与调用；
3. 统一提取 LangChain 返回的 AI 文本内容。
"""
from __future__ import annotations

import os
import re
from typing import Any

from langchain_core.messages import AIMessage

from backend.service.common.langchain_factory import build_chat_llm
from backend.service.common.langfuse_integration import (
    build_langchain_invoke_config,
    get_langchain_callback,
)

_MULTI_BLANK_LINES = re.compile(r"\n{3,}")
_MULTI_WHITESPACE = re.compile(r"\s+")


def normalize_frontend_text(text: str) -> str:
    """规整前端文本，压缩多余空行并去掉行尾空格。"""
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in normalized.split("\n")]
    normalized = "\n".join(lines).strip()
    normalized = _MULTI_BLANK_LINES.sub("\n\n", normalized)
    return normalized


def extract_ai_content(message: Any) -> str:
    """从 LangChain 的 AIMessage 或兼容对象里提取文本内容。"""
    if isinstance(message, AIMessage):
        content = message.content
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            chunks: list[str] = []
            for part in content:
                if isinstance(part, dict) and "text" in part:
                    chunks.append(str(part["text"]))
                elif isinstance(part, str):
                    chunks.append(part)
            return "\n".join(chunks).strip()
    return str(getattr(message, "content", "") or "").strip()


def single_line_text(text: str) -> str:
    """把文本压成单行，适合问候语和短反馈。"""
    normalized = normalize_frontend_text(text)
    return _MULTI_WHITESPACE.sub(" ", normalized).strip()


def truncate_text(text: str, max_chars: int) -> str:
    """按字符数截断文本，并在超长时补省略号。"""
    raw = str(text or "")
    if len(raw) <= max_chars:
        return raw
    return raw[: max(1, max_chars - 1)].rstrip() + "…"


def small_model_enabled() -> bool:
    """是否启用前端润色专用小模型。"""
    return os.getenv("CHAT_POLISH_ENABLED", "1").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def read_required_str_env(name: str) -> str:
    value = str(os.getenv(name, "") or "").strip()
    if not value:
        raise RuntimeError(f"{name} 未配置")
    return value


def read_required_float_env(name: str) -> float:
    value = read_required_str_env(name)
    try:
        return float(value)
    except ValueError as exc:
        raise RuntimeError(f"{name} 不是合法浮点数: {value}") from exc


def read_required_int_env(name: str, minimum: int = 1) -> int:
    value = read_required_str_env(name)
    try:
        parsed = int(value)
    except ValueError as exc:
        raise RuntimeError(f"{name} 不是合法整数: {value}") from exc
    if parsed < minimum:
        raise RuntimeError(f"{name} 必须 >= {minimum}: {parsed}")
    return parsed


def build_small_model(
    session_id: str | None = None,
    user_id: str | int | None = None,
) -> Any:
    """按约定环境变量构建前端润色小模型。"""
    model = read_required_str_env("CHAT_POLISH_SMALL_MODEL")
    base_url = read_required_str_env("CHAT_POLISH_SMALL_BASE_URL")
    api_key = read_required_str_env("CHAT_POLISH_SMALL_API_KEY")
    temperature = read_required_float_env("CHAT_POLISH_SMALL_TEMPERATURE")
    max_tokens = read_required_int_env("CHAT_POLISH_SMALL_MAX_TOKENS", minimum=32)

    callback = get_langchain_callback(session_id=session_id, user_id=user_id)
    callbacks = [callback] if callback is not None else None
    llm = build_chat_llm(
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=temperature,
        max_tokens=max_tokens,
        session_id=session_id,
        user_id=user_id,
        callbacks=callbacks,
    )
    if llm is None:
        raise RuntimeError("CHAT_POLISH_SMALL_API_KEY 未配置或小模型初始化失败")
    return llm


def invoke_llm_with_session_config(
    llm: Any,
    prompt: Any,
    session_id: str | None,
    user_id: str | int | None = None,
) -> Any:
    """统一附带 Langfuse 会话配置调用小模型。"""
    invoke_kwargs: dict[str, Any] = {"session_id": session_id}
    if user_id is not None:
        invoke_kwargs["user_id"] = user_id
    invoke_config = build_langchain_invoke_config(**invoke_kwargs)
    if invoke_config is None:
        return llm.invoke(prompt)
    try:
        return llm.invoke(prompt, config=invoke_config)
    except TypeError:
        return llm.invoke(prompt)
