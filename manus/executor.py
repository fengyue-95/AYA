"""MVP executor."""
from __future__ import annotations

import hashlib
import time
from typing import Callable

from manus.contracts import Action, CycleState, ExecutionResult, PlanStep

StepRunner = Callable[[Action, CycleState], ExecutionResult | str]


def _default_step_runner(action: Action, _: CycleState) -> ExecutionResult:
    """默认执行器：未注入 runner 时返回失败。"""
    return ExecutionResult(
        success=False,
        error_type="RunnerNotConfigured",
        error_message=f"no runner configured for step={action.step_id}",
    )


def _build_action_fingerprint(action: Action) -> str:
    payload = f"{action.tool}:{action.instruction.strip().lower()}:{action.tool_args}"
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


class StepExecutor:
    """单步执行器。"""

    def __init__(self, step_runner: StepRunner | None = None) -> None:
        self._step_runner = step_runner or _default_step_runner

    def build_action(self, step: PlanStep) -> Action:
        """从步骤构建原子 Action。"""
        return Action(
            step_id=step.step_id,
            instruction=step.objective,
            tool=step.tool_name or "llm",
            tool_args=dict(step.tool_args or {}),
        )

    def execute(self, action: Action, state: CycleState) -> ExecutionResult:
        """执行 action，并标准化输出结构。"""
        started = time.perf_counter()
        try:
            raw = self._step_runner(action, state)
            if isinstance(raw, ExecutionResult):
                result = raw
            else:
                text = str(raw or "")
                result = ExecutionResult(success=bool(text.strip()), output=text)
        except Exception as exc:
            result = ExecutionResult(
                success=False,
                error_type=exc.__class__.__name__,
                error_message=str(exc),
            )

        duration_ms = int((time.perf_counter() - started) * 1000)
        result.metadata.setdefault("duration_ms", duration_ms)
        result.metadata.setdefault("step_id", action.step_id)
        result.metadata.setdefault("action_instruction", action.instruction)
        result.metadata.setdefault("action_tool", action.tool)
        result.metadata.setdefault("action_tool_args", dict(action.tool_args))
        result.metadata.setdefault("action_fingerprint", _build_action_fingerprint(action))
        return result
