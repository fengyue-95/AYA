"""Redis 客户端创建与配置加载。

注意：
1) 本目录名是 `redis`，但不要把它当作 Python 包导入（避免与 redis-py 冲突）。
2) 本文件作为脚本或被显式路径加载时，`import redis` 会正确指向 redis-py。
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import redis
from dotenv import load_dotenv


@dataclass
class RedisConfig:
    """Redis 连接配置。"""

    host: str
    port: int
    password: str | None
    db: int
    decode_responses: bool = True


def load_redis_config() -> RedisConfig:
    """从环境变量读取 Redis 配置，提供合理默认值。"""
    # 确保从项目根目录读取 .env
    root_dir = Path(__file__).resolve().parents[1]
    load_dotenv(root_dir / ".env", override=False)

    url = os.getenv("REDIS_URL", "").strip()
    if url:
        # 使用 URL 时，其它字段由 redis-py 解析
        # 这里仍保留字段以便调用方使用
        return RedisConfig(host="", port=0, password=None, db=0)

    host = os.getenv("REDIS_HOST", "192.168.1.25")
    port = int(os.getenv("REDIS_PORT", "6379"))
    password = os.getenv("REDIS_PASSWORD", "myredisscret")
    db = int(os.getenv("REDIS_DB", "0"))
    return RedisConfig(host=host, port=port, password=password, db=db)


def create_redis_client(config: RedisConfig | None = None) -> redis.Redis:
    """创建 Redis 客户端实例。"""
    url = os.getenv("REDIS_URL", "").strip()
    if url:
        return redis.Redis.from_url(url, decode_responses=True)

    config = config or load_redis_config()
    return redis.Redis(
        host=config.host,
        port=config.port,
        password=config.password,
        db=config.db,
        decode_responses=config.decode_responses,
    )
