"""manus runtime knobs."""
from __future__ import annotations

import os
from dataclasses import dataclass


DEFAULT_MAX_ROUNDS = 50  # 主循环最大轮次，超过后停止执行
DEFAULT_MAX_STEP_RETRIES = 1  # 单个步骤的最大重试次数
DEFAULT_MAX_FALLBACKS_PER_STEP = 1  # 单个步骤允许触发的最大兜底次数
DEFAULT_MAX_REPLANS = 10  # 运行过程中允许的最大重规划次数
DEFAULT_LOOP_WINDOW = 3  # 重复动作检测窗口大小（最近 N 次行为）
DEFAULT_DRIFT_REVIEW_INTERVAL = 4  # 每隔多少轮执行一次目标漂移复核
DEFAULT_PARALLEL_EXECUTION_ENABLED = True  # 是否开启 ready 步骤并行执行
DEFAULT_PARALLEL_MAX_WORKERS = 4  # 并行执行时的最大并发 worker 数


def _get_required_env_int(name: str, minimum: int) -> int:
    """读取必填整型环境变量（严格模式）。

    约束：
    - 未配置：抛出 RuntimeError
    - 非法整型：抛出 RuntimeError
    - 小于 minimum：抛出 RuntimeError
    """
    raw = os.getenv(name, "").strip()
    if not raw:
        raise RuntimeError(f"{name} is required in .env")
    try:
        value = int(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be an integer, got: {raw}") from None
    if value < minimum:
        raise RuntimeError(f"{name} must be >= {minimum}, got: {value}")
    return value


def _get_env_int(name: str, default: int, minimum: int) -> int:
    """读取可选整型环境变量，不存在时返回 default。"""
    raw = os.getenv(name, "").strip()
    if not raw:
        return max(minimum, default)
    try:
        value = int(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be an integer, got: {raw}") from None
    if value < minimum:
        raise RuntimeError(f"{name} must be >= {minimum}, got: {value}")
    return value


def _get_env_bool(name: str, default: bool) -> bool:
    """读取可选布尔环境变量。"""
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise RuntimeError(f"{name} must be a boolean-like value, got: {raw}")


@dataclass(frozen=True)
class OrchestrationConfig:
    """编排运行参数。

    这些参数统一控制任务循环的“安全边界”：
    - max_rounds：总轮次上限，避免无限循环
    - max_step_retries：单步骤重试上限
    - max_fallbacks_per_step：单步骤策略降级上限
    - max_replans：整任务重规划上限
    - loop_window：循环检测窗口
    - drift_review_interval：跑偏检查间隔
    """

    max_rounds: int = DEFAULT_MAX_ROUNDS
    max_step_retries: int = DEFAULT_MAX_STEP_RETRIES
    max_fallbacks_per_step: int = DEFAULT_MAX_FALLBACKS_PER_STEP
    max_replans: int = DEFAULT_MAX_REPLANS
    loop_window: int = DEFAULT_LOOP_WINDOW
    drift_review_interval: int = DEFAULT_DRIFT_REVIEW_INTERVAL
    parallel_execution_enabled: bool = DEFAULT_PARALLEL_EXECUTION_ENABLED
    parallel_max_workers: int = DEFAULT_PARALLEL_MAX_WORKERS

    @classmethod
    def from_env(cls) -> "OrchestrationConfig":
        """从环境变量读取配置。

        说明：
        - 核心安全边界参数（MAX_ROUNDS/RETRY/FALLBACK/REPLAN/WINDOW/DRIFT）为必填严格模式。
        - 并行参数为可选项，未配置时使用默认值。
        """
        return cls(
            max_rounds=_get_required_env_int("MANUS_MAX_ROUNDS", minimum=1),
            max_step_retries=_get_required_env_int("MANUS_MAX_STEP_RETRIES", minimum=0),
            max_fallbacks_per_step=_get_required_env_int("MANUS_MAX_FALLBACKS_PER_STEP", minimum=0),
            max_replans=_get_required_env_int("MANUS_MAX_REPLANS", minimum=0),
            loop_window=_get_required_env_int("MANUS_LOOP_WINDOW", minimum=2),
            drift_review_interval=_get_required_env_int("MANUS_DRIFT_REVIEW_INTERVAL", minimum=0),
            parallel_execution_enabled=_get_env_bool(
                "MANUS_PARALLEL_EXECUTION_ENABLED",
                default=DEFAULT_PARALLEL_EXECUTION_ENABLED,
            ),
            parallel_max_workers=_get_env_int(
                "MANUS_PARALLEL_MAX_WORKERS",
                default=DEFAULT_PARALLEL_MAX_WORKERS,
                minimum=1,
            ),
        )
