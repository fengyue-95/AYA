"""聊天逻辑处理（包装业务处理方法）。"""
from __future__ import annotations

import logging
import os
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Event, Lock
from typing import Any, Callable, Sequence
from uuid import uuid4

from backend.core.contracts import CycleStatus
from backend.core.cycle import build_cycle_plan_payload
from backend.core.llm_client import build_chat_step_runner
from backend.core.plan_act_flow import run_manus_cycle
from backend.core.runtime import OrchestrationConfig
from backend.api.entity.chat_context import ChatContext, ChatHandleResult, DecisionMeta
from backend.service.chat.attachments import (
    AttachmentTurnContext,
    build_attachment_turn_context,
    get_latest_user_message,
    normalize_chat_messages,
    summarize_message_attachments,
)
from backend.service.chat.handlers.chat_domain_router import MessageLike, resolve_domain_for_chat
from backend.service.chat.llm_generation import (
    generate_answer,
    generate_answer_with_tools,
    generate_multimodal_answer,
    polish_answer_for_frontend,
)
from backend.service.chat.rag_pipeline import (
    build_llm_rewriter_from_env,
    retrieve_rag_context,
)
from backend.service.chat.turn_goal import merge_orchestration_goal
from backend.service.chat.turn_goal import TurnGoalResult
from backend.service.chat.turn_goal import TurnRuntimeContext
from backend.service.chat.store.runtime_state import (
    SessionRuntimeState,
    apply_user_supplement_to_awaiting_slots,
)
from backend.service.chat.store.ttl_config import (
    get_history_ttl_seconds,
    get_runtime_ttl_seconds,
)
from backend.service.chat.store.slot_normalizer import dedupe_slot_names
from backend.service.common.embedding_provider import get_embedding
from backend.service.common.langchain_tool_loader import build_langchain_toolset, summarize_langchain_tools
from backend.service.storage.mysql_chat_service import (
    create_chat_message,
    ensure_chat_session as ensure_chat_session_row,
    get_domain_by_id,
    get_prompt_default_by_domain,
    get_prompt_template_by_domain_version,
    insert_chat_run_task,
)
from backend.service.storage.redis_session_service import (
    append_history_message,
    load_runtime_state_with_retry,
    save_runtime_state_with_retry,
)
from backend.service.storage.vector_service import upsert_user_memory_doc

logger = logging.getLogger(__name__)
ManusEventSink = Callable[[str, dict], None]
_ATTACHMENT_TECHNICAL_ERROR_MARKERS = (
    "多模态模型不可用",
    "无法调用多模态模型",
    "QWEN_API_KEY",
    "QWEN_BASE_URL",
)
# 异步写入线程池：用于将 assistant 回复写入 Redis + 向量库，避免阻塞主流程
_MEMORY_EXECUTOR = ThreadPoolExecutor(
    max_workers=max(1, int(os.getenv("CHAT_MEMORY_ASYNC_WORKERS", "2")))
)
_ACTIVE_SESSION_LOCK = Lock()
_ACTIVE_SESSION_RUNS: set[str] = set()


class SessionBusyError(RuntimeError):
    """同一会话存在并发运行中的任务。"""


def _acquire_session_run(session_id: str) -> None:
    """会话并发闸门：同一 session 同时仅允许一个运行。"""
    key = str(session_id or "").strip()
    if not key:
        raise SessionBusyError("session_id is empty")
    with _ACTIVE_SESSION_LOCK:
        if key in _ACTIVE_SESSION_RUNS:
            raise SessionBusyError(f"session {key} already has running task")
        _ACTIVE_SESSION_RUNS.add(key)


def _release_session_run(session_id: str) -> None:
    key = str(session_id or "").strip()
    if not key:
        return
    with _ACTIVE_SESSION_LOCK:
        _ACTIVE_SESSION_RUNS.discard(key)


def _persist_assistant_reply(
    session_id: str,
    run_id: str,
    user_id: int,
    domain_id: str,
    assistant_reply: str,
    decision_meta: DecisionMeta,
    assistant_thinking: str = "",
    generated_files: list[dict[str, Any]] | None = None,
) -> None:
    """将 assistant 回复异步写入 Redis List 与长期记忆库。

    注意：
    - 该函数在后台线程执行，不影响主链路延迟
    - 任一写入失败仅记录日志，不抛出异常
    """
    if not assistant_reply:
        return

    # 1) 写入 Redis List（记忆轨道）：用于会话短期历史展示与 Prompt 拼接。
    #    顺序要求：先写 assistant_thinking，再写 assistant。
    try:
        history_max = int(os.getenv("CHAT_HISTORY_MAX", "10"))
        history_ttl = get_history_ttl_seconds()
        if assistant_thinking.strip():
            append_history_message(
                session_id=session_id,
                role="assistant_thinking",
                content=assistant_thinking,
                max_len=history_max,
                ttl_seconds=history_ttl,
            )
        append_history_message(
            session_id=session_id,
            role="assistant",
            content=assistant_reply,
            max_len=history_max,
            ttl_seconds=history_ttl,
        )
    except Exception as exc:
        logger.warning("异步写入 assistant 到记忆轨道失败: %s", exc)

    # 2) 写入长期记忆向量库（Qdrant）：用于后续跨轮次检索
    try:
        reply_vector = get_embedding(assistant_reply, session_id=session_id)
        payload = {
            "text": assistant_reply,
            "role": "assistant",
            "session_id": session_id,
            "source": "assistant_reply",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        upsert_user_memory_doc(
            vector=reply_vector,
            domain_id=domain_id,
            user_id=user_id,
            payload=payload,
        )
    except Exception as exc:
        logger.warning("异步写入 assistant 到长期记忆库失败: %s", exc)

    # 3) 写入数据库消息表（chat_messages）：
    #    用户消息在请求开始阶段已落库，这里只写 assistant，避免重复。
    try:
        assistant_extra_payload = {
            "decision_meta": decision_meta.model_dump(),
            "run_id": str(run_id or "").strip(),
            "generated_files": [
                {
                    "session_id": str(item.get("session_id") or ""),
                    "run_id": str(item.get("run_id") or ""),
                    "path": str(item.get("path") or ""),
                    "relative_path": str(item.get("relative_path") or ""),
                    "name": str(item.get("name") or ""),
                    "size": int(item.get("size") or 0),
                    "download_url": str(item.get("download_url") or ""),
                }
                for item in (generated_files or [])
                if isinstance(item, dict)
            ],
        }
        create_chat_message(
            session_id=session_id,
            task_id=str(run_id or "").strip() or None,
            role="assistant",
            content=assistant_reply,
            domain_id=domain_id,
            extra_info=assistant_extra_payload,
        )
    except Exception as exc:
        logger.warning("异步写入 chat_messages 失败: %s", exc)


def _persist_user_message_on_start(
    *,
    session_id: str,
    run_id: str,
    domain_id: str,
    user_content: str,
    parts: list[dict[str, Any]] | None = None,
    attachments: list[dict[str, Any]] | None = None,
) -> None:
    """在请求开始阶段同步写入用户消息，确保会话历史可即时回显。"""
    content = str(user_content or "")
    normalized_parts = [dict(item) for item in list(parts or []) if isinstance(item, dict)]
    normalized_attachments = [dict(item) for item in list(attachments or []) if isinstance(item, dict)]
    if not content.strip() and not normalized_attachments:
        return
    try:
        extra_info: dict[str, Any] = {"run_id": str(run_id or "").strip()}
        if normalized_parts:
            extra_info["parts"] = normalized_parts
        if normalized_attachments:
            extra_info["attachments"] = normalized_attachments
            extra_info["attachment_summary"] = {
                "image_count": sum(1 for item in normalized_attachments if item.get("kind") == "image"),
                "document_count": sum(1 for item in normalized_attachments if item.get("kind") == "document"),
            }
        create_chat_message(
            session_id=session_id,
            task_id=str(run_id or "").strip() or None,
            role="user",
            content=content,
            domain_id=domain_id,
            extra_info=extra_info,
        )
    except Exception as exc:
        logger.warning(
            "写入 user chat_message 失败: session_id=%s run_id=%s err=%s",
            session_id,
            run_id,
            exc,
        )


def _normalize_text_no_newline(value: str) -> str:
    """移除真实/字面量换行，保持其余字符不做裁剪。"""
    text = str(value or "")
    # 真实换行符
    text = text.replace("\r", " ").replace("\n", " ")
    # 字面量换行（例如 "\\n"、"\\\\n"）
    text = re.sub(r"\\+[nr]", " ", text)
    return text


def _try_parse_json_text(value: str, max_depth: int = 2) -> object | None:
    """尽力把 JSON 文本（含二次转义文本）还原成对象。"""
    candidate = str(value or "").strip()
    if not candidate:
        return None
    parsed: object | None = None
    for _ in range(max_depth + 1):
        if not isinstance(candidate, str):
            break
        if not candidate.startswith("{") and not candidate.startswith("[") and not candidate.startswith('"'):
            break
        try:
            parsed = json.loads(candidate)
        except Exception:
            break
        if isinstance(parsed, str):
            candidate = parsed.strip()
            continue
        return parsed
    return parsed if not isinstance(parsed, str) else None


def _normalize_thinking_value(value: Any) -> Any:
    """归一化 thinking 值：去换行、尽量解析 JSON，并保持可序列化。"""
    payload: Any = value
    if isinstance(value, str):
        restored = _try_parse_json_text(value)
        if restored is not None:
            return _normalize_thinking_value(restored)
        return _normalize_text_no_newline(value)
    if isinstance(payload, dict):
        normalized: dict[str, Any] = {}
        for key, item in payload.items():
            normalized[str(key)] = _normalize_thinking_value(item)
        return normalized
    if isinstance(payload, (list, tuple, set)):
        return [_normalize_thinking_value(item) for item in payload]
    if isinstance(payload, (int, float, bool)) or payload is None:
        return payload
    return _normalize_text_no_newline(str(payload))


def _build_assistant_thinking_payload(manus_plan_payload: dict | None) -> str:
    """从 core 计划执行态提取紧凑 JSON（单行、无换行）。"""
    if not isinstance(manus_plan_payload, dict):
        return ""
    steps = manus_plan_payload.get("steps")
    if not isinstance(steps, list) or not steps:
        return ""

    normalized_steps: list[dict[str, Any]] = []
    for idx, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            continue
        normalized_step: dict[str, Any] = {
            "index": idx,
            "step_id": _normalize_text_no_newline(str(step.get("step_id", "") or "")),
            "objective": _normalize_text_no_newline(str(step.get("objective", "") or "")),
            "status": _normalize_text_no_newline(str(step.get("status", "") or "")),
            "completion_criteria": _normalize_text_no_newline(
                str(step.get("completion_criteria", "") or "")
            ),
            "result_summary": _normalize_thinking_value(step.get("result_summary", "")),
            "last_error": _normalize_thinking_value(step.get("last_error", "")),
        }
        calls = step.get("calls")
        normalized_calls: list[dict[str, Any]] = []
        if isinstance(calls, list) and calls:
            for call_idx, call in enumerate(calls, start=1):
                if not isinstance(call, dict):
                    continue
                normalized_calls.append(
                    {
                        "index": call_idx,
                        "method": _normalize_text_no_newline(str(call.get("method", "") or "")),
                        "tool_name": _normalize_text_no_newline(
                            str(call.get("tool_name", "") or "")
                        ),
                        "round_index": call.get("round_index", 0),
                        "request": _normalize_thinking_value(call.get("request", {})),
                        "response": _normalize_thinking_value(call.get("response", {})),
                    }
                )
        normalized_step["calls"] = normalized_calls
        normalized_steps.append(normalized_step)

    thinking_payload: dict[str, Any] = {
        "goal": _normalize_text_no_newline(str(manus_plan_payload.get("goal", "") or "")),
        "status": _normalize_text_no_newline(str(manus_plan_payload.get("status", "") or "")),
        "round_index": manus_plan_payload.get("round_index", 0),
        "completed_steps": manus_plan_payload.get("completed_steps", 0),
        "failure_reason": _normalize_text_no_newline(
            str(manus_plan_payload.get("failure_reason", "") or "")
        ),
        "steps": normalized_steps,
    }
    return json.dumps(thinking_payload, ensure_ascii=False, separators=(",", ":"))


def _ensure_chat_session(
    session_id: str,
    user_id: int,
    title: str,
    last_domain: str,
) -> None:
    """在首轮对话时创建会话记录（若已存在则仅更新必要字段）。"""
    try:
        app_id = os.getenv("CHAT_APP_ID", "default")
        ensure_chat_session_row(
            session_id=session_id,
            user_id=user_id,
            title=title,
            last_domain=last_domain,
            app_id=app_id,
        )
    except Exception as exc:
        logger.warning("创建/更新 chat_sessions 失败: %s", exc)


def _append_chat_run_task(
    *,
    session_id: str,
    run_id: str,
    user_id: int,
) -> None:
    """记录 session_id 与 run_id 的关联关系到 chat_run_tasks。"""
    sid = str(session_id or "").strip()
    rid = str(run_id or "").strip()
    if not sid or not rid:
        return
    try:
        app_id = os.getenv("CHAT_APP_ID", "default")
        insert_chat_run_task(
            session_id=sid,
            task_id=rid,
            user_id=user_id,
            status=1,
            app_id=app_id,
        )
    except Exception as exc:
        logger.warning(
            "写入 chat_run_tasks 失败: session_id=%s run_id=%s err=%s",
            sid,
            rid,
            exc,
        )


def _resolve_prompt_template(domain_id: str):
    """根据 domain_id 获取可用的 Prompt 模板（含兜底）。"""
    domain_meta = get_domain_by_id(domain_id)
    version = domain_meta.default_prompt_version if domain_meta else None

    template = None
    if version:
        template = get_prompt_template_by_domain_version(domain_id, version)
    if template is None:
        template = get_prompt_default_by_domain(domain_id)

    if template is None and domain_id != "general":
        domain_meta = get_domain_by_id("general")
        version = domain_meta.default_prompt_version if domain_meta else None
        if version:
            template = get_prompt_template_by_domain_version("general", version)
        if template is None:
            template = get_prompt_default_by_domain("general")

    return template


def _build_domain_hint(domain_id: str) -> str:
    """构建领域关键词，用于关键词拼接重写。"""
    domain_meta = get_domain_by_id(domain_id)
    if domain_meta is None:
        return domain_id
    routing = domain_meta.routing_config or {}
    seed_queries = routing.get("seed_queries")
    if isinstance(seed_queries, list):
        for item in seed_queries:
            if isinstance(item, str) and item.strip():
                return item.strip()
    if domain_meta.domain_name:
        return domain_meta.domain_name
    return domain_meta.domain_id or domain_id


def _build_prompt_bundle(domain_id: str) -> tuple[str, str, list[str], list[str]]:
    """组装 Prompt 相关字段（从模板中读取，必要时兜底）。"""
    def with_browser_hitl_defaults(raw_tools: list[str]) -> list[str]:
        browser_enabled = os.getenv("BROWSER_HITL_TOOLS_ENABLED", "1").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        tavily_enabled = os.getenv("TAVILY_SEARCH_TOOL_ENABLED", "1").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        tools = [str(item or "").strip() for item in (raw_tools or []) if str(item or "").strip()]
        defaults: list[str] = []
        defaults.append("ask-user")
        defaults.extend(["file_write", "file_read", "file_list"])
        if browser_enabled:
            defaults.extend(
                [
                    "browser_session_start",
                    "browser_session_status",
                    "browser_session_control",
                    "browser_session_result",
                ]
            )
        if tavily_enabled:
            defaults.append("tavily_search")
        seen = set(tools)
        for name in defaults:
            if name in seen:
                continue
            tools.append(name)
            seen.add(name)
        return tools

    try:
        template = _resolve_prompt_template(domain_id)
    except Exception as exc:
        logger.warning("读取 prompt_templates 失败，使用兜底 system_prompt: %s", exc)
        return (
            "You are a helpful assistant.",
            "{{input}}",
            with_browser_hitl_defaults([]),
            [],
        )

    if template and template.system_prompt:
        tools = with_browser_hitl_defaults(template.tools or [])
        mcp_servers = template.mcp_servers or []
        user_template = template.user_template or "{{input}}"
        return template.system_prompt, user_template, tools, mcp_servers
    return (
        "You are a helpful assistant.",
        "{{input}}",
        with_browser_hitl_defaults([]),
        [],
    )


def _should_skip_attachment_history_message(role: str, content: str) -> bool:
    """Skip assistant-side technical failures that would poison the next attachment prompt."""
    normalized_role = str(role or "").strip().lower()
    text = str(content or "").strip()
    if normalized_role != "assistant" or not text:
        return False
    return any(marker in text for marker in _ATTACHMENT_TECHNICAL_ERROR_MARKERS)


def _build_history_snapshot(
    messages: Sequence[MessageLike],
    limit: int = 5,
    *,
    skip_attachment_technical_errors: bool = False,
) -> list[str]:
    """构造用于 Prompt 的最近 N 轮历史快照。"""
    if not messages:
        return []
    snapshot: list[str] = []
    for msg in messages[-limit:]:
        role = getattr(msg, "role", "")
        content = getattr(msg, "content", "")
        if skip_attachment_technical_errors and _should_skip_attachment_history_message(role, content):
            continue
        if role and content:
            snapshot.append(f"{role}: {content}")
    return snapshot


def _format_refs(refs: list[dict]) -> str:
    """将结构化引用列表格式化为可读文本。"""
    if not refs:
        return ""
    lines: list[str] = []
    for idx, ref in enumerate(refs, 1):
        score = ref.get("score")
        score_text = f"{float(score):.3f}" if score is not None else "NA"
        source = ref.get("source") or "unknown"
        title = ref.get("title") or ""
        header = f"[{idx}] 置信度:{score_text} 来源:{source}"
        if title:
            header += f" 标题:{title}"
        lines.append(header)
        lines.append(f"内容: {ref.get('text') or ''}")
    return "\n".join(lines)


def _build_augmented_user_prompt(
        user_template: str,
        standalone_query: str,
        domain_refs: list[dict],
        memory_refs: list[dict],
        history_snapshot: list[str],
) -> str:
    """将 RAG 召回结果与对话上下文深度融合。

    优化重点：
    1. 引入“上下文约束”：强制 LLM 关注近期对话中的用户偏好。
    2. 区分“重写问题”与“原始语境”：防止 LLM 丢掉对话的语气。
    """
    blocks: list[str] = []

    # 1. 约束指令（最核心的逻辑引导）
    # blocks.append(
    #     "### 任务指令\n"
    #     "请结合以下提供的【参考资料】与【近期对话】回答用户的【当前问题】。\n"
    #     "1. 如果【近期对话】中用户提到了特定的偏好、禁忌或之前讨论过的细节，回答时必须优先参考这些细节。\n"
    #     "2. 若【参考资料】与【近期对话】的最新事实冲突，请以【参考资料】为准，但需委婉说明原因。"
    # )

    # 2. 权威知识与长期记忆（知识层）
    domain_block = _format_refs(domain_refs)
    if domain_block:
        blocks.append(f"### 权威知识 (RAG)\n{domain_block}")

    memory_block = _format_refs(memory_refs)
    if memory_block:
        blocks.append(f"### 长期记忆 (用户历史背景)\n{memory_block}")

    # 3. 近期对话（即时语境层 - 这是“记忆回答”的关键）
    if history_snapshot:
        # 这里给模型一个清晰的对话流视图
        history_text = "\n".join(history_snapshot)
        blocks.append(f"### 近期对话 (短期记忆)\n{history_text}")

    # 4. 当前意图（输入层）
    # 注意：这里我们明确告诉模型，这是根据上下文整理出的真实意图
    blocks.append(f"### 用户当前真实意图\n{standalone_query}")

    # 组装
    merged_context = "\n\n".join(blocks)

    # 模板填充逻辑
    if "{{input}}" in user_template:
        return user_template.replace("{{input}}", merged_context)

    # 如果没有占位符，建议将 merged_context 放在前面，user_template 放在最后（通常 user_template 包含“请回答：”等指令）
    return f"{merged_context}\n\n{user_template or '请根据以上信息给出专业回答：'}"


def _merge_attachment_prompt_block(user_prompt: str, attachment_ctx: AttachmentTurnContext) -> str:
    """Append attachment-specific prompt block to the existing user prompt."""
    prompt = str(user_prompt or "").strip()
    block = str(attachment_ctx.prompt_block or "").strip()
    if not block:
        return prompt
    if not prompt:
        return block
    return f"{prompt}\n\n{block}"


def _is_manus_enabled(force_enable: bool | None = None) -> bool:
    """是否启用 core 编排链路。

    开关优先级：
    1) 请求级显式覆盖：force_enable=True/False；
    2) 环境级模式开关：CHAT_EXECUTION_MODE=core|simple；
    3) 兼容旧布尔开关：MANUS_ORCHESTRATION_ENABLED。
    """
    if force_enable is True:
        return True
    if force_enable is False:
        return False

    mode = os.getenv("CHAT_EXECUTION_MODE", "").strip().lower()
    if mode in {"core", "orchestration"}:
        return True
    if mode in {"simple", "llm"}:
        return False

    return os.getenv("MANUS_ORCHESTRATION_ENABLED", "0").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _load_session_runtime_state(session_id: str) -> SessionRuntimeState:
    """读取会话运行态（失败时返回空态，不阻断主流程）。"""
    try:
        return load_runtime_state_with_retry(session_id)
    except Exception as exc:
        logger.warning("load runtime state failed: session_id=%s err=%s", session_id, exc)
        return SessionRuntimeState()


def _persist_session_runtime_state(session_id: str, state: SessionRuntimeState) -> None:
    """写入会话运行态（失败仅告警）。"""
    try:
        ttl = get_runtime_ttl_seconds()
        save_runtime_state_with_retry(session_id, state, ttl_seconds=ttl)
    except Exception as exc:
        logger.warning("save runtime state failed: session_id=%s err=%s", session_id, exc)


def _dedupe_slots(slots: list[str]) -> list[str]:
    return dedupe_slot_names(slots)


def _update_runtime_state_after_run(
    *,
    runtime_state: SessionRuntimeState,
    turn_goal_base: str,
    assistant_reply: str,
    manus_plan_payload: dict | None,
) -> SessionRuntimeState:
    """根据本轮结果更新会话运行态。"""
    base_goal = str(turn_goal_base or "").strip()
    if base_goal:
        runtime_state.base_goal = base_goal

    if isinstance(manus_plan_payload, dict):
        status = str(manus_plan_payload.get("status") or "").strip().lower()
        runtime_state.last_run_status = status or runtime_state.last_run_status or "idle"
        runtime_state.conversation_mode = runtime_state.last_run_status
        runtime_state.last_failure_reason = str(manus_plan_payload.get("failure_reason") or "").strip()

        awaiting_slots = manus_plan_payload.get("awaiting_slots")
        question_rows = manus_plan_payload.get("clarification_questions")
        merged_slots: list[str] = []
        if isinstance(awaiting_slots, list):
            merged_slots.extend(str(item).strip() for item in awaiting_slots if str(item).strip())
        if isinstance(question_rows, list):
            for row in question_rows:
                if not isinstance(row, dict):
                    continue
                slot = str(row.get("slot") or "").strip()
                if slot:
                    merged_slots.append(slot)
        merged_slots = _dedupe_slots(merged_slots)

        if status == "needs_user_input":
            runtime_state.awaiting_slots = merged_slots
            runtime_state.asked_slots = _dedupe_slots(runtime_state.asked_slots + merged_slots)
        elif status == "paused":
            if merged_slots:
                runtime_state.awaiting_slots = merged_slots
        else:
            runtime_state.awaiting_slots = []
            if status in {"completed"}:
                runtime_state.last_failure_reason = ""
    else:
        # 非 core 链路默认按“本轮已产出”处理，避免误保留等待态。
        runtime_state.last_run_status = "completed" if assistant_reply.strip() else "failed"
        runtime_state.conversation_mode = runtime_state.last_run_status
        runtime_state.awaiting_slots = []
        if runtime_state.last_run_status == "completed":
            runtime_state.last_failure_reason = ""

    runtime_state.normalize()
    return runtime_state


def _resolve_current_run_status(
    manus_plan_payload: dict | None,
    assistant_reply: str,
) -> str:
    """解析当前运行状态，用于后续运行态决策。"""
    if isinstance(manus_plan_payload, dict):
        status = str(manus_plan_payload.get("status") or "").strip().lower()
        if status:
            return status
    return "completed" if str(assistant_reply or "").strip() else "failed"


def _extract_generated_files(manus_plan_payload: dict | None) -> list[dict[str, Any]]:
    """Extract generated_files from core payload for frontend rendering."""
    if not isinstance(manus_plan_payload, dict):
        return []
    rows = manus_plan_payload.get("generated_files")
    if not isinstance(rows, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        normalized.append(
            {
                "session_id": str(item.get("session_id") or ""),
                "run_id": str(item.get("run_id") or ""),
                "path": str(item.get("path") or ""),
                "relative_path": str(item.get("relative_path") or ""),
                "name": str(item.get("name") or ""),
                "size": int(item.get("size") or 0),
                "download_url": str(item.get("download_url") or ""),
            }
        )
    return normalized


def _compute_next_turn_goal_base(
    *,
    turn_goal: TurnGoalResult,
    manus_plan_payload: dict | None,
    assistant_reply: str,
) -> str:
    """计算下一轮会话基座目标。

    目标：
    - 默认沿用旧逻辑：优先 base_goal；
    - full_replan：切换到新的完整目标；
    - incremental supplement：当前轮已成功（或仍在补槽）时，累计本轮补充，
      避免多轮追加时前一轮补充丢失。
    """
    next_base = turn_goal.base_goal or turn_goal.orchestration_goal
    if turn_goal.turn_type != "supplement":
        return next_base

    if turn_goal.supplement_mode == "full_replan":
        return turn_goal.orchestration_goal or turn_goal.effective_goal or next_base

    run_status = _resolve_current_run_status(manus_plan_payload, assistant_reply)
    if (
        turn_goal.supplement_mode == "incremental"
        and run_status in {"completed", "needs_user_input"}
    ):
        return turn_goal.orchestration_goal or next_base

    return next_base


def _generate_with_manus_orchestration(
    *,
    orchestration_goal: str,
    system_prompt: str,
    user_prompt: str,
    runtime_tools: list,
    session_id: str,
    run_id: str = "",
    event_sink: ManusEventSink | None = None,
    force_enable: bool | None = None,
    cancel_event: Event | None = None,
    pause_event: Event | None = None,
    confirmed_slots: list[str] | None = None,
    resume_plan_snapshot: dict | None = None,
    root_task_id: str = "",
    parent_task_id: str = "",
    attempt_no: int = 1,
    base_goal: str = "",
) -> tuple[str, dict | None]:
    """通过 core MVP 循环生成回答；失败时返回空字符串并由上层回退。"""
    if not _is_manus_enabled(force_enable=force_enable):
        return "", None

    goal = (orchestration_goal or "").strip() or "回答用户问题"
    try:
        step_runner = build_chat_step_runner(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            tool_specs=runtime_tools,
            session_id=session_id,
        )
        state = run_manus_cycle(
            goal=goal,
            step_runner=step_runner,
            config=OrchestrationConfig.from_env(),
            available_tools=runtime_tools,
            event_sink=event_sink,
            cancel_event=cancel_event,
            pause_event=pause_event,
            confirmed_slots=confirmed_slots,
            resume_plan_snapshot=resume_plan_snapshot,
            root_task_id=root_task_id,
            parent_task_id=parent_task_id,
            attempt_no=attempt_no,
            base_goal=base_goal,
            session_id=session_id,
            run_id=run_id,
        )
        plan_payload = build_cycle_plan_payload(state)
        if state.status == CycleStatus.COMPLETED and state.final_answer.strip():
            logger.info(
                "core orchestration completed: session_id=%s rounds=%d steps=%d",
                session_id,
                state.round_index,
                len(state.plan.steps),
            )
            return state.final_answer, plan_payload

        if state.status == CycleStatus.NEEDS_USER_INPUT:
            logger.info(
                "core orchestration needs user input: session_id=%s reason=%s",
                session_id,
                state.failure_reason,
            )
            return state.failure_reason.strip(), plan_payload

        logger.warning(
            "core orchestration not completed: session_id=%s status=%s reason=%s",
            session_id,
            state.status.value,
            state.failure_reason,
        )
        return "", plan_payload
    except Exception as exc:
        logger.warning("core orchestration failed, fallback to single-shot: %s", exc)
    return "", None

def _handle_chat_impl(
    user_id: int,
    session_id: str,
    messages: Sequence[MessageLike],
    domain: str = "default",
    manus_event_sink: ManusEventSink | None = None,
    force_manus: bool | None = None,
    manus_cancel_event: Event | None = None,
    manus_pause_event: Event | None = None,
    force_new_intent: bool = False,
    run_id: str = "",
    resume_from_task_id: str = "",
    resume_plan_snapshot: dict | None = None,
    resume_base_goal: str = "",
) -> ChatHandleResult:
    """处理聊天请求（封装到业务处理方法）。"""
    normalized_messages = normalize_chat_messages(messages)
    latest_user_message = get_latest_user_message(normalized_messages)
    latest_user_content = latest_user_message.content if latest_user_message else ""
    latest_user_raw_text = latest_user_message.raw_text if latest_user_message else ""
    latest_user_parts = latest_user_message.parts if latest_user_message else []
    latest_user_attachments = latest_user_message.attachments if latest_user_message else []
    effective_run_id = str(run_id or "").strip() or f"http-{uuid4()}"
    logger.info(
        "handle_chat start: session_id=%s run_id=%s user_id=%s messages=%d",
        session_id,
        effective_run_id,
        user_id,
        len(normalized_messages),
    )
    _append_chat_run_task(
        session_id=session_id,
        run_id=effective_run_id,
        user_id=user_id,
    )
    is_resume_run = bool(str(resume_from_task_id or "").strip())
    runtime_state = _load_session_runtime_state(session_id)

    # # 1) 语义拉力算法返回 domain_id / current_vector / s_inertia
    # (
    #     domain_id,
    #     current_vector,
    #     s_inertia,
    #     s_offset,
    #     route_type,
    #     reason,
    # ) = resolve_domain_for_chat(user_id, session_id, normalized_messages, domain=domain)
    # logger.info(
    #     "domain resolved: domain_id=%s s_inertia=%s s_offset=%s route=%s",
    #     domain_id,
    #     s_inertia,
    #     s_offset,
    #     route_type,
    # )

    # 用户第一次 chat 时创建会话记录（若已存在则忽略）
    _ensure_chat_session(
        session_id=session_id,
        user_id=user_id,
        title=latest_user_content,
        last_domain="default",
    )
    if not is_resume_run:
        _persist_user_message_on_start(
            session_id=session_id,
            run_id=effective_run_id,
            domain_id=domain_id,
            user_content=latest_user_raw_text,
            parts=latest_user_parts,
            attachments=latest_user_attachments,
        )

    # 2) 组装 system_prompt + user_template（模板来自 prompt_templates）
    system_prompt, user_template, tools, mcp_servers = _build_prompt_bundle(domain_id)
    logger.info(
        "prompt bundle loaded: domain_id=%s tools=%d mcp_servers=%d",
        domain_id,
        len(tools),
        len(mcp_servers),
    )
    # 动态加载本次请求可用工具集合（本地工具 + MCP 服务）
    # 根据模板配置动态加载本次请求可用工具（本地 + MCP）
    tool_bundle = build_langchain_toolset(tools, mcp_servers, session_id=session_id)
    runtime_tools = tool_bundle.all_tools
    logger.info(
        "runtime tools loaded: total=%d local=%d mcp=%d",
        len(runtime_tools),
        len(tool_bundle.local_tools),
        len(tool_bundle.mcp_tools),
    )
    logger.info(
        "runtime tool details: %s",
        summarize_langchain_tools(runtime_tools),
    )

    # 3) 领域关键词（用于关键词拼接重写）
    domain_hint = _build_domain_hint(domain_id)

    # 4) 构建 LLM 重写器对象（若环境变量未配置则为 None）
    rewriter = build_llm_rewriter_from_env(session_id=session_id, user_id=user_id)

    attachment_error = ""
    try:
        attachment_turn = build_attachment_turn_context(latest_user_message, session_id)
    except ValueError as exc:
        attachment_turn = AttachmentTurnContext(
            attachments=[],
            parts=[],
            image_paths=[],
            prompt_block="",
            unsupported_notice="",
            has_attachments=False,
            has_images=False,
            has_document_context=False,
        )
        attachment_error = str(exc).strip()

    # 5) RAG 检索（查询压缩 + 领域知识 + 长期记忆）
    rewrite_result, domain_refs, memory_refs = retrieve_rag_context(
        domain_id=domain_id,
        user_id=user_id,
        messages=normalized_messages,
        current_vector=current_vector,
        domain_hint=domain_hint,
        s_inertia=s_inertia,
        rewriter=rewriter,
        session_id=session_id,
    )
    logger.info(
        "rag retrieved: strategy=%s domain_docs=%d memory_docs=%d",
        rewrite_result.strategy,
        len(domain_refs),
        len(memory_refs),
    )
    # 6) 将结构化引用拼到用户模板中，形成最终 user_prompt
    history_snapshot = _build_history_snapshot(
        normalized_messages,
        skip_attachment_technical_errors=attachment_turn.has_attachments,
    )
    user_prompt = _build_augmented_user_prompt(
        user_template=user_template,
        standalone_query=rewrite_result.standalone_query,
        domain_refs=domain_refs,
        memory_refs=memory_refs,
        history_snapshot=history_snapshot,
    )
    if is_resume_run:
        resume_goal = (
            str(resume_base_goal or "").strip()
            or str((resume_plan_snapshot or {}).get("base_goal") or "").strip()
            or str((resume_plan_snapshot or {}).get("goal") or "").strip()
            or str(runtime_state.base_goal or "").strip()
            or rewrite_result.standalone_query
        )
        turn_goal = TurnGoalResult(
            turn_type="supplement",
            orchestration_goal=resume_goal,
            base_goal=resume_goal,
            supplement="",
            reason="resume_from_paused_task",
            supplement_mode="incremental",
            effective_goal=resume_goal,
            mode_reason="resume_from_task_id",
        )
        runtime_state.base_goal = resume_goal
    else:
        turn_goal = merge_orchestration_goal(
            messages=normalized_messages,
            standalone_query=rewrite_result.standalone_query,
            session_id=session_id,
            user_id=user_id,
            force_new_intent=force_new_intent,
            runtime_context=TurnRuntimeContext(
                last_run_status=runtime_state.last_run_status,
                base_goal=runtime_state.base_goal,
                awaiting_slots=list(runtime_state.awaiting_slots),
            ),
        )
        if turn_goal.turn_type == "supplement":
            runtime_state.base_goal = turn_goal.base_goal
            apply_user_supplement_to_awaiting_slots(
                runtime_state,
                latest_user_raw_text or latest_user_content,
            )
    logger.info(
        "turn merged: type=%s mode=%s reason=%s mode_reason=%s orchestration_goal_len=%d effective_goal_len=%d",
        turn_goal.turn_type,
        turn_goal.supplement_mode,
        turn_goal.reason,
        turn_goal.mode_reason,
        len(turn_goal.orchestration_goal),
        len(turn_goal.effective_goal),
    )
    logger.info("user_prompt built: length=%d", len(user_prompt))
    resume_attempt_no = 1
    try:
        resume_attempt_no = max(1, int((resume_plan_snapshot or {}).get("attempt_no") or 1))
    except Exception:
        resume_attempt_no = 1

    effective_user_prompt = _merge_attachment_prompt_block(user_prompt, attachment_turn)
    assistant_reply = ""
    manus_plan_payload: dict | None = None
    if attachment_error:
        assistant_reply = attachment_error
    elif attachment_turn.has_attachments:
        if (
            not attachment_turn.has_images
            and not attachment_turn.has_document_context
            and not latest_user_raw_text.strip()
        ):
            assistant_reply = attachment_turn.unsupported_notice or "已收到附件，但当前无法解析其内容。"
        elif attachment_turn.has_images:
            try:
                assistant_reply = generate_multimodal_answer(
                    system_prompt,
                    effective_user_prompt,
                    attachment_turn.image_paths,
                    session_id=session_id,
                    user_id=user_id,
                )
            except Exception as exc:
                assistant_reply = str(exc).strip() or "图片附件解析失败，请稍后重试。"
        else:
            assistant_reply = generate_answer(
                system_prompt,
                effective_user_prompt,
                session_id=session_id,
                user_id=user_id,
            )
        if attachment_turn.unsupported_notice:
            assistant_reply = f"{assistant_reply.strip()}\n\n{attachment_turn.unsupported_notice}".strip()
    else:
        # 7) 优先尝试 core MVP 编排；失败或未启用时回退单次生成。
        assistant_reply, manus_plan_payload = _generate_with_manus_orchestration(
            orchestration_goal=turn_goal.effective_goal or turn_goal.orchestration_goal,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            runtime_tools=runtime_tools,
            session_id=session_id,
            run_id=effective_run_id,
            event_sink=manus_event_sink,
            force_enable=force_manus,
            cancel_event=manus_cancel_event,
            pause_event=manus_pause_event,
            confirmed_slots=list(runtime_state.resolved_slots.keys()),
            resume_plan_snapshot=resume_plan_snapshot if is_resume_run else None,
            root_task_id=str((resume_plan_snapshot or {}).get("root_task_id") or "").strip(),
            parent_task_id=str(resume_from_task_id or "").strip(),
            attempt_no=resume_attempt_no,
            base_goal=turn_goal.base_goal or turn_goal.orchestration_goal,
        )
        if not assistant_reply:
            manus_status = ""
            if isinstance(manus_plan_payload, dict):
                manus_status = str(manus_plan_payload.get("status") or "").strip().lower()

            # 只在 core 未产出有效 payload 时才回退单轮生成；
            # 避免 "编排失败/中止 -> 单轮模型再次反问" 的绕回行为。
            if not manus_status:
                if runtime_tools:
                    assistant_reply = generate_answer_with_tools(
                        system_prompt,
                        user_prompt,
                        runtime_tools,
                        session_id=session_id,
                        user_id=user_id,
                    )
                else:
                    assistant_reply = generate_answer(
                        system_prompt,
                        user_prompt,
                        session_id=session_id,
                        user_id=user_id,
                    )
            else:
                failure_reason = ""
                if isinstance(manus_plan_payload, dict):
                    failure_reason = str(manus_plan_payload.get("failure_reason") or "").strip()
                if manus_status == "paused":
                    assistant_reply = ""
                else:
                    assistant_reply = failure_reason or f"任务未完成（status={manus_status}）"

    assistant_reply = polish_answer_for_frontend(
        assistant_reply,
        session_id=session_id,
        user_id=user_id,
    )

    next_turn_goal_base = _compute_next_turn_goal_base(
        turn_goal=turn_goal,
        manus_plan_payload=manus_plan_payload if isinstance(manus_plan_payload, dict) else None,
        assistant_reply=assistant_reply,
    )
    runtime_state = _update_runtime_state_after_run(
        runtime_state=runtime_state,
        turn_goal_base=next_turn_goal_base,
        assistant_reply=assistant_reply,
        manus_plan_payload=manus_plan_payload if isinstance(manus_plan_payload, dict) else None,
    )
    _persist_session_runtime_state(session_id, runtime_state)
    logger.info("assistant reply generated: length=%d", len(assistant_reply))

    # 8) 构建决策元数据（便于观测与审计）
    hit_count = len(domain_refs)
    scores = [ref.get("score") for ref in domain_refs if ref.get("score") is not None]
    max_score = max(scores) if scores else None
    doc_ids = [
        str(ref.get("id"))
        for ref in domain_refs
        if ref.get("id") is not None
    ]
    decision_meta = DecisionMeta(
        domain_id=domain_id,
        s_inertia=s_inertia,
        s_offset=s_offset,
        route_type=route_type,
        reason=reason,
        domain_hint=domain_hint,
        standalone_query=rewrite_result.standalone_query,
        orchestration_goal=turn_goal.orchestration_goal,
        turn_type=turn_goal.turn_type,
        supplement_mode=turn_goal.supplement_mode,
        effective_goal=turn_goal.effective_goal,
        mode_reason=turn_goal.mode_reason,
        hit_count=hit_count,
        max_score=max_score,
        doc_ids=doc_ids,
    )

    if assistant_reply:
        try:
            generated_files = _extract_generated_files(
                manus_plan_payload if isinstance(manus_plan_payload, dict) else None
            )
            assistant_thinking = _build_assistant_thinking_payload(
                manus_plan_payload if isinstance(manus_plan_payload, dict) else None
            )
            # 异步写入：避免主链路在 Redis/Qdrant IO 上阻塞
            _MEMORY_EXECUTOR.submit(
                _persist_assistant_reply,
                session_id,
                effective_run_id,
                user_id,
                domain_id,
                assistant_reply,
                decision_meta,
                assistant_thinking,
                generated_files,
            )
        except Exception as exc:
            logger.warning("提交异步记忆写入任务失败: %s", exc)

    # 9) 将中间变量封装成上下文实体，避免多返回值
    context = ChatContext(
        domain_id=domain_id,
        system_prompt=system_prompt,
        user_prompt=effective_user_prompt if attachment_turn.has_attachments else user_prompt,
        tools=tools,
        mcp_servers=mcp_servers,
        current_vector=list(current_vector),
        s_inertia=s_inertia,
        s_offset=s_offset,
        rewrite_strategy=rewrite_result.strategy,
        standalone_query=rewrite_result.standalone_query,
        orchestration_goal=turn_goal.orchestration_goal,
        turn_type=turn_goal.turn_type,
        supplement_mode=turn_goal.supplement_mode,
        effective_goal=turn_goal.effective_goal,
        mode_reason=turn_goal.mode_reason,
        rag_docs=domain_refs,
        memory_docs=memory_refs,
        domain_hint=domain_hint,
        assistant_reply=assistant_reply,
        generated_files=_extract_generated_files(
            manus_plan_payload if isinstance(manus_plan_payload, dict) else None
        ),
        decision_meta=decision_meta,
        manus_plan=manus_plan_payload,
    )
    return ChatHandleResult(
        session_id=session_id,
        user_id=user_id,
        message_count=len(normalized_messages),
        context=context,
    )


def handle_chat(
    user_id: int,
    session_id: str,
    messages: Sequence[MessageLike],
    domain: str = "default",
    manus_event_sink: ManusEventSink | None = None,
    force_manus: bool | None = None,
    manus_cancel_event: Event | None = None,
    manus_pause_event: Event | None = None,
    force_new_intent: bool = False,
    run_id: str = "",
    resume_from_task_id: str = "",
    resume_plan_snapshot: dict | None = None,
    resume_base_goal: str = "",
) -> ChatHandleResult:
    """处理聊天请求（含会话并发闸门）。"""
    _acquire_session_run(session_id)
    try:
        return _handle_chat_impl(
            user_id=user_id,
            session_id=session_id,
            messages=messages,
            domain=domain,
            manus_event_sink=manus_event_sink,
            force_manus=force_manus,
            manus_cancel_event=manus_cancel_event,
            manus_pause_event=manus_pause_event,
            force_new_intent=force_new_intent,
            run_id=run_id,
            resume_from_task_id=resume_from_task_id,
            resume_plan_snapshot=resume_plan_snapshot,
            resume_base_goal=resume_base_goal,
        )
    finally:
        _release_session_run(session_id)
