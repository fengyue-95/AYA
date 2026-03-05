"""记忆轨道存储（消息历史）。

职责边界：
- 仅保存原始消息文本（role/content）
- 供 Prompt 拼接与 UI 展示使用
- 不参与语义路由计算

存储结构：
- Key: agent:session:{session_id}:history
- Type: Redis List（LPUSH + LTRIM）
"""
from __future__ import annotations

import json
from typing import Optional


def history_key(session_id: str) -> str:
    """生成消息历史 List 的 Redis Key。"""
    return f"agent:session:{session_id}:history"


def append_message(
    client,
    session_id: str,
    role: str,
    content: str,
    max_len: int = 10,
    ttl_seconds: Optional[int] = None,
    dedupe_consecutive: bool = False,
) -> None:
    """追加消息到历史列表，并裁剪窗口。

    - 使用 LPUSH 写入，LTRIM 保持固定窗口大小
    - 支持设置 TTL，便于会话级回收
    - 窗口大小由上层配置控制，避免内存无限增长
    """
    key = history_key(session_id)
    payload = json.dumps({"role": role, "content": content}, ensure_ascii=False)
    if dedupe_consecutive:
        try:
            latest = client.lindex(key, 0)
            if isinstance(latest, bytes):
                latest = latest.decode("utf-8", errors="ignore")
            if latest == payload:
                if ttl_seconds and ttl_seconds > 0:
                    client.expire(key, ttl_seconds)
                return
        except Exception:
            # 去重失败不影响正常写入
            pass
    client.lpush(key, payload)
    if max_len > 0:
        client.ltrim(key, 0, max_len - 1)
    if ttl_seconds and ttl_seconds > 0:
        client.expire(key, ttl_seconds)
