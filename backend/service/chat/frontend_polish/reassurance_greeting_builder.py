"""首条确认反馈润色器。"""
from __future__ import annotations

import os
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from backend.service.chat.frontend_polish.common import (
    build_small_model,
    extract_ai_content,
    invoke_llm_with_session_config,
    single_line_text,
    small_model_enabled,
    truncate_text,
)


def _build_reassurance_fallback(user_request: str) -> str:
    """构造稳定兜底文案，避免首条确认反馈为空。"""
    topic = truncate_text(single_line_text(user_request), 56)
    if topic:
        return f"已收到您的需求，正在开始处理：{topic}"
    return "已收到您的需求，正在开始处理。"


def _build_reassurance_messages(raw_limited: str) -> list[Any]:
    """构造“任务确认反馈润色器”的 system + user 消息。"""
    return [
        SystemMessage(
            content=(
                "你是任务确认反馈润色器。\n"
                "硬性要求：\n"
                "1. 不偏离主题，不新增事实，不承诺未完成的结果，不要用你已有的知识回答；\n"
                "2. 明确表达已收到需求并正在处理；\n"
                "3. 只输出一句纯中文，不使用 Markdown、引号、标题或解释；也不要包含任何英文；\n"
                "4. 保留核心任务，省略冗长细节；\n"
                "5. 控制在 30 到 60 个字。"
            )
        ),
        HumanMessage(content=f"用户需求：\n{raw_limited}"),
    ]


def build_reassurance_greeting(
    user_request: str,
    session_id: str | None = None,
    user_id: str | int | None = None,
) -> str:
    """生成首条确认反馈，失败时回退到稳定模板。"""
    raw = single_line_text(user_request)
    fallback = _build_reassurance_fallback(raw)
    if not raw:
        return fallback

    if not small_model_enabled():
        return fallback

    try:
        max_chars_raw = str(os.getenv("CHAT_POLISH_MAX_INPUT_CHARS", "8000") or "").strip()
        max_chars = int(max_chars_raw) if max_chars_raw else 8000
        raw_limited = raw[: max(200, max_chars)]
        llm = build_small_model(session_id=session_id, user_id=user_id)
        messages = _build_reassurance_messages(raw_limited)
        message = invoke_llm_with_session_config(llm, messages, session_id, user_id=user_id)
        polished = single_line_text(extract_ai_content(message)).strip("“”\"' ")
        if not polished:
            return fallback
        if polished[-1] not in "。！？!?":
            polished += "。"
        return truncate_text(polished, 72)
    except Exception:
        return fallback
