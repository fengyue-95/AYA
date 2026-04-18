"""最终回答生成（显式 LLM invoke + tool loop）。

说明：
- 将 system_prompt + user_prompt 交给 ChatModel 执行
- 统一使用 LangChain Tool 体系（本地工具 + MCP 工具）
- 仅负责生成，不负责重写/检索
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Tuple

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from backend.llm.qwen_agent import QwenOmniAgent
from backend.service.chat.frontend_polish import (
    build_reassurance_greeting,
    summarize_answer_for_frontend,
)
from backend.service.common.langchain_tool_loader import summarize_langchain_tools
from backend.service.common.langchain_factory import build_default_chat_llm
from backend.service.common.langfuse_integration import (
    build_langchain_invoke_config,
    get_langchain_callback,
)

logger = logging.getLogger(__name__)
_DEFAULT_TOOL_LOOP_MAX_ROUNDS = 4
_DEFAULT_LLM_INVOKE_RETRIES = 2


def _build_chat_client_from_env(
    session_id: str | None = None,
    user_id: str | int | None = None,
    callbacks: list[Any] | None = None,
) -> Tuple[Any, str, float, int | None] | None:
    """从环境变量构建 LLM 客户端。

    支持：
    - CHAT_PROVIDER=openai/qwen
    - QWEN_API_KEY / QWEN_BASE_URL / QWEN_CHAT_MODEL (或 QWEN_MODEL)
    """
    # 采样温度（越低越稳）
    temperature = float(os.getenv("CHAT_TEMPERATURE", "0.2"))
    # 最大输出长度（不配置则交给模型默认）
    max_tokens_env = os.getenv("CHAT_MAX_TOKENS", "").strip()
    max_tokens = int(max_tokens_env) if max_tokens_env else None
    llm_kwargs: dict[str, Any] = {
        "session_id": session_id,
        "callbacks": callbacks,
    }
    if user_id is not None:
        llm_kwargs["user_id"] = user_id
    llm = build_default_chat_llm(**llm_kwargs)
    if llm is None:
        return None
    model = str(getattr(llm, "model_name", "") or getattr(llm, "model", "") or "unknown")
    return llm, model, temperature, max_tokens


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


def _resolve_max_rounds(max_rounds: int | None) -> int:
    """解析工具循环的最大模型轮次。"""
    if max_rounds is not None:
        return max(1, int(max_rounds))
    raw = os.getenv("CHAT_TOOL_MAX_ROUNDS", str(_DEFAULT_TOOL_LOOP_MAX_ROUNDS)).strip()
    try:
        return max(1, int(raw))
    except Exception:
        return _DEFAULT_TOOL_LOOP_MAX_ROUNDS


def _resolve_llm_invoke_retries() -> int:
    """解析单轮 `llm.invoke` 的最大重试次数。"""
    raw = os.getenv("CHAT_LLM_INVOKE_MAX_RETRIES", str(_DEFAULT_LLM_INVOKE_RETRIES)).strip()
    try:
        return max(0, int(raw))
    except Exception:
        return _DEFAULT_LLM_INVOKE_RETRIES


def _build_initial_messages(system_prompt: str, user_prompt: str) -> list[Any]:
    """构造初始消息列表。"""
    messages: list[Any] = []
    if str(system_prompt or "").strip():
        messages.append(SystemMessage(content=system_prompt))
    messages.append(HumanMessage(content=user_prompt))
    return messages


def _coerce_tool_result_text(result: Any) -> str:
    """将工具输出统一规整为字符串。"""
    if result is None:
        return ""
    if isinstance(result, str):
        return result.strip()
    if isinstance(result, dict):
        content = result.get("content")
        if isinstance(content, list):
            chunks: list[str] = []
            for part in content:
                if isinstance(part, dict):
                    text = part.get("text")
                    if isinstance(text, str) and text.strip():
                        chunks.append(text)
                elif isinstance(part, str) and part.strip():
                    chunks.append(part)
            if chunks:
                return "\n".join(chunks).strip()
    try:
        return str(result) if isinstance(result, (int, float, bool)) else json.dumps(
            result, ensure_ascii=False, default=str
        )
    except Exception:
        return str(result).strip()


def _log_repr(value: Any) -> str:
    """将日志对象转换为稳定字符串，避免日志格式化阶段再次报错。"""
    try:
        return repr(value)
    except Exception:
        return f"<unreprable {type(value).__name__}>"


def _build_tool_map(tool_specs: list[Any]) -> dict[str, Any]:
    """按工具名构造工具索引。"""
    tool_map: dict[str, Any] = {}
    for tool in tool_specs or []:
        name = str(getattr(tool, "name", "") or "").strip()
        if name and name not in tool_map:
            tool_map[name] = tool
    return tool_map


def _normalize_tool_call_id(raw_id: Any, index: int) -> str:
    """为 ToolMessage 生成稳定的 tool_call_id。"""
    value = str(raw_id or "").strip()
    return value or f"tool_call_{index}"


def _invoke_llm_with_retries(
    *,
    model: Any,
    messages: list[Any],
    invoke_config: dict[str, Any],
    session_id: str | None = None,
    round_index: int | None = None,
) -> Any | None:
    """调用模型，并对瞬时 invoke 异常做有限重试。"""
    retries = _resolve_llm_invoke_retries()
    for attempt in range(retries + 1):
        try:
            logger.info(
                "llm_generation: invoke start session_id=%s round=%s attempt=%d message_count=%d",
                session_id or "",
                round_index if round_index is not None else -1,
                attempt + 1,
                len(messages),
            )
            return model.invoke(messages, config=invoke_config)
        except Exception as exc:
            # 这里只处理模型侧瞬时异常；不会把 SDK/网络错误注入消息历史。
            logger.warning(
                "llm_generation: invoke failed session_id=%s round=%s attempt=%d err_type=%s err=%s",
                session_id or "",
                round_index if round_index is not None else -1,
                attempt + 1,
                exc.__class__.__name__,
                exc,
            )
            if attempt >= retries:
                logger.warning(
                    "llm_generation: invoke retries exhausted session_id=%s round=%s retries=%d",
                    session_id or "",
                    round_index if round_index is not None else -1,
                    retries,
                )
                return None
    return None


def _extract_tool_calls(message: Any) -> list[dict[str, Any]]:
    """提取模型返回的合法 tool_calls。"""
    raw = getattr(message, "tool_calls", None)
    return raw if isinstance(raw, list) else []


def _extract_invalid_tool_messages(message: Any) -> list[ToolMessage]:
    """将 invalid_tool_calls 转成可回放的 ToolMessage。"""
    raw = getattr(message, "invalid_tool_calls", None)
    if not isinstance(raw, list):
        return []

    out: list[ToolMessage] = []
    for index, item in enumerate(raw, start=1):
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            call_id = _normalize_tool_call_id(item.get("id"), index)
            error = str(item.get("error") or item.get("message") or "").strip()
        else:
            name = str(getattr(item, "name", "") or "").strip()
            call_id = _normalize_tool_call_id(getattr(item, "id", None), index)
            error = str(getattr(item, "error", "") or getattr(item, "message", "") or "").strip()
        label = name or "unknown"
        detail = error or "failed to parse tool call"
        out.append(
            ToolMessage(
                # 解析失败也按工具错误回灌，让模型下一轮有机会修正参数结构。
                content=f"Tool '{label}' call is invalid: {detail}",
                tool_call_id=call_id,
                name=name or None,
                status="error",
            )
        )
    return out


def _build_tool_error_message(tool_name: str, exc: Exception) -> str:
    """格式化工具错误，供模型下一轮修正调用。"""
    detail = str(exc).strip() or "unknown error"
    return f"Tool '{tool_name}' failed with {exc.__class__.__name__}: {detail}"


def _execute_tool_call(
    *,
    tool_call: dict[str, Any],
    tool_map: dict[str, Any],
    invoke_config: dict[str, Any],
    call_index: int,
    session_id: str | None = None,
    round_index: int | None = None,
) -> ToolMessage:
    """执行单个 tool_call，并产出对应的 ToolMessage。"""
    tool_name = str(tool_call.get("name") or "").strip()
    tool_call_id = _normalize_tool_call_id(tool_call.get("id"), call_index)
    if not tool_name:
        logger.warning(
            "llm_generation: tool call missing name session_id=%s round=%s call_index=%d",
            session_id or "",
            round_index if round_index is not None else -1,
            call_index,
        )
        return ToolMessage(
            content="Tool call is missing tool name.",
            tool_call_id=tool_call_id,
            status="error",
        )

    tool = tool_map.get(tool_name)
    if tool is None:
        logger.warning(
            "llm_generation: tool not found session_id=%s round=%s tool=%s tool_call_id=%s",
            session_id or "",
            round_index if round_index is not None else -1,
            tool_name,
            tool_call_id,
        )
        return ToolMessage(
            content=f"Tool '{tool_name}' is not available.",
            tool_call_id=tool_call_id,
            name=tool_name,
            status="error",
        )

    tool_args = tool_call.get("args")
    if tool_args is None:
        tool_args = {}

    try:
        logger.info(
            "llm_generation: tool invoke start session_id=%s round=%s tool=%s tool_call_id=%s arg_keys=%s",
            session_id or "",
            round_index if round_index is not None else -1,
            tool_name,
            tool_call_id,
            sorted(tool_args.keys()) if isinstance(tool_args, dict) else type(tool_args).__name__,
        )
        result = tool.invoke(tool_args, config=invoke_config)
    except Exception as exc:
        logger.warning(
            "llm_generation: tool invoke failed session_id=%s round=%s tool=%s tool_call_id=%s err_type=%s err=%s",
            session_id or "",
            round_index if round_index is not None else -1,
            tool_name,
            tool_call_id,
            exc.__class__.__name__,
            exc,
        )
        return ToolMessage(
            # 工具异常不直接终止整轮，而是回灌给模型，由模型决定是否修正后重试。
            content=_build_tool_error_message(tool_name, exc),
            tool_call_id=tool_call_id,
            name=tool_name,
            status="error",
        )

    text = _coerce_tool_result_text(result)
    logger.info(
        "llm_generation: tool invoke success session_id=%s round=%s tool=%s tool_call_id=%s output_len=%d",
        session_id or "",
        round_index if round_index is not None else -1,
        tool_name,
        tool_call_id,
        len(text or ""),
    )
    return ToolMessage(
        content=text or "(tool returned empty output)",
        tool_call_id=tool_call_id,
        name=tool_name,
        status="success",
    )


def polish_answer_for_frontend(
    answer: str,
    session_id: str | None = None,
    user_id: str | int | None = None,
) -> str:
    """前端回答润色：委托给 service/chat/frontend_polish/answer_summarizer.py。"""
    kwargs: dict[str, Any] = {"answer": answer, "session_id": session_id}
    if user_id is not None:
        kwargs["user_id"] = user_id
    return summarize_answer_for_frontend(**kwargs)


def build_reassurance_greeting_for_frontend(
    user_request: str,
    session_id: str | None = None,
    user_id: str | int | None = None,
) -> str:
    """前端首条确认反馈：委托给 service/chat/frontend_polish/reassurance_greeting_builder.py。"""
    kwargs: dict[str, Any] = {"user_request": user_request, "session_id": session_id}
    if user_id is not None:
        kwargs["user_id"] = user_id
    return build_reassurance_greeting(**kwargs)


def generate_answer(
    system_prompt: str,
    user_prompt: str,
    session_id: str | None = None,
    user_id: str | int | None = None,
) -> str:
    """调用 LLM 生成最终回答。

    若未配置 API Key，则返回空字符串。
    """
    return generate_answer_with_tools(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        tool_specs=[],
        session_id=session_id,
        user_id=user_id,
    )


def generate_multimodal_answer(
    system_prompt: str,
    user_prompt: str,
    image_paths: list[str],
    session_id: str | None = None,
    user_id: str | int | None = None,
) -> str:
    """Generate one answer with image attachments via multimodal model."""
    _ = (session_id, user_id)
    if not image_paths:
        return generate_answer(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            session_id=session_id,
            user_id=user_id,
        )
    logger.info(
        "generate_multimodal_answer: session_id=%s user_id=%s image_count=%d",
        session_id or "",
        str(user_id or ""),
        len(image_paths),
    )
    try:
        agent = QwenOmniAgent(
            modalities=["text"],
            stream=False,
            session_id=session_id,
            user_id=user_id,
        )
        result = agent.invoke_multimodal(
            system_prompt=system_prompt,
            user_text=user_prompt,
            image_paths=image_paths,
        )
    except Exception as exc:
        logger.warning(
            "generate_multimodal_answer failed: session_id=%s err=%s",
            session_id or "",
            exc,
        )
        raise RuntimeError(f"多模态模型不可用：{exc}") from exc
    text = str((result or {}).get("text") or "").strip()
    return text


def generate_answer_with_tools(
    system_prompt: str,
    user_prompt: str,
    tool_specs: list[Any],
    session_id: str | None = None,
    user_id: str | int | None = None,
    max_rounds: int | None = None,
) -> str:
    """带工具的显式 LLM 调用循环（支持多轮 tool call）。

    执行流程：
    1) 通过 `llm.bind_tools(...)` 让模型产出 tool_calls
    2) 业务层显式执行工具并回灌 ToolMessage
    3) 返回最终自然语言回复
    """
    logger.info(
        "generate_answer_with_tools: enter session_id=%s user_id=%s system_prompt=%s user_prompt=%s tool_specs=%s max_rounds=%r",
        session_id or "",
        str(user_id or ""),
        system_prompt,
        user_prompt,
        _log_repr(summarize_langchain_tools(tool_specs or [])),
        max_rounds,
    )

    # 统一复用回调，避免 Langfuse 重复埋点
    callback_kwargs: dict[str, Any] = {"session_id": session_id}
    if user_id is not None:
        callback_kwargs["user_id"] = user_id
    callback = get_langchain_callback(**callback_kwargs)
    logger.info("generate_answer_with_tools: callback=%s", _log_repr(callback))
    callbacks = [callback] if callback is not None else None
    logger.info("generate_answer_with_tools: callbacks=%s", _log_repr(callbacks))

    llm_kwargs: dict[str, Any] = {
        "session_id": session_id,
        "callbacks": callbacks,
    }
    if user_id is not None:
        llm_kwargs["user_id"] = user_id
    config = _build_chat_client_from_env(**llm_kwargs)
    logger.info("generate_answer_with_tools: config=%s", _log_repr(config))
    if config is None:
        logger.warning("generate_answer_with_tools: config is None, return empty string")
        return ""

    llm, model_name, _, _ = config
    logger.info(
        "generate_answer_with_tools: llm=%s model_name=%s",
        _log_repr(llm),
        model_name,
    )

    # 将回调与 session_id 传入每轮模型调用链路（Langfuse 需要 session_id 字段）
    invoke_kwargs: dict[str, Any] = {
        "session_id": session_id,
        "callbacks": callbacks,
    }
    if user_id is not None:
        invoke_kwargs["user_id"] = user_id
    invoke_config = build_langchain_invoke_config(**invoke_kwargs)
    logger.info("generate_answer_with_tools: invoke_config=%s", _log_repr(invoke_config))

    model = llm.bind_tools(tool_specs or []) if tool_specs else llm
    logger.info("generate_answer_with_tools: model=%s", _log_repr(model))
    messages = _build_initial_messages(system_prompt, user_prompt)
    logger.info("generate_answer_with_tools: initial_messages=%s", _log_repr(messages))
    tool_map = _build_tool_map(tool_specs)
    logger.info("generate_answer_with_tools: tool_map_keys=%s", _log_repr(sorted(tool_map.keys())))
    max_model_rounds = _resolve_max_rounds(max_rounds)
    logger.info("generate_answer_with_tools: resolved_max_model_rounds=%d", max_model_rounds)
    logger.info(
        "llm_generation: start session_id=%s model=%s tool_count=%d max_rounds=%d",
        session_id or "",
        model_name,
        len(tool_specs or []),
        max_model_rounds,
    )

    for round_index in range(1, max_model_rounds + 1):
        logger.info(
            "generate_answer_with_tools: round_start round=%d messages=%s",
            round_index,
            _log_repr(messages),
        )
        # 一轮表示一次模型推理；若本轮产生 tool_calls，则执行工具后进入下一轮。
        response = _invoke_llm_with_retries(
            model=model,
            messages=messages,
            invoke_config=invoke_config,
            session_id=session_id,
            round_index=round_index,
        )
        logger.info(
            "generate_answer_with_tools: round=%d response=%s",
            round_index,
            _log_repr(response),
        )
        if response is None:
            logger.warning(
                "llm_generation: empty result after invoke retries session_id=%s round=%d",
                session_id or "",
                round_index,
            )
            logger.warning("generate_answer_with_tools: round=%d return empty string because response is None", round_index)
            return ""
        messages.append(response)
        logger.info(
            "generate_answer_with_tools: round=%d messages_after_append=%s",
            round_index,
            _log_repr(messages),
        )

        invalid_tool_messages = _extract_invalid_tool_messages(response)
        logger.info(
            "generate_answer_with_tools: round=%d invalid_tool_messages=%s",
            round_index,
            _log_repr(invalid_tool_messages),
        )
        if invalid_tool_messages:
            logger.info(
                "llm_generation: invalid tool calls session_id=%s round=%d count=%d",
                session_id or "",
                round_index,
                len(invalid_tool_messages),
            )
            messages.extend(invalid_tool_messages)
            logger.info(
                "generate_answer_with_tools: round=%d messages_after_invalid_tool_messages=%s",
                round_index,
                _log_repr(messages),
            )

        tool_calls = _extract_tool_calls(response)
        logger.info(
            "generate_answer_with_tools: round=%d tool_calls=%s",
            round_index,
            _log_repr(tool_calls),
        )
        logger.info(
            "llm_generation: round result session_id=%s round=%d tool_call_count=%d content_len=%d",
            session_id or "",
            round_index,
            len(tool_calls),
            len(_extract_ai_content(response)),
        )
        if tool_calls:
            logger.info("generate_answer_with_tools: round=%d begin_execute_tool_calls", round_index)
            # 按模型返回顺序串行执行工具，保持上下文和调试顺序稳定。
            tool_messages = [
                _execute_tool_call(
                    tool_call=tool_call if isinstance(tool_call, dict) else {},
                    tool_map=tool_map,
                    invoke_config=invoke_config,
                    call_index=index,
                    session_id=session_id,
                    round_index=round_index,
                )
                for index, tool_call in enumerate(tool_calls, start=1)
            ]
            logger.info(
                "generate_answer_with_tools: round=%d tool_messages=%s",
                round_index,
                _log_repr(tool_messages),
            )
            messages.extend(tool_messages)
            logger.info(
                "generate_answer_with_tools: round=%d messages_after_tool_messages=%s",
                round_index,
                _log_repr(messages),
            )
            logger.info("generate_answer_with_tools: round=%d continue because tool_calls exist", round_index)
            continue

        if invalid_tool_messages and round_index < max_model_rounds:
            # 没有合法 tool_call，但有 invalid_tool_calls，给模型一次自修复机会。
            logger.info(
                "generate_answer_with_tools: round=%d continue because invalid_tool_messages exist and rounds remain",
                round_index,
            )
            continue

        # 既没有工具调用，也没有待修复的工具错误，视为终态回答。
        final_text = _extract_ai_content(response)
        logger.info(
            "generate_answer_with_tools: round=%d final_text=%s",
            round_index,
            final_text,
        )
        logger.info(
            "llm_generation: completed session_id=%s round=%d final_len=%d",
            session_id or "",
            round_index,
            len(final_text),
        )
        logger.info("generate_answer_with_tools: exit session_id=%s return=%s", session_id or "", final_text)
        return final_text

    logger.warning(
        "llm_generation: max rounds exhausted session_id=%s max_rounds=%d",
        session_id or "",
        max_model_rounds,
    )
    logger.warning("generate_answer_with_tools: exit session_id=%s return empty string because max rounds exhausted", session_id or "")
    return ""
