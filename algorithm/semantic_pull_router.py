"""语义拉力算法路由。

基于惯性（会话相似度）与偏移（全局相似度）在全局缓存和会话缓存间做决策。
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
from typing import Literal, Optional, Sequence

RouteType = Literal["GLOBAL_CACHE", "SESSION_CACHE", "LLM_ARBITER", "NO_CACHE"]


@dataclass(frozen=True)
class VectorMatch:
    """全局向量库的最佳匹配结果。"""

    score: float
    domain_id: str


@dataclass(frozen=True)
class RouterConfig:
    """路由阈值与兜底配置。"""

    inertia_threshold: float = 0.82
    offset_threshold: float = 0.90
    global_confidence_threshold: float = 0.95
    short_input_threshold: int = 5
    fallback_route: RouteType = "LLM_ARBITER"
    prefer_session_on_tie: bool = True


@dataclass(frozen=True)
class RouterDecision:
    """路由决策结果。"""

    route_type: RouteType
    cache_key: Optional[str]
    domain_id: Optional[str]
    reason: str
    inertia: Optional[float] = None
    offset: Optional[float] = None


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """计算两个向量的余弦相似度。

    当向量为空或维度不一致时返回 0.0。
    """
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for a, b in zip(vec_a, vec_b):
        dot += a * b
        norm_a += a * a
        norm_b += b * b
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (math.sqrt(norm_a) * math.sqrt(norm_b))


class SemanticPullRouter:
    """语义拉力路由决策器。"""

    def __init__(self, config: Optional[RouterConfig] = None) -> None:
        self.config = config or RouterConfig()

    def global_cache_key(self, norm_input: str) -> str:
        # 全局意图缓存 Key：agent:router:global:{md5(norm_input)}
        digest = hashlib.md5(norm_input.encode("utf-8")).hexdigest()
        return f"agent:router:global:{digest}"

    def session_cache_key(self, session_id: str) -> str:
        # 会话上下文缓存 Key：agent:router:session:{session_id}
        return f"agent:router:session:{session_id}"

    def decide(
        self,
        session_id: Optional[str],
        norm_input: str,
        current_vector: Optional[Sequence[float]] = None,
        session_vector: Optional[Sequence[float]] = None,
        session_domain: Optional[str] = None,
        global_match: Optional[VectorMatch] = None,
        global_cache_domain: Optional[str] = None,
        global_cache_confidence: Optional[float] = None,
    ) -> RouterDecision:
        """根据归一化输入做路由决策。

        决策顺序：
        1) 短输入捷径 -> 会话缓存
        2) 全局缓存强命中 -> 全局缓存
        3) 惯性阈值 -> 会话缓存
        4) 偏移阈值 -> 全局缓存
        5) 惯性 >= 偏移 -> 会话缓存
        6) 兜底
        """
        normalized = (norm_input or "").strip()

        # 1) 短输入默认按会话延续处理
        if session_id and len(normalized) < self.config.short_input_threshold:
            return RouterDecision(
                route_type="SESSION_CACHE",
                cache_key=self.session_cache_key(session_id),
                domain_id=session_domain,
                reason="short_input",
            )

        # 2) 全局缓存强命中直接走全局
        if (
            global_cache_domain
            and global_cache_confidence is not None
            and global_cache_confidence >= self.config.global_confidence_threshold
        ):
            return RouterDecision(
                route_type="GLOBAL_CACHE",
                cache_key=self.global_cache_key(normalized),
                domain_id=global_cache_domain,
                reason="global_cache_confident",
            )

        # 3) 计算会话惯性
        inertia: Optional[float] = None
        if current_vector is not None and session_vector is not None:
            inertia = cosine_similarity(current_vector, session_vector)
            if inertia >= self.config.inertia_threshold and session_id:
                return RouterDecision(
                    route_type="SESSION_CACHE",
                    cache_key=self.session_cache_key(session_id),
                    domain_id=session_domain,
                    reason="inertia_threshold",
                    inertia=inertia,
                )

        # 4) 读取全局偏移
        offset: Optional[float] = None
        if global_match is not None:
            offset = global_match.score
            if offset >= self.config.offset_threshold:
                return RouterDecision(
                    route_type="GLOBAL_CACHE",
                    cache_key=self.global_cache_key(normalized),
                    domain_id=global_match.domain_id,
                    reason="offset_threshold",
                    inertia=inertia,
                    offset=offset,
                )

        # 5) 惯性与偏移对比
        if inertia is not None and offset is not None and session_id:
            if inertia > offset or (
                self.config.prefer_session_on_tie and inertia == offset
            ):
                return RouterDecision(
                    route_type="SESSION_CACHE",
                    cache_key=self.session_cache_key(session_id),
                    domain_id=session_domain,
                    reason="inertia_ge_offset",
                    inertia=inertia,
                    offset=offset,
                )
            return RouterDecision(
                route_type="GLOBAL_CACHE",
                cache_key=self.global_cache_key(normalized),
                domain_id=global_match.domain_id if global_match else None,
                reason="offset_gt_inertia",
                inertia=inertia,
                offset=offset,
            )

        # 6) 兜底策略
        if self.config.fallback_route == "GLOBAL_CACHE":
            return RouterDecision(
                route_type="GLOBAL_CACHE",
                cache_key=self.global_cache_key(normalized),
                domain_id=global_match.domain_id if global_match else None,
                reason="fallback_global",
                inertia=inertia,
                offset=offset,
            )

        if self.config.fallback_route == "SESSION_CACHE" and session_id:
            return RouterDecision(
                route_type="SESSION_CACHE",
                cache_key=self.session_cache_key(session_id),
                domain_id=session_domain,
                reason="fallback_session",
                inertia=inertia,
                offset=offset,
            )

        if self.config.fallback_route == "NO_CACHE":
            return RouterDecision(
                route_type="NO_CACHE",
                cache_key=None,
                domain_id=None,
                reason="fallback_no_cache",
                inertia=inertia,
                offset=offset,
            )

        return RouterDecision(
            route_type="LLM_ARBITER",
            cache_key=None,
            domain_id=None,
            reason="fallback_llm",
            inertia=inertia,
            offset=offset,
        )
