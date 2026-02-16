"""聊天模块 Redis 连接池与客户端管理。

目标：
- 项目启动时创建连接池
- 运行时从池中获取连接
- 保证线程安全（延迟初始化 + 全局锁）
"""
from __future__ import annotations

import os
import threading
from typing import Tuple

import redis
from dotenv import load_dotenv
from pathlib import Path


_LOCK = threading.Lock()
_CLIENTS: Tuple[redis.Redis, redis.Redis] | None = None

ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env", override=False)


def _build_pool(decode_responses: bool) -> redis.ConnectionPool:
    """构建 Redis 连接池。

    - decode_responses=False：用于二进制向量读写
    - decode_responses=True：用于字符串/JSON
    """
    url = os.getenv("REDIS_URL", "").strip()
    if url:
        return redis.ConnectionPool.from_url(url, decode_responses=decode_responses)

    host = os.getenv("REDIS_HOST", "192.168.1.25")
    port = int(os.getenv("REDIS_PORT", "6379"))
    password = os.getenv("REDIS_PASSWORD", "myredisscret")
    db = int(os.getenv("REDIS_DB", "0"))
    return redis.ConnectionPool(
        host=host,
        port=port,
        password=password,
        db=db,
        decode_responses=decode_responses,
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


# 在模块加载时预创建连接池（不主动建立网络连接）。
# redis-py 会在第一次实际命令时才建立 TCP 连接。
_CLIENTS = _init_clients()
