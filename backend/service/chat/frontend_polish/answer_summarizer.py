"""前端最终回答总结器。"""
from __future__ import annotations

import os
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from backend.service.chat.frontend_polish.common import (
    build_small_model,
    extract_ai_content,
    invoke_llm_with_session_config,
    normalize_frontend_text,
    small_model_enabled,
)


def _build_frontend_summary_messages(raw_limited: str) -> list[Any]:
    """构造“最终回答总结器”的 system + user 消息。"""
    return [
        SystemMessage(
            content=(
                "你是前端回答总结器。\n"
                "硬性要求：\n"
                "1. 保留原意，不新增事实，要有归纳，不要重复输出；\n"
                "2. 不要使用Markdown格式；\n"
                "3. 结构清晰，可分段或列表；\n"
                "4. 语言简洁，直接输出最终文本；\n"
                "5. 最多输出500个字。"
            )
        ),
        HumanMessage(content=f"原始内容：\n{raw_limited}"),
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

    if not small_model_enabled():
        return normalize_frontend_text(raw)

    max_chars_raw = str(os.getenv("CHAT_POLISH_MAX_INPUT_CHARS", "8000") or "").strip()
    max_chars = int(max_chars_raw) if max_chars_raw else 8000
    raw_limited = raw[: max(200, max_chars)]

    llm = build_small_model(session_id=session_id, user_id=user_id)
    messages = _build_frontend_summary_messages(raw_limited)
    message = invoke_llm_with_session_config(llm, messages, session_id, user_id=user_id)
    polished = extract_ai_content(message)
    if not polished:
        raise RuntimeError("前端回答总结器返回空结果")
    return normalize_frontend_text(polished)
