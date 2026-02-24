"""Public entrypoint for manus plan-act cycle."""
from __future__ import annotations

from manus.contracts import CycleState
from manus.cycle import run_cycle
from manus.executor import StepRunner
from manus.runtime import OrchestrationConfig


def run_manus_cycle(
    goal: str,
    step_runner: StepRunner | None = None,
    config: OrchestrationConfig | None = None,
    available_tools: list[object] | None = None,
) -> CycleState:
    """运行 manus 最小编排循环。"""
    return run_cycle(
        goal=goal,
        step_runner=step_runner,
        config=config,
        available_tools=available_tools,
    )
