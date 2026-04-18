"""Public entrypoint for core plan-act cycle."""
from __future__ import annotations

from threading import Event

from backend.core.contracts import CycleState
from backend.core.cycle import CycleEventSink, run_cycle
from backend.core.executor import StepRunner
from backend.core.runtime import OrchestrationConfig


def run_manus_cycle(
    goal: str,
    step_runner: StepRunner | None = None,
    config: OrchestrationConfig | None = None,
    available_tools: list[object] | None = None,
    event_sink: CycleEventSink | None = None,
    cancel_event: Event | None = None,
    pause_event: Event | None = None,
    confirmed_slots: list[str] | None = None,
    resume_plan_snapshot: dict | None = None,
    root_task_id: str = "",
    parent_task_id: str = "",
    attempt_no: int = 1,
    base_goal: str = "",
    session_id: str | None = None,
    run_id: str | None = None,
) -> CycleState:
    """运行 core 最小编排循环。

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
        pause_event=pause_event,
        confirmed_slots=confirmed_slots,
        resume_plan_snapshot=resume_plan_snapshot,
        root_task_id=root_task_id,
        parent_task_id=parent_task_id,
        attempt_no=attempt_no,
        base_goal=base_goal,
        session_id=session_id,
        run_id=run_id,
    )
