"""Public entrypoint for manus plan-act cycle."""
from __future__ import annotations

from threading import Event

from manus.contracts import CycleState
from manus.cycle import CycleEventSink, run_cycle
from manus.executor import StepRunner
from manus.runtime import OrchestrationConfig


def run_manus_cycle(
    goal: str,
    step_runner: StepRunner | None = None,
    config: OrchestrationConfig | None = None,
    available_tools: list[object] | None = None,
    event_sink: CycleEventSink | None = None,
    cancel_event: Event | None = None,
    confirmed_slots: list[str] | None = None,
    session_id: str | None = None,
    run_id: str | None = None,
) -> CycleState:
    """运行 manus 最小编排循环。

    该函数是对外稳定入口，屏蔽内部实现细节：
    - 外部只需要给 goal（可选注入 step_runner / config / tools）
    - 内部统一委托给 cycle.run_cycle
    """
    return run_cycle(
        goal=goal,
        step_runner=step_runner,
        config=config,
        available_tools=available_tools,
        event_sink=event_sink,
        cancel_event=cancel_event,
        confirmed_slots=confirmed_slots,
        session_id=session_id,
        run_id=run_id,
    )
