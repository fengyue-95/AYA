"""manus runtime knobs."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _get_env_int(name: str, default: int) -> int:
    """读取整型环境变量。

    兜底策略：
    - 未配置：返回 default
    - 非法值：返回 default
    """
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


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

    max_rounds: int = 6
    max_step_retries: int = 1
    max_fallbacks_per_step: int = 1
    max_replans: int = 10
    loop_window: int = 3
    drift_review_interval: int = 4

    @classmethod
    def from_env(cls) -> "OrchestrationConfig":
        """从环境变量读取配置并做边界保护。"""
        return cls(
            max_rounds=max(1, _get_env_int("MANUS_MAX_ROUNDS", 6)),
            max_step_retries=max(0, _get_env_int("MANUS_MAX_STEP_RETRIES", 1)),
            max_fallbacks_per_step=max(
                0, _get_env_int("MANUS_MAX_FALLBACKS_PER_STEP", 1)
            ),
            max_replans=max(0, _get_env_int("MANUS_MAX_REPLANS", 1)),
            loop_window=max(2, _get_env_int("MANUS_LOOP_WINDOW", 3)),
            drift_review_interval=max(
                0, _get_env_int("MANUS_DRIFT_REVIEW_INTERVAL", 4)
            ),
        )
