"""Redis 运行事件存储服务（Manus run event store）。

主要调用入口：
1) api/manus_ws.py
   - run.start 初始化: persist_run_init
   - 每条事件落盘: persist_run_event
   - run.resume 回放: load_run_meta / load_run_events_after
2) api/manus_run_store.py
   - 仅做兼容层转发到本模块

涉及 Redis Key/字段：
1) run 元信息（Hash）
   - key: manus:run:{run_id}:meta
   - fields:
     run_id, session_id, user_id, seq, status, terminal_emitted, updated_at
2) run 事件流（ZSet）
   - key: manus:run:{run_id}:events
   - score: seq（递增事件序号）
   - member: 事件 envelope 的 JSON 文本

保留策略：
- 通过 _EVENT_HISTORY_LIMIT 控制单 run 事件上限；
- 通过 _EVENT_RETAIN_SECONDS 控制 meta/events TTL；
- load_run_events_after 支持 after_seq 增量回放。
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
    raw = str(os.getenv(name, "")).strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return default


def _env_int(name: str, default: int, minimum: int) -> int:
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
    """run 元信息快照（从 Redis meta hash 反序列化）。"""

    run_id: str
    session_id: str
    user_id: int
    seq: int
    status: str
    terminal_emitted: bool
    updated_at: int


def _meta_key(run_id: str) -> str:
    """构造 run 元信息 hash key。"""
    return f"manus:run:{run_id}:meta"


def _events_key(run_id: str) -> str:
    """构造 run 事件 zset key。"""
    return f"manus:run:{run_id}:events"


def _safe_int(value: Any, default: int = 0) -> int:
    """字符串/任意值安全转 int。"""
    try:
        return int(value)
    except Exception:
        return default


def _get_redis_text_client():
    """获取 text 模式 Redis 客户端（异常时返回 None）。"""
    if not _PERSIST_ENABLED:
        return None
    try:
        _, client_text = get_redis_clients()
        return client_text
    except Exception as exc:
        logger.warning("redis_run_event_service disabled, redis unavailable: err=%s", exc)
        return None


def _redis_text_call_with_retry(fn, *, op_name: str):
    """统一 Redis 文本客户端调用（断连重试一次）。"""
    for attempt in range(2):
        client = _get_redis_text_client()
        if client is None:
            return None
        try:
            return fn(client)
        except _RETRYABLE_REDIS_ERRORS as exc:
            if attempt == 0:
                logger.warning("%s redis lost, reconnect and retry once: %s", op_name, exc)
                reset_redis_clients()
                continue
            logger.warning("%s redis unavailable after retry: %s", op_name, exc)
            return None


def persist_run_init(run_id: str, session_id: str, user_id: int, status: str = "running") -> None:
    """初始化 run 元信息。

    调用入口：
    - api/manus_ws.py 在 run.accepted/run.start 阶段调用

    写入数据：
    - hash key: manus:run:{run_id}:meta
      fields: run_id, session_id, user_id, seq=0, status, terminal_emitted=0, updated_at
    - 同时刷新 meta/events 的 TTL
    """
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
    """写入一条 run 事件并同步更新元信息。

    调用入口：
    - api/manus_ws.py::_publish_event（事件分发后落盘）

    写入数据：
    1) zset manus:run:{run_id}:events
       - member: envelope json
       - score: seq
       - 超限时按 rank 删除最旧事件
    2) hash manus:run:{run_id}:meta
       - 更新: session_id, seq, status, terminal_emitted, updated_at
    """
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
    """读取 run 元信息。

    调用入口：
    - api/manus_ws.py::run.resume

    读取数据：
    - hash manus:run:{run_id}:meta
    """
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
    """按 seq 增量读取事件（seq > after_seq）。

    调用入口：
    - api/manus_ws.py::run.resume（断线补事件）

    读取数据：
    - zset manus:run:{run_id}:events
    """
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
    events.sort(key=lambda x: int(x.get("seq", 0) or 0))
    return events
