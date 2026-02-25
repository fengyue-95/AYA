"""MVP executor.

职责：
- 将 PlanStep 转换为可执行 Action
- 调用外部 runner 执行动作
- 不管 runner 返回什么，都统一包装为 ExecutionResult
"""
from __future__ import annotations

import hashlib
import time
from typing import Any, Callable

from manus.contracts import Action, CycleState, ExecutionResult, PlanStep

StepRunner = Callable[[Action, CycleState], ExecutionResult | str]
ExecutionEventSink = Callable[[str, dict[str, Any]], None]


def _default_step_runner(action: Action, _: CycleState) -> ExecutionResult:
    """默认执行器：未注入 runner 时返回失败。"""
    return ExecutionResult(
        success=False,
        error_type="RunnerNotConfigured",
        error_message=f"no runner configured for step={action.step_id}",
    )


def _build_action_fingerprint(action: Action) -> str:
    """构建动作指纹。

    指纹用于循环检测：
    - 相同 tool + instruction + tool_args 会得到相同指纹
    """
    payload = f"{action.tool}:{action.instruction.strip().lower()}:{action.tool_args}"
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


class StepExecutor:
    """单步执行器（不负责调度与重试策略）。"""

    def __init__(
        self,
        step_runner: StepRunner | None = None,
        event_sink: ExecutionEventSink | None = None,
    ) -> None:
        self._step_runner = step_runner or _default_step_runner
        self._event_sink = event_sink

    def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        """向上层派发执行事件（异常吞掉，避免影响主流程）。"""
        if self._event_sink is None:
            return
        try:
            self._event_sink(event_type, payload)
        except Exception:
            return

    @staticmethod
    def _trim_text(value: str | None, max_len: int = 2000) -> str:
        text = (value or "").strip()
        if len(text) <= max_len:
            return text
        return f"{text[:max_len]}..."

    def build_action(self, step: PlanStep) -> Action:
        """从步骤构建原子 Action。"""
        return Action(
            step_id=step.step_id,
            instruction=step.objective,
            tool=step.tool_name or "llm",
            tool_args=dict(step.tool_args or {}),
        )

    def execute(self, action: Action, state: CycleState) -> ExecutionResult:
        """执行 action，并标准化输出结构。

        保证：
        - 即使 runner 抛异常，也不会中断主循环
        - metadata 一定带有耗时和动作上下文字段
        """
        started = time.perf_counter()
        call_id = f"{action.step_id}-{time.time_ns()}"
        self._emit(
            "tool.request",
            {
                "call_id": call_id,
                "step_id": action.step_id,
                "round_index": state.round_index,
                "tool_name": action.tool,
                "request": {
                    "instruction": action.instruction,
                    "tool_args": dict(action.tool_args or {}),
                },
            },
        )
        try:
            raw = self._step_runner(action, state)
            if isinstance(raw, ExecutionResult):
                result = raw
            else:
                # 兼容 runner 仅返回字符串的简化实现。
                text = str(raw or "")
                result = ExecutionResult(success=bool(text.strip()), output=text)
        except Exception as exc:
            result = ExecutionResult(
                success=False,
                error_type=exc.__class__.__name__,
                error_message=str(exc),
            )

        # 统一补齐诊断字段，供 evaluator/corrector/trace 使用。
        duration_ms = int((time.perf_counter() - started) * 1000)
        result.metadata.setdefault("duration_ms", duration_ms)
        result.metadata.setdefault("step_id", action.step_id)
        result.metadata.setdefault("action_instruction", action.instruction)
        result.metadata.setdefault("action_tool", action.tool)
        result.metadata.setdefault("action_tool_args", dict(action.tool_args))
        result.metadata.setdefault("action_fingerprint", _build_action_fingerprint(action))
        self._emit(
            "tool.response",
            {
                "call_id": call_id,
                "step_id": action.step_id,
                "round_index": state.round_index,
                "tool_name": action.tool,
                "success": bool(result.success),
                "duration_ms": duration_ms,
                "response": {
                    "output": self._trim_text(result.output),
                    "error_type": result.error_type,
                    "error_message": self._trim_text(result.error_message),
                    "metadata": dict(result.metadata or {}),
                },
            },
        )
        return result
