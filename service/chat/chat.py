"""聊天逻辑处理（包装业务处理方法）。"""
from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Event
from typing import Callable, Sequence

from manus.contracts import CycleStatus
from manus.cycle import build_cycle_plan_payload
from manus.llm_client import build_chat_step_runner
from manus.plan_act_flow import run_manus_cycle
from manus.runtime import OrchestrationConfig
from api.entity.chat_context import ChatContext, ChatHandleResult, DecisionMeta
from dao.chat_dao import ChatMessagesDAO, ChatSessionsDAO
from dao.agent_domains_dao import AgentDomainsDAO
from dao.db import session_scope
from dao.prompt_templates_dao import PromptTemplatesDAO
from service.chat.handlers.chat_domain_router import MessageLike, resolve_domain_for_chat
from service.chat.llm_generation import (
    generate_answer,
    generate_answer_with_tools,
    polish_answer_for_frontend,
)
from service.chat.rag_pipeline import (
    build_llm_rewriter_from_env,
    retrieve_rag_context,
)
from service.chat.turn_goal import merge_orchestration_goal
from service.chat.store import memory_store
from service.common.embedding_provider import get_embedding
from service.common.redis_pool import get_redis_clients
from service.common.langchain_tool_loader import build_langchain_toolset
from service.common.vector_search import upsert_user_memory

logger = logging.getLogger(__name__)
ManusEventSink = Callable[[str, dict], None]
# 异步写入线程池：用于将 assistant 回复写入 Redis + 向量库，避免阻塞主流程
_MEMORY_EXECUTOR = ThreadPoolExecutor(
    max_workers=max(1, int(os.getenv("CHAT_MEMORY_ASYNC_WORKERS", "2")))
)


def _persist_assistant_reply(
    session_id: str,
    user_id: int,
    domain_id: str,
    user_content: str,
    assistant_reply: str,
    decision_meta: DecisionMeta,
) -> None:
    """将 assistant 回复异步写入 Redis List 与长期记忆库。

    注意：
    - 该函数在后台线程执行，不影响主链路延迟
    - 任一写入失败仅记录日志，不抛出异常
    """
    if not assistant_reply:
        return

    # 1) 写入 Redis List（记忆轨道）：用于会话短期历史展示与 Prompt 拼接
    try:
        _, redis_memory = get_redis_clients()
        history_max = int(os.getenv("CHAT_HISTORY_MAX", "10"))
        history_ttl = int(os.getenv("CHAT_HISTORY_TTL", "0"))
        if history_ttl <= 0:
            history_ttl = int(os.getenv("CHAT_SESSION_TTL", "1800"))
        memory_store.append_message(
            redis_memory,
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
        upsert_user_memory(
            vector=reply_vector,
            domain_id=domain_id,
            user_id=user_id,
            payload=payload,
        )
    except Exception as exc:
        logger.warning("异步写入 assistant 到长期记忆库失败: %s", exc)

    # 3) 写入数据库消息表（chat_messages）
    try:
        with session_scope() as session:
            # 用户提问
            if user_content:
                ChatMessagesDAO.create(
                    session=session,
                    session_id=session_id,
                    role="user",
                    content=user_content,
                    domain_id=domain_id,
                    extra_info=decision_meta.model_dump(),
                )
            # 助手回答
            ChatMessagesDAO.create(
                session=session,
                session_id=session_id,
                role="assistant",
                content=assistant_reply,
                domain_id=domain_id,
                extra_info=decision_meta.model_dump(),
            )
    except Exception as exc:
        logger.warning("异步写入 chat_messages 失败: %s", exc)


def _get_latest_user_content(messages: Sequence[MessageLike]) -> str:
    """获取最近一条用户消息内容（原始文本）。"""
    if not messages:
        return ""
    latest_user = next(
        (msg for msg in reversed(messages) if getattr(msg, "role", "") == "user"),
        messages[-1],
    )
    return getattr(latest_user, "content", "") or ""


def _ensure_chat_session(
    session_id: str,
    user_id: int,
    title: str,
    last_domain: str,
) -> None:
    """在首轮对话时创建会话记录（若已存在则仅更新必要字段）。"""
    try:
        app_id = os.getenv("CHAT_APP_ID", "default")
        with session_scope() as session:
            ChatSessionsDAO.ensure_session(
                session=session,
                session_id=session_id,
                user_id=str(user_id),
                title=title,
                last_domain=last_domain,
                app_id=app_id,
            )
    except Exception as exc:
        logger.warning("创建/更新 chat_sessions 失败: %s", exc)


def _resolve_prompt_template(domain_id: str):
    """根据 domain_id 获取可用的 Prompt 模板（含兜底）。"""
    with session_scope() as session:
        domain_meta = AgentDomainsDAO.get_by_domain_id(session, domain_id)
        version = domain_meta.default_prompt_version if domain_meta else None

        template = None
        if version:
            template = PromptTemplatesDAO.get_by_domain_version(session, domain_id, version)
        if template is None:
            template = PromptTemplatesDAO.get_default_by_domain(session, domain_id)

        if template is None and domain_id != "general":
            domain_meta = AgentDomainsDAO.get_by_domain_id(session, "general")
            version = domain_meta.default_prompt_version if domain_meta else None
            if version:
                template = PromptTemplatesDAO.get_by_domain_version(
                    session, "general", version
                )
            if template is None:
                template = PromptTemplatesDAO.get_default_by_domain(session, "general")

        return template


def _build_domain_hint(domain_id: str) -> str:
    """构建领域关键词，用于关键词拼接重写。"""
    with session_scope() as session:
        domain_meta = AgentDomainsDAO.get_by_domain_id(session, domain_id)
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
    try:
        template = _resolve_prompt_template(domain_id)
    except Exception as exc:
        logger.warning("读取 prompt_templates 失败，使用兜底 system_prompt: %s", exc)
        return "You are a helpful assistant.", "{{input}}", [], []

    if template and template.system_prompt:
        tools = template.tools or []
        mcp_servers = template.mcp_servers or []
        user_template = template.user_template or "{{input}}"
        return template.system_prompt, user_template, tools, mcp_servers
    return "You are a helpful assistant.", "{{input}}", [], []


def _build_history_snapshot(messages: Sequence[MessageLike], limit: int = 5) -> list[str]:
    """构造用于 Prompt 的最近 N 轮历史快照。"""
    if not messages:
        return []
    snapshot: list[str] = []
    for msg in messages[-limit:]:
        role = getattr(msg, "role", "")
        content = getattr(msg, "content", "")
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
    blocks.append(
        "### 任务指令\n"
        "请结合以下提供的【参考资料】与【近期对话】回答用户的【当前问题】。\n"
        "1. 如果【近期对话】中用户提到了特定的偏好、禁忌或之前讨论过的细节，回答时必须优先参考这些细节。\n"
        "2. 若【参考资料】与【近期对话】的最新事实冲突，请以【参考资料】为准，但需委婉说明原因。"
    )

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


def _is_manus_enabled(force_enable: bool = False) -> bool:
    """是否启用 manus 编排链路。"""
    if force_enable:
        return True
    return os.getenv("MANUS_ORCHESTRATION_ENABLED", "0").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _generate_with_manus_orchestration(
    *,
    orchestration_goal: str,
    system_prompt: str,
    user_prompt: str,
    runtime_tools: list,
    session_id: str,
    event_sink: ManusEventSink | None = None,
    force_enable: bool = False,
    cancel_event: Event | None = None,
) -> tuple[str, dict | None]:
    """通过 manus MVP 循环生成回答；失败时返回空字符串并由上层回退。"""
    if not _is_manus_enabled(force_enable=force_enable):
        return "", None

    goal = (orchestration_goal or "").strip() or "回答用户问题"
    step_max_rounds = max(1, int(os.getenv("CHAT_TOOL_MAX_ROUNDS", "2")))
    try:
        step_runner = build_chat_step_runner(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            tool_specs=runtime_tools,
            session_id=session_id,
            max_rounds=step_max_rounds,
        )
        state = run_manus_cycle(
            goal=goal,
            step_runner=step_runner,
            config=OrchestrationConfig.from_env(),
            available_tools=runtime_tools,
            event_sink=event_sink,
            cancel_event=cancel_event,
        )
        plan_payload = build_cycle_plan_payload(state)
        if state.status == CycleStatus.COMPLETED and state.final_answer.strip():
            logger.info(
                "manus orchestration completed: session_id=%s rounds=%d steps=%d",
                session_id,
                state.round_index,
                len(state.plan.steps),
            )
            return state.final_answer, plan_payload

        if state.status == CycleStatus.NEEDS_USER_INPUT:
            logger.info(
                "manus orchestration needs user input: session_id=%s reason=%s",
                session_id,
                state.failure_reason,
            )
            return state.failure_reason.strip(), plan_payload

        logger.warning(
            "manus orchestration not completed: session_id=%s status=%s reason=%s",
            session_id,
            state.status.value,
            state.failure_reason,
        )
        return "", plan_payload
    except Exception as exc:
        logger.warning("manus orchestration failed, fallback to single-shot: %s", exc)
    return "", None

def handle_chat(
    user_id: int,
    session_id: str,
    messages: Sequence[MessageLike],
    domain: str = "default",
    manus_event_sink: ManusEventSink | None = None,
    force_manus: bool = False,
    manus_cancel_event: Event | None = None,
    force_new_intent: bool = False,
) -> ChatHandleResult:
    """处理聊天请求（封装到业务处理方法）。"""
    logger.info(
        "handle_chat start: session_id=%s user_id=%s messages=%d",
        session_id,
        user_id,
        len(messages),
    )
    # 提取最新用户消息（用于会话标题与消息落库）
    latest_user_content = _get_latest_user_content(messages)

    # 1) 语义拉力算法返回 domain_id / current_vector / s_inertia
    (
        domain_id,
        current_vector,
        s_inertia,
        s_offset,
        route_type,
        reason,
    ) = resolve_domain_for_chat(user_id, session_id, messages, domain=domain)
    logger.info(
        "domain resolved: domain_id=%s s_inertia=%s s_offset=%s route=%s",
        domain_id,
        s_inertia,
        s_offset,
        route_type,
    )

    # 用户第一次 chat 时创建会话记录（若已存在则忽略）
    _ensure_chat_session(
        session_id=session_id,
        user_id=user_id,
        title=latest_user_content,
        last_domain=domain_id,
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

    # 3) 领域关键词（用于关键词拼接重写）
    domain_hint = _build_domain_hint(domain_id)

    # 4) 构建 LLM 重写器对象（若环境变量未配置则为 None）
    rewriter = build_llm_rewriter_from_env(session_id=session_id)

    # 5) RAG 检索（查询压缩 + 领域知识 + 长期记忆）
    rewrite_result, domain_refs, memory_refs = retrieve_rag_context(
        domain_id=domain_id,
        user_id=user_id,
        messages=messages,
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
    history_snapshot = _build_history_snapshot(messages)
    user_prompt = _build_augmented_user_prompt(
        user_template=user_template,
        standalone_query=rewrite_result.standalone_query,
        domain_refs=domain_refs,
        memory_refs=memory_refs,
        history_snapshot=history_snapshot,
    )
    turn_goal = merge_orchestration_goal(
        messages=messages,
        standalone_query=rewrite_result.standalone_query,
        session_id=session_id,
        force_new_intent=force_new_intent,
    )
    logger.info(
        "turn merged: type=%s reason=%s orchestration_goal_len=%d",
        turn_goal.turn_type,
        turn_goal.reason,
        len(turn_goal.orchestration_goal),
    )
    logger.info("user_prompt built: length=%d", len(user_prompt))
    # 7) 优先尝试 manus MVP 编排；失败或未启用时回退单次生成。
    assistant_reply, manus_plan_payload = _generate_with_manus_orchestration(
        orchestration_goal=turn_goal.orchestration_goal,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        runtime_tools=runtime_tools,
        session_id=session_id,
        event_sink=manus_event_sink,
        force_enable=force_manus,
        cancel_event=manus_cancel_event,
    )
    if not assistant_reply:
        if runtime_tools:
            assistant_reply = generate_answer_with_tools(
                system_prompt,
                user_prompt,
                runtime_tools,
                session_id=session_id,
            )
        else:
            assistant_reply = generate_answer(system_prompt, user_prompt, session_id=session_id)
    assistant_reply = polish_answer_for_frontend(assistant_reply, session_id=session_id)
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
        hit_count=hit_count,
        max_score=max_score,
        doc_ids=doc_ids,
    )

    if assistant_reply:
        try:
            # 异步写入：避免主链路在 Redis/Qdrant IO 上阻塞
            _MEMORY_EXECUTOR.submit(
                _persist_assistant_reply,
                session_id,
                user_id,
                domain_id,
                latest_user_content,
                assistant_reply,
                decision_meta,
            )
        except Exception as exc:
            logger.warning("提交异步记忆写入任务失败: %s", exc)

    # 9) 将中间变量封装成上下文实体，避免多返回值
    context = ChatContext(
        domain_id=domain_id,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        tools=tools,
        mcp_servers=mcp_servers,
        current_vector=list(current_vector),
        s_inertia=s_inertia,
        s_offset=s_offset,
        rewrite_strategy=rewrite_result.strategy,
        standalone_query=rewrite_result.standalone_query,
        orchestration_goal=turn_goal.orchestration_goal,
        turn_type=turn_goal.turn_type,
        rag_docs=domain_refs,
        memory_docs=memory_refs,
        domain_hint=domain_hint,
        assistant_reply=assistant_reply,
        decision_meta=decision_meta,
        manus_plan=manus_plan_payload,
    )
    return ChatHandleResult(
        session_id=session_id,
        user_id=user_id,
        message_count=len(messages),
        context=context,
    )
