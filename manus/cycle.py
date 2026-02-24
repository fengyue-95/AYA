"""MVP cycle orchestrator."""
from __future__ import annotations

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


class ManusCycle:
    """最小可用主循环：plan -> execute -> evaluate -> correct。"""

    def __init__(
        self,
        planner: Planner | None = None,
        executor: StepExecutor | None = None,
        evaluator: StepEvaluator | None = None,
        corrector: StepCorrector | None = None,
        config: OrchestrationConfig | None = None,
    ) -> None:
        self._planner = planner or Planner()
        self._executor = executor or StepExecutor()
        self._evaluator = evaluator or StepEvaluator()
        self._corrector = corrector or StepCorrector()
        self._config = config or OrchestrationConfig()

    def _trace(self, state: CycleState, step: PlanStep, phase: str, message: str) -> None:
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
        return all(step.status == StepStatus.DONE for step in state.plan.steps)

    @staticmethod
    def _next_step(state: CycleState) -> PlanStep | None:
        for step in state.plan.steps:
            if step.status in {StepStatus.PENDING, StepStatus.ACTIVE}:
                return step
        return None

    @staticmethod
    def _build_final_answer(state: CycleState) -> str:
        outputs = [state.outputs.get(step.step_id, "").strip() for step in state.plan.steps]
        outputs = [x for x in outputs if x]
        if not outputs:
            return ""
        if len(outputs) == 1:
            return outputs[0]
        return "\n\n".join(outputs)

    def run(self, goal: str, available_tools: list[object] | None = None) -> CycleState:
        """执行一次编排任务。"""
        plan = self._planner.create_plan(goal, available_tools=available_tools)
        state = CycleState(goal=goal, plan=plan)

        if not state.plan.steps:
            state.status = CycleStatus.FAILED
            state.failure_reason = "planner returned empty steps"
            return state

        while state.status == CycleStatus.RUNNING and state.round_index < self._config.max_rounds:
            if self._all_done(state):
                state.status = CycleStatus.COMPLETED
                state.final_answer = self._build_final_answer(state)
                break

            step = self._next_step(state)
            if step is None:
                state.status = CycleStatus.FAILED
                state.failure_reason = "no executable step found"
                break

            state.round_index += 1
            state.current_step_id = step.step_id
            step.status = StepStatus.ACTIVE
            self._trace(
                state,
                step,
                "start",
                f"start objective: {step.objective}; tool={step.tool_name}; tool_args={step.tool_args}",
            )

            action = self._executor.build_action(step)
            result = self._executor.execute(action, state)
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

            # 评估后再写入 fingerprint，用于下一轮检测循环。
            fingerprint = str(result.metadata.get("action_fingerprint") or "").strip()
            if fingerprint:
                state.action_fingerprints.append(fingerprint)

            if outcome.passed:
                step.status = StepStatus.DONE
                step.result_summary = (result.output or "").strip()
                state.outputs[step.step_id] = step.result_summary
                state.completed_steps += 1
                self._trace(state, step, "success", "step completed")
                continue

            step.status = StepStatus.FAILED
            step.last_error = outcome.reason or result.error_message or "unknown failure"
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
                step.retry_count += 1
                step.status = StepStatus.PENDING
                continue

            if decision.strategy == CorrectionStrategy.FALLBACK:
                step.fallback_count += 1
                step.status = StepStatus.PENDING
                if decision.updated_action:
                    step.objective = decision.updated_action.instruction
                continue

            if decision.strategy == CorrectionStrategy.REPLAN:
                state.replan_count += 1
                step.status = StepStatus.PENDING
                self._planner.replan(state.plan, step.step_id, decision.reason)
                continue

            if decision.strategy == CorrectionStrategy.ASK_USER:
                state.status = CycleStatus.NEEDS_USER_INPUT
                state.failure_reason = decision.reason
                break

            state.status = CycleStatus.ABORTED
            state.failure_reason = decision.reason
            break

        if state.status == CycleStatus.RUNNING:
            if self._all_done(state):
                state.status = CycleStatus.COMPLETED
                state.final_answer = self._build_final_answer(state)
            else:
                state.status = CycleStatus.FAILED
                state.failure_reason = (
                    state.failure_reason or "max rounds reached before completion"
                )

        if state.status == CycleStatus.COMPLETED and not state.final_answer:
            state.final_answer = self._build_final_answer(state)
        return state


def _trim_text(value: str, max_len: int = 1200) -> str:
    text = (value or "").strip()
    if len(text) <= max_len:
        return text
    return f"{text[:max_len]}..."


def build_cycle_plan_payload(state: CycleState) -> dict:
    """将 cycle state 转成前端可直接展示的 payload。"""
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
) -> CycleState:
    """便捷调用入口。"""
    planner = Planner()
    cycle = ManusCycle(
        executor=StepExecutor(step_runner=step_runner),
        planner=planner,
        config=config,
    )
    return cycle.run(goal, available_tools=available_tools)
