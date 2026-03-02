"""Manus run 事件持久化（Redis）。

职责：
- 为 WebSocket run 事件提供“进程外”持久化历史；
- 支持按 `run_id + seq` 回放，服务重启后仍可补事件；
- 仅负责存储，不参与业务编排。
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from typing import Any

import redis

from service.common.redis_pool import get_redis_clients, reset_redis_clients

logger = logging.getLogger(__name__)
_RETRYABLE_REDIS_ERRORS = (redis.exceptions.ConnectionError, redis.exceptions.TimeoutError, OSError)


def _env_bool(name: str, default: bool) -> bool:
    """读取布尔环境变量。"""
    raw = str(os.getenv(name, "")).strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return default


def _env_int(name: str, default: int, minimum: int) -> int:
    """读取整型环境变量并做下限保护。"""
    raw = str(os.getenv(name, "")).strip()
    if not raw:
        return max(minimum, default)
    try:
        value = int(raw)
    except Exception:
        return max(minimum, default)
    return max(minimum, value)


_PERSIST_ENABLED = _env_bool("MANUS_RUN_EVENT_PERSIST_ENABLED", True)
_EVENT_HISTORY_LIMIT = _env_int("MANUS_RUN_EVENT_HISTORY_LIMIT", 4000, 100)
_EVENT_RETAIN_SECONDS = _env_int("MANUS_RUN_EVENT_RETAIN_SECONDS", 60000, 60)
_EVENT_REPLAY_LIMIT = _env_int("MANUS_RUN_EVENT_REPLAY_LIMIT", 4000, 100)


@dataclass(frozen=True)
class PersistedRunMeta:
    """Redis 中持久化的 run 元信息。"""

    run_id: str
    session_id: str
    user_id: int
    seq: int
    status: str
    terminal_emitted: bool
    updated_at: int


def _meta_key(run_id: str) -> str:
    return f"manus:run:{run_id}:meta"


def _events_key(run_id: str) -> str:
    return f"manus:run:{run_id}:events"


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _get_redis_text_client():
    """获取文本 Redis 客户端；不可用时返回 None。"""
    if not _PERSIST_ENABLED:
        return None
    try:
        _, client_text = get_redis_clients()
        return client_text
    except Exception as exc:
        logger.warning("manus run store disabled, redis unavailable: err=%s", exc)
        return None


def _redis_text_call_with_retry(fn, *, op_name: str):
    """执行 Redis 文本客户端调用，断连时重连后重试一次。"""
    for attempt in range(2):
        client = _get_redis_text_client()
        if client is None:
            return None
        try:
            return fn(client)
        except _RETRYABLE_REDIS_ERRORS as exc:
            if attempt == 0:
                logger.warning("%s redis connection lost, reconnect and retry once: %s", op_name, exc)
                reset_redis_clients()
                continue
            logger.warning("%s redis unavailable after retry: %s", op_name, exc)
            return None


def persist_run_init(run_id: str, session_id: str, user_id: int, status: str = "running") -> None:
    """初始化 run 元信息。"""
    now = int(time.time())
    meta = {
        "run_id": str(run_id or ""),
        "session_id": str(session_id or ""),
        "user_id": str(int(user_id)),
        "seq": "0",
        "status": str(status or "running"),
        "terminal_emitted": "0",
        "updated_at": str(now),
    }

    def _op(client):
        meta_key = _meta_key(run_id)
        events_key = _events_key(run_id)
        client.hset(meta_key, mapping=meta)
        client.expire(meta_key, _EVENT_RETAIN_SECONDS)
        client.expire(events_key, _EVENT_RETAIN_SECONDS)

    try:
        _redis_text_call_with_retry(_op, op_name="persist_run_init")
    except Exception as exc:
        logger.warning("persist_run_init failed: run_id=%s err=%s", run_id, exc)


def persist_run_event(
    envelope: dict[str, Any],
    *,
    status: str,
    terminal_emitted: bool,
) -> None:
    """持久化单条事件并更新 run 元信息。"""
    run_id = str((envelope or {}).get("run_id") or "").strip()
    if not run_id:
        return
    seq = max(0, _safe_int((envelope or {}).get("seq"), default=0))
    now = int(time.time())
    meta_key = _meta_key(run_id)
    events_key = _events_key(run_id)
    payload = json.dumps(envelope or {}, ensure_ascii=False, separators=(",", ":"))

    def _op(client):
        client.zadd(events_key, {payload: float(seq)})
        # 仅保留最近 N 条，避免无限增长。
        zsize = int(client.zcard(events_key) or 0)
        overflow = zsize - _EVENT_HISTORY_LIMIT
        if overflow > 0:
            client.zremrangebyrank(events_key, 0, overflow - 1)
        client.hset(
            meta_key,
            mapping={
                "run_id": run_id,
                "session_id": str((envelope or {}).get("session_id") or ""),
                "seq": str(seq),
                "status": str(status or "running"),
                "terminal_emitted": "1" if terminal_emitted else "0",
                "updated_at": str(now),
            },
        )
        client.expire(meta_key, _EVENT_RETAIN_SECONDS)
        client.expire(events_key, _EVENT_RETAIN_SECONDS)

    try:
        _redis_text_call_with_retry(_op, op_name="persist_run_event")
    except Exception as exc:
        logger.warning("persist_run_event failed: run_id=%s seq=%s err=%s", run_id, seq, exc)


def load_run_meta(run_id: str) -> PersistedRunMeta | None:
    """读取 run 元信息。"""
    run_id = str(run_id or "").strip()
    if not run_id:
        return None

    def _op(client):
        return client.hgetall(_meta_key(run_id)) or {}

    try:
        raw = _redis_text_call_with_retry(_op, op_name="load_run_meta") or {}
    except Exception as exc:
        logger.warning("load_run_meta failed: run_id=%s err=%s", run_id, exc)
        return None
    if not raw:
        return None
    return PersistedRunMeta(
        run_id=run_id,
        session_id=str(raw.get("session_id", "") or ""),
        user_id=_safe_int(raw.get("user_id"), default=0),
        seq=_safe_int(raw.get("seq"), default=0),
        status=str(raw.get("status", "") or "running"),
        terminal_emitted=str(raw.get("terminal_emitted", "0")) in {"1", "true", "True"},
        updated_at=_safe_int(raw.get("updated_at"), default=0),
    )


def load_run_events_after(
    run_id: str,
    after_seq: int,
    *,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """读取 `seq > after_seq` 的事件列表。"""
    run_id = str(run_id or "").strip()
    if not run_id:
        return []
    max_items = _EVENT_REPLAY_LIMIT if limit is None else max(1, int(limit))

    def _op(client):
        return client.zrangebyscore(
            _events_key(run_id),
            f"({int(max(0, after_seq))}",
            "+inf",
            start=0,
            num=max_items,
        )

    try:
        raw_items = _redis_text_call_with_retry(_op, op_name="load_run_events_after") or []
    except Exception as exc:
        logger.warning("load_run_events_after failed: run_id=%s after_seq=%s err=%s", run_id, after_seq, exc)
        return []

    events: list[dict[str, Any]] = []
    for item in raw_items or []:
        try:
            payload = json.loads(item)
        except Exception:
            continue
        if isinstance(payload, dict):
            events.append(payload)
    # Redis zset 本身已按 score 排序，这里再做一次稳妥排序。
    events.sort(key=lambda x: int(x.get("seq", 0) or 0))
    return events
