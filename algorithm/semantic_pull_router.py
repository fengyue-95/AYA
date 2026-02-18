"""语义拉力算法路由。

该模块只做“路由判断”，不做缓存读写、不做向量计算、不依赖外部服务。
它需要调用方提供必要的信号（例如：会话向量、全局 top1 匹配等），
并根据固定的决策顺序输出一个可解释的路由结论。

核心思想：
1) 惯性（inertia）：当前输入与“会话语义向量”的相似度
2) 偏移（offset）：当前输入与“全局最相近向量”的相似度
3) 当惯性强于偏移 → 更可能是追问（会话延续）
4) 当偏移强于惯性 → 更可能是新话题（独立意图）

典型用法：
- 上游负责归一化输入、计算 embedding
- 上游负责读 Redis（会话向量）与向量库（全局 top1）
- 本模块只返回 route_type / cache_key / reason 等
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
from typing import Literal, Optional, Sequence

RouteType = Literal["GLOBAL_CACHE", "SESSION_CACHE", "LLM_ARBITER", "NO_CACHE"]


@dataclass(frozen=True)
class VectorMatch:
    """全局向量库的最佳匹配结果。

    score: 相似度分数（越大越相似）
    domain_id: 命中的业务域标识
    """

    score: float
    domain_id: str


@dataclass(frozen=True)
class RouterConfig:
    """路由阈值与兜底配置。

    这些阈值决定“追问”与“新话题”的边界，默认值是偏保守配置。
    业务可以通过实验（A/B 或线上统计）逐步调优。
    """

    # 惯性阈值：当前输入与会话向量相似度超过该值，判定为会话延续
    # 建议范围：0.80 ~ 0.88
    inertia_threshold: float = 0.82
    # 偏移阈值：当前输入与全局最优向量相似度超过该值，判定为独立意图
    # 高 建议范围：0.88 ~ 0.93
    # 宽泛语义 0.85～0.88
    offset_threshold: float = 0.85
    # 全局缓存强命中阈值：若命中且置信度超过该值，直接走全局缓存
    # 该值通常比 offset_threshold 更高，避免误命中
    global_confidence_threshold: float = 0.95
    # 短输入阈值：字数低于该值时直接走会话延续（省略向量计算）
    # 适合过滤“那个呢？”“继续”这类高频追问
    short_input_threshold: int = 5
    # 兜底路由：当惯性/偏移都不满足时的最终选择
    # 常见选项：LLM 仲裁 / 直接 NO_CACHE / 直接 GLOBAL_CACHE
    fallback_route: RouteType = "LLM_ARBITER"
    # 惯性与偏移相等时是否优先会话延续
    # True 时更“保守”，倾向保持上下文
    prefer_session_on_tie: bool = True


@dataclass(frozen=True)
class RouterDecision:
    """路由决策结果。

    route_type: 选择的缓存路径
    cache_key: 需要访问的 Redis key（若适用）
    domain_id: 目标业务域（若已命中）
    reason: 决策路径标识，便于排查与统计
    inertia/offset: 诊断用分值（可选）
    """

    route_type: RouteType
    cache_key: Optional[str]
    domain_id: Optional[str]
    reason: str
    inertia: Optional[float] = None
    offset: Optional[float] = None


# 计算两个向量的余弦相似度
def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """计算两个向量的余弦相似度。

    - 返回值范围 [-1, 1]，越接近 1 表示越相似
    - 当向量为空或维度不一致时返回 0.0（视为不可比）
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
    """语义拉力路由决策器。

    仅依据传入信号做出判定：
    - session_vector: 会话语义向量（来自 Redis）
    - global_match: 全局 top1（来自向量库）
    - global_cache_*: 全局强命中（来自 Redis）
    """

    # 初始化路由器，允许自定义阈值配置
    def __init__(self, config: Optional[RouterConfig] = None) -> None:
        self.config = config or RouterConfig()

    # 生成全局缓存 Key（基于归一化输入的 MD5）
    def global_cache_key(self, norm_input: str) -> str:
        # 全局意图缓存 Key：agent:router:global:{md5(norm_input)}
        digest = hashlib.md5(norm_input.encode("utf-8")).hexdigest()
        return f"agent:router:global:{digest}"

    # 生成会话缓存 Key（基于 session_id）
    def session_cache_key(self, session_id: str) -> str:
        # 会话上下文缓存 Key：agent:router:session:{session_id}
        return f"agent:router:session:{session_id}"

    # 根据输入信号做路由决策（核心入口）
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

        决策顺序（从高优先级到低优先级）：
        1) 短输入捷径 -> 会话缓存
           - 低成本规则，用于过滤追问类输入
        2) 全局缓存强命中 -> 全局缓存
           - 当已有高置信度全局意图时直接命中
        3) 惯性阈值 -> 会话缓存
           - 当前输入与会话向量高度相似，视为追问
        4) 偏移阈值 -> 全局缓存
           - 当前输入与全局向量高度相似，视为新意图
        5) 惯性 >= 偏移 -> 会话缓存
           - 模糊区间内优先“保守”保持上下文
        6) 兜底 -> fallback_route
           - 例如交给 LLM 仲裁或直接走全局
        """
        normalized = (norm_input or "").strip()

        # 1) 短输入默认按会话延续处理
        if session_id and len(normalized) <= self.config.short_input_threshold:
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
        #兜底策略为 LLM 仲裁
        return RouterDecision(
            route_type="LLM_ARBITER",
            cache_key=None,
            domain_id=None,
            reason="fallback_llm",
            inertia=inertia,
            offset=offset,
        )
