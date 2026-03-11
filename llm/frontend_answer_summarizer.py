"""前端展示文本整理器（独立小模型调用）。"""
from __future__ import annotations

import os
import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from service.common.langchain_factory import build_chat_llm
from service.common.langfuse_integration import (
    build_langchain_invoke_config,
    get_langchain_callback,
)

_MULTI_BLANK_LINES = re.compile(r"\n{3,}")
_MULTI_WHITESPACE = re.compile(r"\s+")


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


def _single_line_text(text: str) -> str:
    normalized = _normalize_frontend_text(text)
    return _MULTI_WHITESPACE.sub(" ", normalized).strip()


def _truncate_text(text: str, max_chars: int) -> str:
    raw = str(text or "")
    if len(raw) <= max_chars:
        return raw
    return raw[: max(1, max_chars - 1)].rstrip() + "…"


def _small_model_enabled() -> bool:
    return os.getenv("CHAT_POLISH_ENABLED", "1").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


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


def _invoke_llm_with_session_config(
    llm: Any,
    prompt: Any,
    session_id: str | None,
    user_id: str | int | None = None,
) -> Any:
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


def _build_small_model(
    session_id: str | None = None,
    user_id: str | int | None = None,
) -> Any:
    model = _read_required_str_env("CHAT_POLISH_SMALL_MODEL")
    base_url = _read_required_str_env("CHAT_POLISH_SMALL_BASE_URL")
    api_key = _read_required_str_env("CHAT_POLISH_SMALL_API_KEY")
    temperature = _read_required_float_env("CHAT_POLISH_SMALL_TEMPERATURE")
    max_tokens = _read_required_int_env("CHAT_POLISH_SMALL_MAX_TOKENS", minimum=32)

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


def _build_frontend_summary_messages(raw_limited: str) -> list[Any]:
    return [
        HumanMessage(
            content=(
                "你是前端回答总结器。\n"
                "硬性要求：\n"
                "1. 保留原意，不新增事实，要有归纳，不要重复输出；\n"
                "2. 不要使用Markdown格式；\n"
                "3. 结构清晰，可分段或列表；\n"
                "4. 语言简洁，直接输出最终文本；\n"
                "5. 最多输出500个字。"
                f"原始内容：\n{raw_limited}"
            )
        )
    ]


def summarize_answer_for_frontend(
    answer: str,
    session_id: str | None = None,
    user_id: str | int | None = None,
) -> str:
    """调用小模型整理前端展示文本。"""
    raw = (answer or "").strip()
    if not raw:
        return ""

    if not _small_model_enabled():
        return _normalize_frontend_text(raw)

    max_chars_raw = str(os.getenv("CHAT_POLISH_MAX_INPUT_CHARS", "8000") or "").strip()
    max_chars = int(max_chars_raw) if max_chars_raw else 8000
    raw_limited = raw[: max(200, max_chars)]

    llm = _build_small_model(session_id=session_id, user_id=user_id)
    messages = _build_frontend_summary_messages(raw_limited)
    message = _invoke_llm_with_session_config(llm, messages, session_id, user_id=user_id)
    polished = _extract_ai_content(message)
    if not polished:
        raise RuntimeError("前端回答总结器返回空结果")
    return _normalize_frontend_text(polished)


def _build_reassurance_fallback(user_request: str) -> str:
    topic = _truncate_text(_single_line_text(user_request), 56)
    if topic:
        return f"已收到您的需求，正在开始处理：{topic}"
    return "已收到您的需求，正在开始处理。"


def _build_reassurance_messages(raw_limited: str) -> list[Any]:
    return [
        HumanMessage(
            content=(
                "你是收到用户任务后返回给用户确认收到的话术润色器。请使用贴心的语气返回\n"
                "硬性要求：\n"
                "1. 不偏离主题，不新增事实，不承诺未完成的结果，不要用你已有的知识回答\n"
                "2. 明确表达已收到需求并正在处理；\n"
                "3. 只输出一句纯中文，不使用 Markdown、引号、标题或解释；也不要包含任何英文\n"
                "4. 保留核心任务，省略冗长细节；\n"
                "5. 控制在 30 到 60 个字。"
                f"用户提问：{raw_limited}"
            )
        )
    ]


def build_reassurance_greeting(
    user_request: str,
    session_id: str | None = None,
    user_id: str | int | None = None,
) -> str:
    """生成首条确认反馈，失败时回退到稳定模板。"""
    raw = _single_line_text(user_request)
    fallback = _build_reassurance_fallback(raw)
    if not raw:
        return fallback

    if not _small_model_enabled():
        return fallback

    try:
        max_chars_raw = str(os.getenv("CHAT_POLISH_MAX_INPUT_CHARS", "8000") or "").strip()
        max_chars = int(max_chars_raw) if max_chars_raw else 8000
        raw_limited = raw[: max(200, max_chars)]
        llm = _build_small_model(session_id=session_id, user_id=user_id)
        messages = _build_reassurance_messages(raw_limited)
        message = _invoke_llm_with_session_config(llm, messages, session_id, user_id=user_id)
        polished = _single_line_text(_extract_ai_content(message)).strip("“”\"' ")
        if not polished:
            return fallback
        if polished[-1] not in "。！？!?":
            polished += "。"
        return _truncate_text(polished, 72)
    except Exception:
        return fallback
