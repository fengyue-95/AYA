"""Redis 会话级存储服务（短期历史/语义轨道/全局缓存/运行态）。

主要调用入口：
1) service/chat/chat.py
   - _persist_assistant_reply -> append_history_message
   - _load_session_runtime_state -> load_runtime_state_with_retry
   - _persist_session_runtime_state -> save_runtime_state_with_retry
2) service/chat/handlers/chat_domain_router.py
   - resolve_domain_for_chat
   - 读取语义状态: load_semantic_state_with_retry
   - 写回语义状态: save_semantic_state_with_retry
   - 读写全局意图缓存: load_global_cache_hash / set_global_cache_hash
   - 记录用户短期消息: append_history_message

涉及 Redis Key/字段：
1) 记忆轨道（List）
   - key: agent:session:{session_id}:history
   - value: {"role": "...", "content": "..."}
2) 语义轨道（Hash）
   - key: agent:session:{session_id}:state
   - fields: current_domain, last_v, last_ts, turn_count, last_route
3) 运行态（String JSON）
   - key: agent:session:{session_id}:runtime
   - json fields: conversation_mode, last_run_status, base_goal, awaiting_slots,
     asked_slots, resolved_slots, last_failure_reason, version, updated_at
4) 全局意图缓存（Hash）
   - key: 由 router.global_cache_key(...) 计算
   - fields: domain_id, confidence
"""
from __future__ import annotations

import logging
from typing import Any, Callable

from backend.service.chat.store import memory_store, semantic_store
from backend.service.chat.store.runtime_state import SessionRuntimeState, load_runtime_state, save_runtime_state
from backend.service.common.redis_pool import get_redis_clients, reset_redis_clients

logger = logging.getLogger(__name__)


def _with_redis_clients_retry(
    fn: Callable[[Any, Any], Any],
    *,
    op_name: str,
    retry: int = 1,
) -> Any:
    """统一 Redis 调用重试包装。

    行为：
    - 从 redis_pool 获取 binary/text 双客户端；
    - 失败时 reset 连接并按 retry 次数重试；
    - 最终异常向上抛出，由上层决定降级策略。
    """
    attempts = max(1, int(retry) + 1)
    for attempt in range(attempts):
        try:
            redis_binary, redis_text = get_redis_clients()
            return fn(redis_binary, redis_text)
        except Exception as exc:
            if attempt + 1 >= attempts:
                raise
            logger.warning("%s redis failed, reconnect and retry: %s", op_name, exc)
            reset_redis_clients()


def append_history_message(
    *,
    session_id: str,
    role: str,
    content: str,
    max_len: int = 10,
    ttl_seconds: int | None = None,
    dedupe_consecutive: bool = False,
) -> None:
    """写入会话短期消息历史。

    调用入口：
    - service/chat/chat.py::_persist_assistant_reply
    - service/chat/handlers/chat_domain_router.py::resolve_domain_for_chat

    操作数据：
    - key: agent:session:{session_id}:history
    - list item: {"role": role, "content": content}
    - 附加行为: LTRIM(max_len) + EXPIRE(ttl_seconds) + 可选相邻去重
    """

    def _op(_redis_binary, redis_text):
        memory_store.append_message(
            redis_text,
            session_id=session_id,
            role=role,
            content=content,
            max_len=max_len,
            ttl_seconds=ttl_seconds,
            dedupe_consecutive=dedupe_consecutive,
        )

    _with_redis_clients_retry(_op, op_name="append_history_message", retry=1)


def load_semantic_state_with_retry(session_id: str):
    """读取语义轨道状态（含断连重试）。"""

    def _op(redis_binary, _redis_text):
        return semantic_store.load_state(redis_binary, session_id)

    return _with_redis_clients_retry(_op, op_name="load_semantic_state", retry=1)


def save_semantic_state_with_retry(
    *,
    session_id: str,
    current_vector: list[float],
    current_domain: str,
    turn_count: int,
    last_route: str | None,
    decay: tuple[float, float] | None = None,
    ttl_seconds: int | None = None,
) -> None:
    """写入语义轨道状态（含断连重试）。

    调用入口：
    - service/chat/handlers/chat_domain_router.py::resolve_domain_for_chat

    操作数据：
    - key: agent:session:{session_id}:state
    - fields: current_domain, last_v, last_ts, turn_count, last_route
    - 支持 decay 混合向量与 ttl 过期
    """

    def _op(redis_binary, _redis_text):
        semantic_store.save_state(
            redis_binary,
            session_id=session_id,
            current_vector=current_vector,
            current_domain=current_domain,
            turn_count=turn_count,
            last_route=last_route,
            decay=decay,
            ttl_seconds=ttl_seconds,
        )

    _with_redis_clients_retry(_op, op_name="save_semantic_state", retry=1)


def load_global_cache_hash(global_key: str) -> dict[str, Any]:
    """读取全局意图缓存 Hash。"""

    def _op(_redis_binary, redis_text):
        return (redis_text.hgetall(global_key) or {}) if global_key else {}

    payload = _with_redis_clients_retry(_op, op_name="load_global_cache_hash", retry=1)
    return payload if isinstance(payload, dict) else {}


def set_global_cache_hash(
    *,
    global_key: str,
    mapping: dict[str, str],
    ttl_seconds: int,
) -> None:
    """写入全局意图缓存 Hash，并设置过期时间。

    调用入口：
    - service/chat/handlers/chat_domain_router.py::resolve_domain_for_chat

    操作数据：
    - key: global_key（由语义路由器计算）
    - fields: domain_id, confidence
    """

    def _op(_redis_binary, redis_text):
        redis_text.hset(global_key, mapping=mapping)
        if ttl_seconds > 0:
            redis_text.expire(global_key, ttl_seconds)

    _with_redis_clients_retry(_op, op_name="set_global_cache_hash", retry=1)


def load_runtime_state_with_retry(session_id: str) -> SessionRuntimeState:
    """读取会话运行态（含断连重试）。"""

    def _op(_redis_binary, redis_text):
        return load_runtime_state(redis_text, session_id)

    return _with_redis_clients_retry(_op, op_name="load_runtime_state", retry=1)


def save_runtime_state_with_retry(
    session_id: str,
    state: SessionRuntimeState,
    ttl_seconds: int | None = None,
) -> None:
    """保存会话运行态（含断连重试）。

    调用入口：
    - service/chat/chat.py::_persist_session_runtime_state

    操作数据：
    - key: agent:session:{session_id}:runtime
    - json fields:
      conversation_mode, last_run_status, base_goal, awaiting_slots,
      asked_slots, resolved_slots, last_failure_reason, version, updated_at
    """

    def _op(_redis_binary, redis_text):
        save_runtime_state(
            redis_text,
            session_id=session_id,
            state=state,
            ttl_seconds=ttl_seconds,
        )

    _with_redis_clients_retry(_op, op_name="save_runtime_state", retry=1)
