"""manus runtime knobs."""
from __future__ import annotations

import os
from dataclasses import dataclass


DEFAULT_MAX_ROUNDS = 50  # 主循环最大轮次，超过后停止执行
DEFAULT_PARALLEL_EXECUTION_ENABLED = True  # 是否开启 ready 步骤并行执行
DEFAULT_PARALLEL_MAX_WORKERS = 4  # 并行执行时的最大并发 worker 数
DEFAULT_BOUNDED_REACT_MAX_INTERNAL_ROUNDS = 3  # bounded react 单步内部最大轮次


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


def get_bounded_react_max_internal_rounds() -> int:
    """读取 bounded react 单步内部最大轮次。"""
    return _get_env_int(
        "MANUS_BOUNDED_REACT_MAX_INTERNAL_ROUNDS",
        default=DEFAULT_BOUNDED_REACT_MAX_INTERNAL_ROUNDS,
        minimum=1,
    )


@dataclass(frozen=True)
class OrchestrationConfig:
    """编排运行参数。

    这些参数统一控制任务循环的“安全边界”：
    - max_rounds：总轮次上限，避免无限循环
    - parallel_execution_enabled：是否允许同一波次并行执行 ready 步骤
    - parallel_max_workers：并行执行 worker 上限
    - bounded_react_max_internal_rounds：bounded react 单步内部统一轮次
    """

    max_rounds: int = DEFAULT_MAX_ROUNDS
    parallel_execution_enabled: bool = DEFAULT_PARALLEL_EXECUTION_ENABLED
    parallel_max_workers: int = DEFAULT_PARALLEL_MAX_WORKERS
    bounded_react_max_internal_rounds: int = DEFAULT_BOUNDED_REACT_MAX_INTERNAL_ROUNDS

    @classmethod
    def from_env(cls) -> "OrchestrationConfig":
        """从环境变量读取配置。

        说明：
        - 核心安全边界参数 `MANUS_MAX_ROUNDS` 为必填严格模式。
        - 并行参数为可选项，未配置时使用默认值。
        """
        return cls(
            max_rounds=_get_required_env_int("MANUS_MAX_ROUNDS", minimum=1),
            parallel_execution_enabled=_get_env_bool(
                "MANUS_PARALLEL_EXECUTION_ENABLED",
                default=DEFAULT_PARALLEL_EXECUTION_ENABLED,
            ),
            parallel_max_workers=_get_env_int(
                "MANUS_PARALLEL_MAX_WORKERS",
                default=DEFAULT_PARALLEL_MAX_WORKERS,
                minimum=1,
            ),
            bounded_react_max_internal_rounds=get_bounded_react_max_internal_rounds(),
        )
