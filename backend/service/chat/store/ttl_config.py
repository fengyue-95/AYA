"""会话 Redis Key 过期时间配置。

统一管理以下 key 的 TTL（单位：秒）：
- agent:session:{session_id}:history
- agent:session:{session_id}:runtime
- agent:session:{session_id}:state
"""

from __future__ import annotations

import os


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    """读取整型环境变量并做下限保护。"""
    raw = str(os.getenv(name, str(default))).strip()
    try:
        value = int(raw)
    except Exception:
        value = default
    return max(minimum, value)


def get_history_ttl_seconds() -> int:
    """history key 过期时间：agent:session:{id}:history。"""
    return _env_int("CHAT_HISTORY_TTL", default=180000, minimum=60)


def get_runtime_ttl_seconds() -> int:
    """runtime key 过期时间：agent:session:{id}:runtime。"""
    return _env_int("CHAT_RUNTIME_STATE_TTL", default=180000, minimum=60)


def get_state_ttl_seconds() -> int:
    """state key 过期时间：agent:session:{id}:state。"""
    return _env_int("CHAT_SEMANTIC_STATE_TTL", default=180000, minimum=60)

