"""最终回答生成（LangChain Agent 调用）。

说明：
- 将 system_prompt + user_prompt 交给 LangChain Agent 执行
- 统一使用 LangChain Tool 体系（本地工具 + MCP 工具）
- 仅负责生成，不负责重写/检索
"""
from __future__ import annotations

import os
import re
from typing import Any, Tuple

from langchain.agents.factory import create_agent
from langchain.agents.middleware.tool_call_limit import ToolCallLimitMiddleware
from langchain_core.messages import AIMessage

from service.common.langchain_factory import build_chat_llm
from service.common.langfuse_integration import get_langchain_callback


_MULTI_BLANK_LINES = re.compile(r"\n{3,}")


def _build_chat_client_from_env(
    session_id: str | None = None,
    callbacks: list[Any] | None = None,
) -> Tuple[Any, str, float, int | None] | None:
    """从环境变量构建 LLM 客户端。

    支持：
    - CHAT_PROVIDER=openai/qwen
    - QWEN_API_KEY / QWEN_BASE_URL / QWEN_CHAT_MODEL (或 QWEN_MODEL)
    """
    # 选择模型提供方（默认 OpenAI 兼容接口）
    provider = os.getenv("CHAT_PROVIDER", "openai").strip().lower()
    # 采样温度（越低越稳）
    temperature = float(os.getenv("CHAT_TEMPERATURE", "0.2"))
    # 最大输出长度（不配置则交给模型默认）
    max_tokens_env = os.getenv("CHAT_MAX_TOKENS", "").strip()
    max_tokens = int(max_tokens_env) if max_tokens_env else None

    if provider == "deepseek":
        # Qwen 配置
        api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        base_url = os.getenv("DEEPSEEK_BASE_URL", "").strip() or None
        model = os.getenv("DEEPSEEK_CHAT_MODEL", "").strip() or os.getenv(
            "DEEPSEEK_MODEL", "deepseek-chat"
        )
    else:
        # OpenAI / OpenAI 兼容接口配置
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
        model = os.getenv("CHAT_MODEL", "").strip() or os.getenv(
            "OPENAI_MODEL", "gpt-4o-mini"
        )

    # 未配置 API Key 时直接返回 None（上层会返回空响应）
    if not api_key:
        return None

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
        return None
    return llm, model, temperature, max_tokens


def _normalize_frontend_text(text: str) -> str:
    """将文本整理为前端气泡可读格式。"""
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in normalized.split("\n")]
    normalized = "\n".join(lines).strip()
    normalized = _MULTI_BLANK_LINES.sub("\n\n", normalized)
    return normalized


def _extract_ai_content(message: Any) -> str:
    """从模型返回对象中提取文本内容。"""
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


def polish_answer_for_frontend(answer: str, session_id: str | None = None) -> str:
    """二次润色回答，并整理成前端气泡友好的排版。"""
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

    # 避免超长输入导致润色成本过高
    max_chars = int(os.getenv("CHAT_POLISH_MAX_INPUT_CHARS", "8000"))
    raw_limited = raw[: max(200, max_chars)]

    callback = get_langchain_callback(session_id)
    callbacks = [callback] if callback is not None else None
    config = _build_chat_client_from_env(session_id=session_id, callbacks=callbacks)
    if config is None:
        return _normalize_frontend_text(raw_limited)

    llm, _, _, _ = config
    polish_prompt = (
        "你是回答润色器。请把下面内容整理为前端聊天气泡友好的格式。\n"
        "硬性要求：\n"
        "1. 保留原意，不新增事实；\n"
        "2. 使用纯文本，不要 Markdown 代码块、不要 HTML；\n"
        "3. 用清晰分段和列表（每条单独换行）；\n"
        "4. 语言简洁，避免冗余；\n"
        "5. 直接输出润色后的最终文本。\n\n"
        f"原始内容：\n{raw_limited}"
    )
    try:
        message = llm.invoke(polish_prompt)
        polished = _extract_ai_content(message)
    except Exception:
        polished = ""

    if not polished:
        polished = raw_limited
    return _normalize_frontend_text(polished)


def generate_answer(system_prompt: str, user_prompt: str, session_id: str | None = None) -> str:
    """调用 LLM 生成最终回答。

    若未配置 API Key，则返回空字符串。
    """
    return generate_answer_with_tools(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        tool_specs=[],
        session_id=session_id,
    )


def generate_answer_with_tools(
    system_prompt: str,
    user_prompt: str,
    tool_specs: list[Any],
    session_id: str | None = None,
    max_rounds: int | None = None,
) -> str:
    """带工具的 LangChain Agent 调用（支持多轮 tool call）。

    执行流程：
    1) 通过 Agent 决定是否调用工具
    2) 工具执行与回灌由 Agent 内部完成
    3) 返回最终自然语言回复
    """
    # 统一复用回调，避免 Langfuse 重复埋点
    callback = get_langchain_callback(session_id)
    callbacks = [callback] if callback is not None else None

    config = _build_chat_client_from_env(session_id=session_id, callbacks=callbacks)
    if config is None:
        return ""

    llm, _, _, _ = config

    # 工具链最大轮次，避免无限调用
    max_rounds = max_rounds or int(os.getenv("CHAT_TOOL_MAX_ROUNDS", "2"))
    middleware = [ToolCallLimitMiddleware(run_limit=max_rounds)] if max_rounds else []

    # 构造 LangChain Agent（工具可为空）
    agent = create_agent(
        model=llm,
        tools=tool_specs or [],
        system_prompt=system_prompt,
        middleware=middleware,
    )

    # LangChain Agent 输入采用 messages 结构
    payload = {
        "messages": [
            {"role": "user", "content": user_prompt},
        ]
    }

    # 将回调与 session_id 传入 Agent 执行链路（Langfuse 需要 session_id 字段）
    invoke_config = None
    if callbacks or session_id:
        invoke_config = {}
        if callbacks:
            invoke_config["callbacks"] = callbacks
        if session_id:
            # Langfuse v3 使用 langfuse_session_id 写入顶层 session_id
            invoke_config["metadata"] = {"langfuse_session_id": session_id, "session_id": session_id}

    try:
        result = agent.invoke(payload, config=invoke_config)
    except Exception:
        # 任何执行异常直接返回空字符串，避免阻塞主链路
        return ""

    messages = result.get("messages") if isinstance(result, dict) else None
    if isinstance(messages, list):
        for msg in reversed(messages):
            if isinstance(msg, AIMessage):
                return _extract_ai_content(msg)

    # 兜底：返回 structured_response 或空字符串
    if isinstance(result, dict) and result.get("structured_response") is not None:
        return str(result.get("structured_response")).strip()
    return ""
