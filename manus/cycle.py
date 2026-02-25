"""MVP cycle orchestrator.

核心流程：
1. Planner 生成计划
2. Executor 执行动作
3. Evaluator 判断通过/失败
4. Corrector 决定重试/降级/重规划/中止
5. 直到完成或触发终止条件
"""
from __future__ import annotations

from threading import Event
from typing import Any, Callable

from manus.contracts import (
    CorrectionStrategy,
    CycleState,
    CycleStatus,
    CycleTrace,
    PlanStep,
    StepCallRecord,
    StepStatus,
)
from manus.corrector import StepCorrector
from manus.evaluator import StepEvaluator
from manus.executor import StepExecutor, StepRunner
from manus.planner import Planner
from manus.runtime import OrchestrationConfig

CycleEventSink = Callable[[str, dict[str, Any]], None]


class ManusCycle:
    """最小可用主循环：plan -> execute -> evaluate -> correct。"""

    def __init__(
        self,
        planner: Planner | None = None,
        executor: StepExecutor | None = None,
        evaluator: StepEvaluator | None = None,
        corrector: StepCorrector | None = None,
        config: OrchestrationConfig | None = None,
        event_sink: CycleEventSink | None = None,
        cancel_event: Event | None = None,
    ) -> None:
        self._planner = planner or Planner()
        self._executor = executor or StepExecutor(event_sink=event_sink)
        self._evaluator = evaluator or StepEvaluator()
        self._corrector = corrector or StepCorrector()
        self._config = config or OrchestrationConfig()
        self._event_sink = event_sink
        self._cancel_event = cancel_event

    def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        """向上层派发实时事件（失败不影响编排主流程）。"""
        if self._event_sink is None:
            return
        try:
            self._event_sink(event_type, payload)
        except Exception:
            return

    def _trace(self, state: CycleState, step: PlanStep, phase: str, message: str) -> None:
        """写入轻量轨迹日志。"""
        state.trace.append(
            CycleTrace(
                round_index=state.round_index,
                step_id=step.step_id,
                phase=phase,
                message=message,
            )
        )

    @staticmethod
    def _all_done(state: CycleState) -> bool:
        """判断计划是否全部完成。"""
        return all(step.status == StepStatus.DONE for step in state.plan.steps)

    @staticmethod
    def _next_step(state: CycleState) -> PlanStep | None:
        """选择下一个可执行步骤。"""
        for step in state.plan.steps:
            if step.status in {StepStatus.PENDING, StepStatus.ACTIVE}:
                return step
        return None

    @staticmethod
    def _build_final_answer(state: CycleState) -> str:
        """将各步骤输出拼接为最终回答。"""
        outputs = [state.outputs.get(step.step_id, "").strip() for step in state.plan.steps]
        outputs = [x for x in outputs if x]
        if not outputs:
            return ""
        if len(outputs) == 1:
            return outputs[0]
        return "\n\n".join(outputs)

    def run(self, goal: str, available_tools: list[object] | None = None) -> CycleState:
        """执行一次编排任务。

        设计原则：
        - 单轮只处理一个步骤（可观测、易回滚）
        - 每轮都会写 trace/call_history，方便前端展示和排障
        - 所有退出路径都归一为 CycleStatus
        """
        plan = self._planner.create_plan(goal, available_tools=available_tools)
        state = CycleState(goal=goal, plan=plan, cancel_event=self._cancel_event)
        self._emit("plan.created", build_cycle_plan_payload(state))

        if not state.plan.steps:
            # 无可执行步骤直接失败，避免空循环。
            state.status = CycleStatus.FAILED
            state.failure_reason = "planner returned empty steps"
            self._emit(
                "run.error",
                {"code": "EMPTY_PLAN", "message": state.failure_reason},
            )
            return state

        while state.status == CycleStatus.RUNNING and state.round_index < self._config.max_rounds:
            if state.cancel_event is not None and state.cancel_event.is_set():
                state.status = CycleStatus.ABORTED
                state.failure_reason = "cancelled by user"
                self._emit(
                    "run.error",
                    {"code": "CANCELLED", "message": state.failure_reason},
                )
                break
            if self._all_done(state):
                # 达成终止条件：全部步骤完成。
                state.status = CycleStatus.COMPLETED
                state.final_answer = self._build_final_answer(state)
                break

            step = self._next_step(state)
            if step is None:
                # 状态异常：没有 pending/active 步骤可执行。
                state.status = CycleStatus.FAILED
                state.failure_reason = "no executable step found"
                break

            # 进入新一轮步骤执行。
            state.round_index += 1
            state.current_step_id = step.step_id
            step.status = StepStatus.ACTIVE
            self._emit(
                "step.started",
                {"step_id": step.step_id, "status": step.status.value},
            )
            self._trace(
                state,
                step,
                "start",
                f"start objective: {step.objective}; tool={step.tool_name}; tool_args={step.tool_args}",
            )

            action = self._executor.build_action(step)
            result = self._executor.execute(action, state)
            # 记录执行器调用：请求/响应都写入步骤调用历史。
            step.call_history.append(
                StepCallRecord(
                    round_index=state.round_index,
                    method="executor.execute",
                    tool_name=action.tool,
                    request={
                        "instruction": action.instruction,
                        "tool_args": dict(action.tool_args or {}),
                    },
                    response={
                        "success": result.success,
                        "output": result.output,
                        "error_type": result.error_type,
                        "error_message": result.error_message,
                        "metadata": dict(result.metadata or {}),
                    },
                )
            )
            outcome = self._evaluator.evaluate(state, step, action, result, self._config)
            # 记录评估器调用结果，便于解释“为什么失败/通过”。
            step.call_history.append(
                StepCallRecord(
                    round_index=state.round_index,
                    method="evaluator.evaluate",
                    request={
                        "step_id": step.step_id,
                    },
                    response={
                        "passed": outcome.passed,
                        "failure_kind": outcome.failure_kind,
                        "reason": outcome.reason,
                    },
                )
            )

            # 评估后再写入 fingerprint，用于下一轮循环检测。
            fingerprint = str(result.metadata.get("action_fingerprint") or "").strip()
            if fingerprint:
                state.action_fingerprints.append(fingerprint)

            if outcome.passed:
                # 成功路径：更新步骤和全局输出。
                step.status = StepStatus.DONE
                step.result_summary = (result.output or "").strip()
                state.outputs[step.step_id] = step.result_summary
                state.completed_steps += 1
                self._emit(
                    "step.updated",
                    {
                        "step_id": step.step_id,
                        "status": step.status.value,
                        "result_summary": _trim_text(step.result_summary),
                        "error": None,
                    },
                )
                self._trace(state, step, "success", "step completed")
                continue

            # 失败路径：交给 Corrector 决策下一步动作。
            step.status = StepStatus.FAILED
            step.last_error = outcome.reason or result.error_message or "unknown failure"
            self._emit(
                "step.updated",
                {
                    "step_id": step.step_id,
                    "status": step.status.value,
                    "result_summary": _trim_text(step.result_summary),
                    "error": _trim_text(step.last_error),
                },
            )
            self._trace(state, step, "failure", step.last_error)
            decision = self._corrector.decide(
                state=state,
                step=step,
                action=action,
                result=result,
                outcome=outcome,
                config=self._config,
            )
            step.call_history.append(
                StepCallRecord(
                    round_index=state.round_index,
                    method="corrector.decide",
                    tool_name=action.tool,
                    request={
                        "failure_kind": outcome.failure_kind,
                        "reason": outcome.reason,
                    },
                    response={
                        "strategy": decision.strategy.value,
                        "reason": decision.reason,
                    },
                )
            )
            self._trace(state, step, "correct", f"{decision.strategy.value}: {decision.reason}")

            if decision.strategy == CorrectionStrategy.RETRY:
                # 重试：保持同一步骤，状态回退到 pending。
                step.retry_count += 1
                step.status = StepStatus.PENDING
                self._emit(
                    "step.updated",
                    {
                        "step_id": step.step_id,
                        "status": step.status.value,
                        "result_summary": _trim_text(step.result_summary),
                        "error": _trim_text(step.last_error),
                    },
                )
                continue

            if decision.strategy == CorrectionStrategy.FALLBACK:
                # 降级：允许覆盖步骤目标（例如加入“换一种方式”提示）。
                step.fallback_count += 1
                step.status = StepStatus.PENDING
                if decision.updated_action:
                    step.objective = decision.updated_action.instruction
                self._emit(
                    "step.updated",
                    {
                        "step_id": step.step_id,
                        "status": step.status.value,
                        "result_summary": _trim_text(step.result_summary),
                        "error": _trim_text(step.last_error),
                    },
                )
                continue

            if decision.strategy == CorrectionStrategy.REPLAN:
                # 重规划：仅修复失败步骤及其后续链路。
                state.replan_count += 1
                step.status = StepStatus.PENDING
                self._planner.replan(state.plan, step.step_id, decision.reason)
                self._emit("plan.created", build_cycle_plan_payload(state))
                continue

            if decision.strategy == CorrectionStrategy.ASK_USER:
                # 自动化流程到此为止，等待用户提供额外信息。
                state.status = CycleStatus.NEEDS_USER_INPUT
                state.failure_reason = decision.reason
                self._emit(
                    "run.error",
                    {
                        "code": "NEEDS_USER_INPUT",
                        "message": state.failure_reason,
                    },
                )
                break

            # ABORT 或其他兜底场景。
            state.status = CycleStatus.ABORTED
            state.failure_reason = decision.reason
            self._emit(
                "run.error",
                {
                    "code": "ABORTED",
                    "message": state.failure_reason,
                },
            )
            break

        if state.status == CycleStatus.RUNNING:
            # 仅可能出现在“轮次耗尽”分支。
            if self._all_done(state):
                state.status = CycleStatus.COMPLETED
                state.final_answer = self._build_final_answer(state)
            else:
                state.status = CycleStatus.FAILED
                state.failure_reason = (
                    state.failure_reason or "max rounds reached before completion"
                )
                self._emit(
                    "run.error",
                    {
                        "code": "MAX_ROUNDS_REACHED",
                        "message": state.failure_reason,
                    },
                )

        if state.status == CycleStatus.COMPLETED and not state.final_answer:
            state.final_answer = self._build_final_answer(state)
        if state.status == CycleStatus.COMPLETED:
            self._emit(
                "run.completed",
                {
                    "status": state.status.value,
                    "completed_steps": state.completed_steps,
                    "total_steps": len(state.plan.steps),
                },
            )
        return state


def _trim_text(value: str, max_len: int = 1200) -> str:
    """裁剪长文本，避免前端 payload 过大。"""
    text = (value or "").strip()
    if len(text) <= max_len:
        return text
    return f"{text[:max_len]}..."


def build_cycle_plan_payload(state: CycleState) -> dict:
    """将 cycle state 转成前端可直接展示的 payload。

    输出特性：
    - 包含步骤状态 + 每轮调用明细
    - 对长文本做裁剪，保证响应体可控
    """
    steps: list[dict] = []
    for step in state.plan.steps:
        calls: list[dict] = []
        for call in step.call_history:
            response = dict(call.response or {})
            output = response.get("output")
            if isinstance(output, str):
                response["output"] = _trim_text(output)
            calls.append(
                {
                    "round_index": call.round_index,
                    "method": call.method,
                    "tool_name": call.tool_name,
                    "request": dict(call.request or {}),
                    "response": response,
                }
            )
        steps.append(
            {
                "step_id": step.step_id,
                "objective": step.objective,
                "completion_criteria": step.completion_criteria,
                "tool_name": step.tool_name,
                "tool_args": dict(step.tool_args or {}),
                "status": step.status.value,
                "retry_count": step.retry_count,
                "fallback_count": step.fallback_count,
                "result_summary": _trim_text(step.result_summary),
                "last_error": _trim_text(step.last_error),
                "calls": calls,
            }
        )
    return {
        "goal": state.goal,
        "status": state.status.value,
        "round_index": state.round_index,
        "completed_steps": state.completed_steps,
        "replan_count": state.replan_count,
        "failure_reason": _trim_text(state.failure_reason),
        "final_answer": _trim_text(state.final_answer),
        "steps": steps,
    }


def run_cycle(
    goal: str,
    step_runner: StepRunner | None = None,
    config: OrchestrationConfig | None = None,
    available_tools: list[object] | None = None,
    event_sink: CycleEventSink | None = None,
    cancel_event: Event | None = None,
) -> CycleState:
    """便捷调用入口。

    该函数负责组装默认组件，适合业务层直接调用。
    """
    planner = Planner()
    cycle = ManusCycle(
        executor=StepExecutor(step_runner=step_runner, event_sink=event_sink),
        planner=planner,
        config=config,
        event_sink=event_sink,
        cancel_event=cancel_event,
    )
    return cycle.run(goal, available_tools=available_tools)
