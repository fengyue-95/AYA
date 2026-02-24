"""manus runtime knobs."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _get_env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class OrchestrationConfig:
    """编排运行参数。"""

    max_rounds: int = 6
    max_step_retries: int = 1
    max_fallbacks_per_step: int = 1
    max_replans: int = 1
    loop_window: int = 3
    drift_review_interval: int = 4

    @classmethod
    def from_env(cls) -> "OrchestrationConfig":
        """从环境变量读取配置。"""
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
