"""语义轨道存储（向量缓冲）。

职责边界：
- 只负责会话级语义状态的读写（Redis Hash）
- 不关心路由判定、不关心向量来源、不关心业务逻辑

存储结构：
- Key: agent:session:{session_id}:state
- Fields:
  - current_domain: 当前锁定的业务域
  - last_v: 最近的会话向量（二进制 float32）
  - last_ts: 最近一次写入时间戳（秒）
  - turn_count: 会话轮数（用于统计或清理策略）
  - last_route: 上一次路由决策类型（便于排查）
"""
from __future__ import annotations

from array import array
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

import time

from backend.algorithm.semantic_pull_router import RouteType

@dataclass(frozen=True)
class SemanticState:
    """会话语义状态。

    字段说明：
    - current_domain: 可能为空（尚未命中或未初始化）
    - last_vector: 可能为空（首轮或 Redis 中无向量）
    - last_ts: 秒级时间戳
    - turn_count: 会话轮数（累加）
    - last_route: 上次路由结果（GLOBAL_CACHE/SESSION_CACHE/LLM_ARBITER/NO_CACHE）
    """

    current_domain: Optional[str]
    last_vector: Optional[Sequence[float]]
    last_ts: Optional[int]
    turn_count: Optional[int]
    last_route: Optional[RouteType]


def state_key(session_id: str) -> str:
    """生成语义状态 Hash 的 Redis Key。"""
    return f"agent:session:{session_id}:state"


def encode_vector(vector: Sequence[float]) -> bytes:
    """将向量编码为 float32 bytes。

    为什么使用二进制：
    - JSON/文本存储体积大（有大量逗号与引号）
    - float32 二进制更省空间、更快
    """
    buf = array("f", vector)
    return buf.tobytes()


def decode_vector(data: bytes) -> list[float]:
    """从 float32 bytes 反序列化向量。

    注意：
    - data 必须是 bytes（若是 str 则视为异常格式）
    """
    buf = array("f")
    buf.frombytes(data)
    return list(buf)


def _apply_decay(
    current_v: Sequence[float],
    last_v: Sequence[float],
    weights: Tuple[float, float],
) -> list[float]:
    """语义衰减：current * w1 + last * w2。

    作用：
    - 平滑会话语义中心，减少短期漂移
    - 对“连续追问”更稳健
    """
    w1, w2 = weights
    if not current_v:
        return list(last_v)
    if not last_v:
        return list(current_v)
    length = min(len(current_v), len(last_v))
    return [current_v[i] * w1 + last_v[i] * w2 for i in range(length)]


def load_state(client, session_id: str) -> SemanticState:
    """读取会话语义状态。

    注意：
    - Redis decode_responses 可能被关闭，因此返回可能是 bytes
    - last_v 为二进制，需要手动 decode
    - 若 key 不存在，返回空状态

    A. 语义轨道（Vector Buffer）
        用于语义拉力计算，位置建议 Redis Hash

        Key：agent:session:{session_id}:state
        Fields：
        1、current_domain: 当前业务域
        2、last_v: 向量二进制（float32 bytes）
        3、last_ts: 更新时间戳
        4、turn_count: 对话轮数（可选）
        5、last_route: 上次路由结果

        用途
        1、每条输入都读一次 last_v
        2、每条输入都写一次 last_v（覆盖或滑动平均）

        读写顺序
        1、current_v = embedding(norm_input)
        2、读 last_v
        3、算语义拉力（inertia）
        4、立刻更新 last_v（覆盖或滑动平均）
        5、更新 current_domain（如果发生切换）

    """
    key = state_key(session_id)
    data = client.hgetall(key)
    if not data:
        return SemanticState(None, None, None, None, None)

    # 注意：Redis 客户端可能开启/关闭 decode_responses
    # - decode_responses=False 时，Hash 的字段名和值都是 bytes
    # - decode_responses=True 时，字段名和值都是 str
    # 因此这里同时兼容 bytes 与 str 两种 key

    # 读取 current_domain 字段（优先 bytes key，兼容 str key）
    # 当前锁定的业务域
    domain = data.get(b"current_domain") or data.get("current_domain")

    # 读取 last_v 二进制向量（优先 bytes key，兼容 str key）
    # 上一轮输入的 Embedding 向量（用于计算语义拉力）
    last_v_raw = data.get(b"last_v") or data.get("last_v")

    # 读取最近更新时间戳（优先 bytes key，兼容 str key）
    last_ts_raw = data.get(b"last_ts") or data.get("last_ts")

    # 读取会话轮数（优先 bytes key，兼容 str key）
    turn_count_raw = data.get(b"turn_count") or data.get("turn_count")

    # 读取上次路由结果（优先 bytes key，兼容 str key）
    last_route_raw = data.get(b"last_route") or data.get("last_route")

    current_domain = (
        domain.decode("utf-8") if isinstance(domain, (bytes, bytearray)) else domain
    )
    if isinstance(last_v_raw, str):
        last_v_raw = None
    last_vector = decode_vector(last_v_raw) if last_v_raw else None
    last_ts = int(last_ts_raw) if last_ts_raw else None
    turn_count = int(turn_count_raw) if turn_count_raw else None
    last_route = (
        last_route_raw.decode("utf-8")
        if isinstance(last_route_raw, (bytes, bytearray))
        else last_route_raw
    )
    # 仅保留合法枚举值，避免脏数据污染上游逻辑
    allowed_routes = {"GLOBAL_CACHE", "SESSION_CACHE", "LLM_ARBITER", "NO_CACHE"}
    if last_route is not None:
        last_route = str(last_route)
        if last_route not in allowed_routes:
            last_route = None
    return SemanticState(current_domain, last_vector, last_ts, turn_count, last_route)


def save_state(
    client,
    session_id: str,
    current_vector: Sequence[float],
    current_domain: Optional[str],
    turn_count: int,
    last_route: Optional[RouteType],
    decay: Optional[Tuple[float, float]] = None,
    ttl_seconds: Optional[int] = None,
) -> None:
    """保存会话语义状态。

    - 若 decay 不为空，则与上一轮向量做滑动衰减。
    - 支持设置 TTL，便于自动过期回收
    - last_route 用于排查与统计
    """
    key = state_key(session_id)
    last_v_raw = client.hget(key, b"last_v")
    if last_v_raw is None:
        last_v_raw = client.hget(key, "last_v")
    if isinstance(last_v_raw, str):
        last_v_raw = None
    last_vector = decode_vector(last_v_raw) if last_v_raw else []

    vector_to_store = (
        _apply_decay(current_vector, last_vector, decay)
        if decay is not None
        else list(current_vector)
    )

    # 语义状态字段说明：
    # 1) current_domain: 当前业务域
    # 2) last_v: 向量二进制（float32 bytes）
    # 3) last_ts: 更新时间戳（秒）
    # 4) turn_count: 对话轮数
    # 5) last_route: 上次路由结果
    payload = {
        b"current_domain": (current_domain or "").encode("utf-8"),
        b"last_v": encode_vector(vector_to_store),
        b"last_ts": str(int(time.time())).encode("utf-8"),
        b"turn_count": str(turn_count).encode("utf-8"),
        b"last_route": (last_route or "").encode("utf-8"),
    }

    client.hset(key, mapping=payload)
    if ttl_seconds and ttl_seconds > 0:
        client.expire(key, ttl_seconds)
