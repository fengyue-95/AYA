"""前端回答总结器（独立小模型调用）。"""
from __future__ import annotations

import os
import re
from typing import Any

from langchain_core.messages import AIMessage

from service.common.langchain_factory import build_chat_llm
from service.common.langfuse_integration import (
    build_langchain_invoke_config,
    get_langchain_callback,
)

_MULTI_BLANK_LINES = re.compile(r"\n{3,}")


def _normalize_frontend_text(text: str) -> str:
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in normalized.split("\n")]
    normalized = "\n".join(lines).strip()
    normalized = _MULTI_BLANK_LINES.sub("\n\n", normalized)
    return normalized


def _extract_ai_content(message: Any) -> str:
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


def _read_required_str_env(name: str) -> str:
    value = str(os.getenv(name, "") or "").strip()
    if not value:
        raise RuntimeError(f"{name} 未配置")
    return value


def _read_required_float_env(name: str) -> float:
    value = _read_required_str_env(name)
    try:
        return float(value)
    except ValueError as exc:
        raise RuntimeError(f"{name} 不是合法浮点数: {value}") from exc


def _read_required_int_env(name: str, minimum: int = 1) -> int:
    value = _read_required_str_env(name)
    try:
        parsed = int(value)
    except ValueError as exc:
        raise RuntimeError(f"{name} 不是合法整数: {value}") from exc
    if parsed < minimum:
        raise RuntimeError(f"{name} 必须 >= {minimum}: {parsed}")
    return parsed


def _invoke_llm_with_session_config(llm: Any, prompt: str, session_id: str | None) -> Any:
    invoke_config = build_langchain_invoke_config(session_id=session_id)
    if invoke_config is None:
        return llm.invoke(prompt)
    try:
        return llm.invoke(prompt, config=invoke_config)
    except TypeError:
        return llm.invoke(prompt)


def _build_small_model(session_id: str | None = None) -> Any:
    model = _read_required_str_env("CHAT_POLISH_SMALL_MODEL")
    base_url = _read_required_str_env("CHAT_POLISH_SMALL_BASE_URL")
    api_key = _read_required_str_env("CHAT_POLISH_SMALL_API_KEY")
    temperature = _read_required_float_env("CHAT_POLISH_SMALL_TEMPERATURE")
    max_tokens = _read_required_int_env("CHAT_POLISH_SMALL_MAX_TOKENS", minimum=32)

    callback = get_langchain_callback(session_id)
    callbacks = [callback] if callback is not None else None
    llm = build_chat_llm(
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=temperature,
        max_tokens=max_tokens,
        session_id=session_id,
        callbacks=callbacks,
    )
    if llm is None:
        raise RuntimeError("CHAT_POLISH_SMALL_API_KEY 未配置或小模型初始化失败")
    return llm


def summarize_answer_for_frontend(answer: str, session_id: str | None = None) -> str:
    """调用小模型整理前端展示文本。"""
    raw = (answer or "").strip()
    if not raw:
        return ""

    if os.getenv("CHAT_POLISH_ENABLED", "1").strip().lower() not in {
        "1",
        "true",
        "yes",
        "on",
    }:
        return _normalize_frontend_text(raw)

    max_chars_raw = str(os.getenv("CHAT_POLISH_MAX_INPUT_CHARS", "8000") or "").strip()
    max_chars = int(max_chars_raw) if max_chars_raw else 8000
    raw_limited = raw[: max(200, max_chars)]

    llm = _build_small_model(session_id=session_id)
    prompt = (
        "你是前端回答总结器。请把下面内容整理为更易读的聊天展示文本。\n"
        "硬性要求：\n"
        "1. 保留原意，不新增事实，要有归纳，不要重复输出；\n"
        "2. 不要使用Markdown格式；\n"
        "3. 结构清晰，可分段或列表；\n"
        "4. 语言简洁，直接输出最终文本。\n"
        "5. 最多输出300个字。\n\n"
        f"原始内容：\n{raw_limited}"
    )
    message = _invoke_llm_with_session_config(llm, prompt, session_id)
    polished = _extract_ai_content(message)
    if not polished:
        raise RuntimeError("前端回答总结器返回空结果")
    return _normalize_frontend_text(polished)

