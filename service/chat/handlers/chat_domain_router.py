"""聊天业务处理：语义路由 + 双轨存储（从 handle_chat 抽出）。"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
from pathlib import Path
from typing import Protocol, Sequence

from dotenv import load_dotenv

from algorithm.semantic_pull_router import RouterConfig, SemanticPullRouter
from dao.agent_domains_dao import AgentDomain, AgentDomainsDAO
from dao.db import session_scope
from sqlalchemy import select
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from service.common.langchain_factory import build_chat_llm
from service.common.langfuse_integration import build_langchain_invoke_config
from service.common.embedding_provider import get_embedding
from service.common.redis_pool import get_redis_clients, reset_redis_clients
from service.chat.store import memory_store, semantic_store
from service.chat.store.ttl_config import (
    get_history_ttl_seconds,
    get_state_ttl_seconds,
)
from service.common.vector_search import search_global_match
from tool.InputNormalizer import SmartInputNormalizer


class MessageLike(Protocol):
    role: str
    content: str


logger = logging.getLogger(__name__)
ROOT_DIR = Path(__file__).resolve().parents[3]
load_dotenv(ROOT_DIR / ".env", override=False)


def _normalize_latest_user_message(
    messages: Sequence[MessageLike],
    domain: str = "default",
) -> tuple[str, MessageLike | None]:
    """取最近一条用户消息并进行归一化。"""
    if not messages:
        return "", None

    latest_user = next(
        (msg for msg in reversed(messages) if msg.role == "user"),
        messages[-1],
    )
    normalizer = SmartInputNormalizer()
    return normalizer.normalize(latest_user.content, domain=domain), latest_user


def _hash_embedding(text: str, dim: int = 128) -> list[float]:
    """生成轻量级哈希向量（作为 Embedding 的兜底）。

    - 仅用于 Embedding 服务不可用时的 fallback
    - 无需外部依赖，性能稳定但语义精度较低
    """
    tokens = text.split()
    if not tokens:
        return []
    vec = [0.0] * dim
    for token in tokens:
        digest = hashlib.md5(token.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] % 2 == 0) else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        return vec
    return [v / norm for v in vec]


def resolve_domain_for_chat(
    user_id: int,
    session_id: str,
    messages: Sequence[MessageLike],
    domain: str = "default",
) -> tuple[str, list[float], float | None, float | None, str, str]:
    """处理聊天请求并返回解析后的 domain_id、current_vector 和 s_inertia。

    双轨存储 + 语义拉力路由：
    1) 语义轨道（Hash）：agent:session:{id}:state
       - last_v / current_domain / last_ts / turn_count / last_route
    2) 记忆轨道（List）：agent:session:{id}:history
       - 保存原始 role/content，供 Prompt 与 UI 使用
    """
    _ = user_id
    # 1) 归一化输入（只对最近一条用户消息）
    normalized, latest_msg = _normalize_latest_user_message(messages, domain=domain)
    if not normalized:
        return domain or "general", [], None, None, "NO_CACHE", "empty_input"

    # 2) 初始化 Redis 客户端 + 读取语义状态（断连时重连后重试一次）
    redis_semantic = None
    redis_memory = None
    state = semantic_store.SemanticState(None, None, None, None, None)
    for attempt in range(2):
        try:
            redis_semantic, redis_memory = get_redis_clients()
            state = semantic_store.load_state(redis_semantic, session_id)
            break
        except Exception as exc:
            if attempt == 0:
                logger.warning("读取语义状态失败，重连 Redis 后重试一次: %s", exc)
                reset_redis_clients()
                continue
            logger.warning("读取语义状态失败，降级为空状态: %s", exc)
            redis_semantic = None
            redis_memory = None
            state = semantic_store.SemanticState(None, None, None, None, None)
            break

    # 4) 生成当前输入【最近一句话的向量】向量（优先真实 Embedding，失败则回退到 hashing）
    try:
        current_vector = get_embedding(normalized, session_id=session_id)
        if not current_vector:
            raise RuntimeError("embedding 为空")
    except Exception as exc:
        logger.warning("Embedding 服务不可用，使用 hashing 向量兜底: %s", exc)
        raw_dim = str(os.getenv("VECTOR_SEARCH_DIM", "768")).strip()
        try:
            embedding_dim = int(raw_dim)
        except Exception:
            embedding_dim = 768
        if embedding_dim <= 0:
            embedding_dim = 768
        current_vector = _hash_embedding(normalized, dim=embedding_dim)

    # 5) 全局缓存强命中（Redis）与向量库 Top1（Qdrant）
    # 初始化语义拉力路由器（使用默认阈值配置）
    router = SemanticPullRouter(RouterConfig())
    # 全局缓存命中结果（用于“强命中”直接路由）
    global_domain = None
    global_confidence = None
    try:
        # 从 Redis 读取全局缓存 做一层关键词匹配

        # 计算全局缓存 key（基于归一化输入的 MD5）
        global_key = router.global_cache_key(normalized)
        # 从 Redis 读取全局缓存内容（可能为空）
        global_cache = (redis_memory.hgetall(global_key) if redis_memory is not None else {}) or {}
        # 读取缓存里的 domain_id
        global_domain = global_cache.get("domain_id")
        # 读取缓存里的 confidence（若存在则转 float）
        if "confidence" in global_cache:
            global_confidence = float(global_cache["confidence"])
    except Exception as exc:
        # 读取失败不影响主链路，直接跳过强命中逻辑
        logger.warning("读取全局缓存失败，跳过强命中: %s", exc)

    try:
        # 访问向量库获取全局 top1 匹配（用于计算偏移 s_offset）
        global_match = search_global_match(current_vector,"domain")
    except Exception as exc:
        # 向量库异常时，降级为无 global_match
        logger.warning("向量库检索失败，跳过 global_match: %s", exc)
        global_match = None

    # 6) 语义拉力路由决策
    decision = router.decide(
        session_id=session_id,
        norm_input=normalized,
        current_vector=current_vector,
        session_vector=state.last_vector,
        session_domain=state.current_domain,
        global_match=global_match,
        global_cache_domain=global_domain,
        global_cache_confidence=global_confidence,
    )

    # 6.05) 兜底策略为 LLM 仲裁时，尝试用 LLM 在现有域里做选择
    llm_domain_id = None
    llm_reason = None
    if decision.route_type == "LLM_ARBITER":
        try:
            llm_domain_id = _llm_arbiter_domain(
                normalized=normalized,
                session_id=session_id,
            )
            if llm_domain_id:
                llm_reason = "llm_arbiter"
        except Exception as exc:
            logger.warning("LLM 仲裁失败，继续兜底: %s", exc)

    # 6.05) 解析 domain 并做默认回填（优先 LLM 结果，其次决策域，其次会话域，最后 general）
    # - 目标：拿到 domain 元信息（routing_config / default_prompt_version）
    # - 若目标域不存在，则回退到 general
    resolved_domain_id = (
        llm_domain_id or decision.domain_id or state.current_domain or domain or "general"
    )
    domain_meta = None
    try:
        with session_scope() as session:
            domain_meta = AgentDomainsDAO.get_by_domain_id(session, resolved_domain_id)
            if domain_meta is None and resolved_domain_id != "general":
                domain_meta = AgentDomainsDAO.get_by_domain_id(session, "general")
                if domain_meta is not None:
                    resolved_domain_id = "general"
    except Exception as exc:
        logger.warning("读取 domain 元信息失败，使用兜底 domain: %s", exc)
        if not resolved_domain_id:
            resolved_domain_id = "general"

    # 预留：未来用于向量检索/Prompt 组装
    # _routing_config = domain_meta.routing_config if domain_meta else None
    # _default_prompt_version = (
    #     domain_meta.default_prompt_version if domain_meta else None
    # )
    # _ = (_routing_config, _default_prompt_version)

    # 6.1) 全局意图写入（规则1）
    # 条件：s_offset >= 0.95 且 s_inertia <= 0.70
    # s_offset：偏移
    # s_inertia：惯性
    # confidence：置信度
    # 说明：
    # - 仅在置信度更高时覆盖（避免低质量污染）
    # - 只写入 domain_id 与 confidence（此处表示“全局意图置信度”）
    if global_match and decision.offset is not None and decision.inertia is not None:
        # s_offset >= 0.95 & & s_inertia <= 0.70
        # 或者
        # s_offset >= 0.90 且 LLM仲裁“独立意图”再写  todo-fengyue 目前判断先写死后续优化
        if decision.offset >= 0.95 and decision.inertia <= 0.70:
            try:
                global_key = router.global_cache_key(normalized)
                existing = (redis_memory.hgetall(global_key) if redis_memory is not None else {}) or {}
                existing_conf = None
                if "confidence" in existing:
                    try:
                        existing_conf = float(existing["confidence"])
                    except (TypeError, ValueError):
                        existing_conf = None
                if existing_conf is None or decision.offset > existing_conf:
                    if redis_memory is not None:
                        redis_memory.hset(
                            global_key,
                            mapping={
                                "domain_id": global_match.domain_id,
                                "confidence": f"{decision.offset:.6f}",
                            },
                        )
                        redis_memory.expire(global_key, 7 * 24 * 3600)
            except Exception as exc:
                logger.warning("写入全局意图缓存失败: %s", exc)

    # 7) 写入语义轨道（last_v / current_domain / last_ts / turn_count / last_route）
    try:
        decay_current = float(os.getenv("CHAT_DECAY_CURRENT", "0.7"))
        decay_prev = float(os.getenv("CHAT_DECAY_PREV", "0.3"))
        decay = (decay_current, decay_prev)
        state_ttl = get_state_ttl_seconds()
        turn_count = (state.turn_count or 0) + 1
        if redis_semantic is not None:
            semantic_store.save_state(
                redis_semantic,
                session_id,
                current_vector=current_vector,
                current_domain=resolved_domain_id,
                turn_count=turn_count,
                last_route=decision.route_type,
                decay=decay,
                ttl_seconds=state_ttl,
            )
    except Exception as exc:
        logger.warning("写入语义轨道失败，跳过缓存更新: %s", exc)

    # 8) 写入记忆轨道（仅保存用户输入）
    if latest_msg is not None:
        try:
            history_max = int(os.getenv("CHAT_HISTORY_MAX", "10"))
            history_ttl = get_history_ttl_seconds()
            if redis_memory is not None:
                memory_store.append_message(
                    redis_memory,
                    session_id=session_id,
                    role=latest_msg.role,
                    content=latest_msg.content,
                    max_len=history_max,
                    ttl_seconds=history_ttl,
                    dedupe_consecutive=True,
                )
        except Exception as exc:
            logger.warning("写入记忆轨道失败，跳过历史保存: %s", exc)

    reason = llm_reason or decision.reason
    return (
        resolved_domain_id,
        list(current_vector),
        decision.inertia,
        decision.offset,
        decision.route_type,
        reason,
    )


def _list_active_domains() -> list[tuple[str, str, str | None]]:
    """读取当前可用域列表（domain_id, domain_name, description）。"""
    with session_scope() as session:
        result = session.execute(
            select(AgentDomain)
            .where(AgentDomain.is_active.is_(True))
            .order_by(AgentDomain.priority.desc(), AgentDomain.id.asc())
        )
        domains = list(result.scalars().all())
    return [(item.domain_id, item.domain_name, item.description) for item in domains]


def _extract_domain_id(raw_text: str) -> str:
    """从 LLM 输出中提取 domain_id。"""
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return ""

    # 尝试解析 JSON 输出
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            domain_value = data.get("domain_id")
            if isinstance(domain_value, str):
                return domain_value.strip()
    except Exception:
        pass

    # 普通文本：取第一行，允许 "domain_id: xxx"
    first_line = cleaned.splitlines()[0].strip()
    if ":" in first_line:
        first_line = first_line.split(":", 1)[1].strip()
    return first_line.strip("`\"' ").strip()


def _llm_arbiter_domain(normalized: str, session_id: str) -> str | None:
    """兜底策略：使用 LLM 在现有 domain 列表中做选择。"""
    if not normalized:
        return None

    domains = _list_active_domains()
    if not domains:
        return None

    domain_ids = {item[0] for item in domains}
    lines = []
    for domain_id, domain_name, desc in domains:
        desc_text = f" - {desc}" if desc else ""
        lines.append(f"- {domain_id}: {domain_name}{desc_text}")

    system_prompt = (
        "你是路由分类器，只能从给定 domain_id 列表中选择一个最匹配的域。"
        "如果无法判断，返回 general。仅输出 domain_id。"
    )
    user_prompt = (
        f"用户问题：{normalized}\n"
        "可选域：\n"
        f"{chr(10).join(lines)}\n"
        "请输出最匹配的 domain_id："
    )

    provider = os.getenv("ROUTER_LLM_PROVIDER", "").strip().lower()
    if not provider:
        provider = os.getenv("REWRITE_PROVIDER", "openai").strip().lower()

    if provider == "deepseek":
        api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        base_url = os.getenv("DEEPSEEK_BASE_URL", "").strip() or None
        model = os.getenv("ROUTER_LLM_MODEL", "").strip() or os.getenv(
            "DEEPSEEK_MODEL", "deepseek-chat"
        )
    else:
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
        model = os.getenv("ROUTER_LLM_MODEL", "").strip() or os.getenv(
            "OPENAI_MODEL", "gpt-4o-mini"
        )

    if not api_key:
        return None

    llm = build_chat_llm(
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=0.0,
        max_tokens=16,
        session_id=session_id,
    )
    if llm is None:
        return None

    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", system_prompt),
            ("user", "{user_prompt}"),
        ]
    )
    chain = prompt | llm | StrOutputParser()
    config = build_langchain_invoke_config(session_id=session_id)
    content = chain.invoke({"user_prompt": user_prompt}, config=config) or ""
    candidate = _extract_domain_id(content)
    if candidate in domain_ids:
        return candidate
    return None
