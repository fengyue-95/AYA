"""聊天模块 Redis 连接池与客户端管理。

目标：
- 项目启动时创建连接池
- 运行时从池中获取连接
- 保证线程安全（延迟初始化 + 全局锁）
"""
from __future__ import annotations

import logging
import os
import threading
from typing import Tuple

import redis
from pathlib import Path
from dotenv import load_dotenv


_LOCK = threading.Lock()
_CLIENTS: Tuple[redis.Redis, redis.Redis] | None = None
logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(REPO_ROOT / ".env", override=False)


def _env_int(name: str, default: int) -> int:
    raw = str(os.getenv(name, "")).strip()
    if not raw:
        return default
    try:
        return int(raw)
    except Exception:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = str(os.getenv(name, "")).strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return default


def _build_pool(decode_responses: bool) -> redis.ConnectionPool:
    """构建 Redis 连接池。

    - decode_responses=False：用于二进制向量读写
    - decode_responses=True：用于字符串/JSON
    """
    url = os.getenv("REDIS_URL", "").strip()
    socket_connect_timeout = _env_int("REDIS_SOCKET_CONNECT_TIMEOUT", 3)
    socket_timeout = _env_int("REDIS_SOCKET_TIMEOUT", 3)
    health_check_interval = _env_int("REDIS_HEALTH_CHECK_INTERVAL", 30)
    retry_on_timeout = _env_bool("REDIS_RETRY_ON_TIMEOUT", True)
    socket_keepalive = _env_bool("REDIS_SOCKET_KEEPALIVE", True)
    if url:
        return redis.ConnectionPool.from_url(
            url,
            decode_responses=decode_responses,
            socket_connect_timeout=socket_connect_timeout,
            socket_timeout=socket_timeout,
            health_check_interval=health_check_interval,
            retry_on_timeout=retry_on_timeout,
            socket_keepalive=socket_keepalive,
        )

    host = os.getenv("REDIS_HOST", "192.168.1.25")
    port = int(os.getenv("REDIS_PORT", "6379"))
    password = os.getenv("REDIS_PASSWORD", "")
    db = int(os.getenv("REDIS_DB", "0"))
    return redis.ConnectionPool(
        host=host,
        port=port,
        password=password,
        db=db,
        decode_responses=decode_responses,
        socket_connect_timeout=socket_connect_timeout,
        socket_timeout=socket_timeout,
        health_check_interval=health_check_interval,
        retry_on_timeout=retry_on_timeout,
        socket_keepalive=socket_keepalive,
    )


def _init_clients() -> Tuple[redis.Redis, redis.Redis]:
    """初始化两个 Redis 客户端（共享池不可读写混用）。"""
    pool_binary = _build_pool(decode_responses=False)
    pool_text = _build_pool(decode_responses=True)
    client_binary = redis.Redis(connection_pool=pool_binary)
    client_text = redis.Redis(connection_pool=pool_text)
    return client_binary, client_text


def get_redis_clients() -> Tuple[redis.Redis, redis.Redis]:
    """获取 Redis 客户端（线程安全、单例）。

    返回：
    - (binary_client, text_client)
    """
    global _CLIENTS
    if _CLIENTS is not None:
        return _CLIENTS
    with _LOCK:
        if _CLIENTS is None:
            _CLIENTS = _init_clients()
    return _CLIENTS


def reset_redis_clients() -> None:
    """断开并重建 Redis 客户端（用于断连自愈）。"""
    global _CLIENTS
    with _LOCK:
        old = _CLIENTS
        _CLIENTS = None
    if not old:
        return
    for client in old:
        try:
            client.connection_pool.disconnect(inuse_connections=True)
        except TypeError:
            client.connection_pool.disconnect()
        except Exception as exc:
            logger.debug("reset redis client disconnect failed: %s", exc)


# 在模块加载时预创建连接池（不主动建立网络连接）。
# redis-py 会在第一次实际命令时才建立 TCP 连接。
_CLIENTS = _init_clients()
