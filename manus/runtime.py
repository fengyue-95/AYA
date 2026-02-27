"""manus runtime knobs."""
from __future__ import annotations

import os
from dataclasses import dataclass


DEFAULT_MAX_ROUNDS = 50
DEFAULT_MAX_STEP_RETRIES = 1
DEFAULT_MAX_FALLBACKS_PER_STEP = 1
DEFAULT_MAX_REPLANS = 10
DEFAULT_LOOP_WINDOW = 3
DEFAULT_DRIFT_REVIEW_INTERVAL = 4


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

    @classmethod
    def from_env(cls) -> "OrchestrationConfig":
        """从环境变量读取配置（严格模式，不做默认值兜底）。"""
        return cls(
            max_rounds=_get_required_env_int("MANUS_MAX_ROUNDS", minimum=1),
            max_step_retries=_get_required_env_int("MANUS_MAX_STEP_RETRIES", minimum=0),
            max_fallbacks_per_step=_get_required_env_int("MANUS_MAX_FALLBACKS_PER_STEP", minimum=0),
            max_replans=_get_required_env_int("MANUS_MAX_REPLANS", minimum=0),
            loop_window=_get_required_env_int("MANUS_LOOP_WINDOW", minimum=2),
            drift_review_interval=_get_required_env_int("MANUS_DRIFT_REVIEW_INTERVAL", minimum=0),
        )
