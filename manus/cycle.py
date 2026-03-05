"""MVP cycle orchestrator.

核心流程：
1. Planner 生成计划
2. Executor 执行动作
3. Evaluator 判断通过/失败
4. Corrector 决定重试/降级/重规划/中止
5. 直到完成或触发终止条件
"""
from __future__ import annotations

import json
from threading import Event
from typing import Any, Callable

from manus.contracts import (
    CorrectionStrategy,
    CycleState,
    CycleStatus,
    CycleTrace,
    Plan,
    PlanStep,
    ReplanRecord,
    StepCallRecord,
    StepStatus,
)
from manus.corrector import StepCorrector
from manus.evaluator import StepEvaluator
from manus.executor import StepExecutor, StepRunner
from manus.planner import Planner
from manus.runtime import OrchestrationConfig

CycleEventSink = Callable[[str, dict[str, Any]], None]


def _normalize_resume_step_status(raw: Any) -> StepStatus:
    text = str(raw or "").strip().lower()
    if text in {"done", "completed"}:
        return StepStatus.DONE
    if text in {"skipped"}:
        return StepStatus.SKIPPED
    # unfinished 状态一律回退到 pending，继续执行时不重跑已完成步骤。
    return StepStatus.PENDING


def _safe_int(value: Any, default: int = 0, minimum: int = 0) -> int:
    try:
        parsed = int(value)
    except Exception:
        parsed = default
    return max(minimum, parsed)


def _coerce_call_history(raw_calls: Any) -> list[StepCallRecord]:
    rows = raw_calls if isinstance(raw_calls, list) else []
    history: list[StepCallRecord] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        request = item.get("request")
        response = item.get("response")
        history.append(
            StepCallRecord(
                round_index=_safe_int(item.get("round_index"), default=0, minimum=0),
                method=str(item.get("method") or "tool.call").strip() or "tool.call",
                tool_name=str(item.get("tool_name") or "").strip(),
                request=request if isinstance(request, dict) else {},
                response=response if isinstance(response, dict) else {},
            )
        )
    return history


def _derive_reuse_summary(step: PlanStep, *, max_len: int = 2400) -> str:
    summary = (step.result_summary or "").strip()
    if summary:
        return summary
    for call in reversed(step.call_history):
        response = call.response if isinstance(call.response, dict) else {}
        output = response.get("output")
        if isinstance(output, str) and output.strip():
            text = output.strip()
            return text if len(text) <= max_len else text[:max_len]
        if isinstance(output, (dict, list)):
            try:
                text = json.dumps(output, ensure_ascii=False)
            except Exception:
                text = str(output)
            text = text.strip()
            if text:
                return text if len(text) <= max_len else text[:max_len]
    return ""


def _build_plan_from_resume_snapshot(goal: str, snapshot: dict[str, Any] | None) -> Plan | None:
    payload = snapshot if isinstance(snapshot, dict) else {}
    rows = payload.get("steps")
    if not isinstance(rows, list) or not rows:
        return None

    steps: list[PlanStep] = []
    for index, item in enumerate(rows, start=1):
        if not isinstance(item, dict):
            continue
        step_id = str(item.get("step_id") or f"s{index}").strip() or f"s{index}"
        objective = str(item.get("objective") or step_id).strip() or step_id
        completion_criteria = str(item.get("completion_criteria") or "").strip()
        result_summary = str(item.get("result_summary") or "").strip()
        last_error = str(item.get("last_error") or "").strip()
        call_history = _coerce_call_history(item.get("calls"))
        if not result_summary and call_history:
            result_summary = _derive_reuse_summary(
                PlanStep(
                    step_id=step_id,
                    objective=objective,
                    completion_criteria=completion_criteria,
                    call_history=call_history,
                )
            )
        steps.append(
            PlanStep(
                step_id=step_id,
                objective=objective,
                completion_criteria=completion_criteria,
                status=_normalize_resume_step_status(item.get("status")),
                retry_count=max(0, int(item.get("retry_count") or 0)),
                fallback_count=max(0, int(item.get("fallback_count") or 0)),
                result_summary=result_summary,
                last_error=last_error,
                call_history=call_history,
            )
        )
    if not steps:
        return None
    return Plan(goal=str(goal or "").strip(), steps=steps)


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
        pause_event: Event | None = None,
        session_id: str | None = None,
        run_id: str | None = None,
    ) -> None:
        self._planner = planner or Planner()
        self._executor = executor or StepExecutor()
        self._evaluator = evaluator or StepEvaluator()
        self._corrector = corrector or StepCorrector()
        self._config = config or OrchestrationConfig.from_env()
        self._event_sink = event_sink
        self._cancel_event = cancel_event
        self._pause_event = pause_event
        self._session_id = session_id
        self._run_id = run_id
        # 事件入口统一化：
        # - 所有 cycle 事件通过 _emit 发出；
        # - executor 内部 tool.request/tool.response 也绑定到 _emit；
        # 这样可保证上层（WS reducer）看到的是一条统一事件流，而非多处散射出口。
        self._executor.bind_event_sink(self._emit)

    def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        """向上层派发实时事件（失败不影响编排主流程）。

        入口约束：
        - 本类内禁止直接调用外部 sink，必须统一走 _emit；
        - payload 非 dict 时自动兜底包装，避免上层 reducer 解析失败；
        - 上层异常不反抛，避免阻塞编排主链路。
        """
        safe_payload = payload if isinstance(payload, dict) else {"value": payload}
        if self._event_sink is None:
            return
        try:
            self._event_sink(event_type, safe_payload)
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
    def _recompute_completed_steps(state: CycleState) -> None:
        """按当前计划快照重算已完成步骤数。"""
        state.completed_steps = sum(1 for step in state.plan.steps if step.status == StepStatus.DONE)

    @staticmethod
    def _build_replan_goal(state: CycleState, failed_step: PlanStep, reason: str) -> str:
        """基于失败步骤构造局部重规划目标。"""
        detail = (reason or failed_step.last_error or "上一步失败").strip()
        return (
            f"原任务目标：{state.goal}\n"
            f"失败步骤目标：{failed_step.objective}\n"
            f"失败步骤完成判据：{failed_step.completion_criteria}\n"
            f"失败原因：{detail}\n"
            "请仅围绕该失败步骤重新拆分可执行子步骤，并给出可验证输出。"
        )

    def _inject_replanned_steps(
        self,
        state: CycleState,
        failed_step: PlanStep,
        reason: str,
        available_tools: list[object] | None = None,
    ) -> bool:
        """用 create_plan 产出的子计划替换失败步骤。

        返回值：
        - True: 注入成功，已写回 state.plan.steps
        - False: 无法注入（例如 planner 返回空），由上层决定是否走旧兜底
        """
        try:
            failed_index = next(
                idx for idx, step in enumerate(state.plan.steps) if step.step_id == failed_step.step_id
            )
        except StopIteration:
            return False

        replan_goal = self._build_replan_goal(state, failed_step, reason)
        replanned = self._planner.create_plan(
            replan_goal,
            available_tools=available_tools,
            session_id=self._session_id,
        )
        if not replanned.steps:
            return False

        # 保障 step_id 唯一，避免与历史步骤冲突。
        existing_ids = {step.step_id for step in state.plan.steps}
        existing_ids.discard(failed_step.step_id)

        injected_steps: list[PlanStep] = []
        for idx, step in enumerate(replanned.steps, start=1):
            if not step.objective.strip():
                continue
            base_id = f"{failed_step.step_id}.rp{state.replan_count}.{idx}"
            new_id = base_id
            duplicate_index = 1
            while new_id in existing_ids:
                duplicate_index += 1
                new_id = f"{base_id}_{duplicate_index}"
            existing_ids.add(new_id)
            injected_steps.append(
                PlanStep(
                    step_id=new_id,
                    objective=step.objective,
                    completion_criteria=step.completion_criteria,
                    tool_name=step.tool_name,
                    tool_args=dict(step.tool_args or {}),
                    status=StepStatus.PENDING,
                )
            )
        if not injected_steps:
            return False

        # 子步骤完成后仍需回到父步骤做最终复核，避免“子步骤跑完即任务结束”。
        parent_objective = failed_step.objective.strip()
        if not parent_objective.startswith("基于子步骤结果复核并完成："):
            parent_objective = f"基于子步骤结果复核并完成：{parent_objective}"
        failed_step.objective = parent_objective
        failed_step.status = StepStatus.PENDING
        failed_step.retry_count = 0
        failed_step.fallback_count = 0
        failed_step.last_error = ""
        failed_step.result_summary = ""
        failed_step.tool_name = "llm"
        failed_step.tool_args = {}

        state.outputs.pop(failed_step.step_id, None)
        state.plan.steps = (
            state.plan.steps[:failed_index]
            + injected_steps
            + [failed_step]
            + state.plan.steps[failed_index + 1 :]
        )
        replanned_step_ids = [item.step_id for item in injected_steps] + [failed_step.step_id]
        mapping = ReplanRecord(
            round_index=state.round_index,
            reason=reason,
            replaced_step_id=failed_step.step_id,
            new_step_ids=replanned_step_ids,
        )
        state.replan_history.append(mapping)
        self._emit(
            "replan.applied",
            {
                "round_index": state.round_index,
                "reason": reason,
                "replaced_step_id": failed_step.step_id,
                "new_step_ids": replanned_step_ids,
            },
        )
        state.current_step_id = None
        self._recompute_completed_steps(state)
        self._trace(
            state,
            injected_steps[0],
            "replan",
            (
                f"replace failed step={failed_step.step_id} with {len(injected_steps)} sub-step(s)"
                f" and keep parent step for verification; "
                f"reason={reason}"
            ),
        )
        return True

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

    def run(
        self,
        goal: str,
        available_tools: list[object] | None = None,
        confirmed_slots: list[str] | None = None,
        resume_plan_snapshot: dict[str, Any] | None = None,
        root_task_id: str = "",
        parent_task_id: str = "",
        attempt_no: int = 1,
        base_goal: str = "",
    ) -> CycleState:
        """执行一次编排任务。

        设计原则：
        - 单轮只处理一个步骤（可观测、易回滚）
        - 每轮都会写 trace/call_history，方便前端展示和排障
        - 所有退出路径都归一为 CycleStatus
        """
        plan = _build_plan_from_resume_snapshot(goal, resume_plan_snapshot)
        if plan is None:
            plan = self._planner.create_plan(
                goal,
                available_tools=available_tools,
                session_id=self._session_id,
            )
        state = CycleState(
            goal=goal,
            plan=plan,
            base_goal=str(base_goal or goal or "").strip(),
            cancel_event=self._cancel_event,
            pause_event=self._pause_event,
            session_id=str(self._session_id or "").strip(),
            run_id=str(self._run_id or "").strip(),
            root_task_id=str(root_task_id or "").strip() or str(self._run_id or "").strip(),
            parent_task_id=str(parent_task_id or "").strip(),
            attempt_no=max(1, int(attempt_no or 1)),
        )
        # 恢复执行时保留已完成步骤产出，避免重复执行 done 步骤。
        for step in state.plan.steps:
            if step.status != StepStatus.DONE:
                continue
            reuse_summary = _derive_reuse_summary(step)
            if not reuse_summary:
                continue
            state.outputs[step.step_id] = reuse_summary
            if not step.result_summary.strip():
                step.result_summary = reuse_summary
        self._recompute_completed_steps(state)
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

        _ = confirmed_slots

        while state.status == CycleStatus.RUNNING and state.round_index < self._config.max_rounds:
            if state.pause_event is not None and state.pause_event.is_set():
                state.status = CycleStatus.PAUSED
                state.failure_reason = "paused by user"
                self._emit(
                    "run.paused",
                    {
                        "code": "PAUSED",
                        "message": state.failure_reason,
                        "completed_steps": state.completed_steps,
                        "total_steps": len(state.plan.steps),
                        "can_continue": True,
                        "resume_from_task_id": state.parent_task_id,
                    },
                )
                break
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
                {
                    "step_id": step.step_id,
                    "status": step.status.value,
                    "round_index": state.round_index,
                },
            )
            self._trace(
                state,
                step,
                "start",
                f"start objective: {step.objective}; tool={step.tool_name}; tool_args={step.tool_args}",
            )

            action = self._executor.build_action(step, state)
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
                    step.tool_name = decision.updated_action.tool or step.tool_name
                    step.tool_args = dict(decision.updated_action.tool_args or step.tool_args)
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
                # 重规划：以当前失败步骤目标为输入重新 create_plan，并注入当前流程。
                state.replan_count += 1
                injected = self._inject_replanned_steps(
                    state=state,
                    failed_step=step,
                    reason=decision.reason,
                    available_tools=available_tools,
                )
                if not injected:
                    # 兜底兼容：若子计划注入失败，保留旧最小影响重规划逻辑。
                    step.status = StepStatus.PENDING
                    self._planner.replan(state.plan, step.step_id, decision.reason)
                self._emit("plan.created", build_cycle_plan_payload(state))
                continue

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
                    "final_answer": state.final_answer,
                    "generated_files": list(state.generated_files),
                },
            )
        return state


def _trim_text(value: str, max_len: int = 1200) -> str:
    """裁剪长文本，避免前端 payload 过大。"""
    # text = (value or "").strip()
    # if len(text) <= max_len:
    #     return text
    # return f"{text[:max_len]}..."
    _ = max_len
    return (value or "").strip()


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
                "status": step.status.value,
                "retry_count": step.retry_count,
                "fallback_count": step.fallback_count,
                "result_summary": _trim_text(step.result_summary),
                "last_error": _trim_text(step.last_error),
                "calls": calls,
            }
        )
    return {
        "run_id": state.run_id,
        "task_id": state.run_id,
        "base_goal": state.base_goal,
        "root_task_id": state.root_task_id,
        "resume_from_task_id": state.parent_task_id,
        "attempt_no": state.attempt_no,
        "can_continue": state.status == CycleStatus.PAUSED,
        "goal": state.goal,
        "status": state.status.value,
        "round_index": state.round_index,
        "completed_steps": state.completed_steps,
        "replan_count": state.replan_count,
        "awaiting_slots": list(state.awaiting_slots),
        "clarification_questions": list(state.clarification_questions),
        "replan_history": [
            {
                "round_index": item.round_index,
                "reason": item.reason,
                "replaced_step_id": item.replaced_step_id,
                "new_step_ids": list(item.new_step_ids),
            }
            for item in state.replan_history
        ],
        "failure_reason": _trim_text(state.failure_reason),
        "final_answer": _trim_text(state.final_answer),
        "generated_files": list(state.generated_files),
        "steps": steps,
    }


def run_cycle(
    goal: str,
    step_runner: StepRunner | None = None,
    config: OrchestrationConfig | None = None,
    available_tools: list[object] | None = None,
    event_sink: CycleEventSink | None = None,
    cancel_event: Event | None = None,
    pause_event: Event | None = None,
    confirmed_slots: list[str] | None = None,
    resume_plan_snapshot: dict[str, Any] | None = None,
    root_task_id: str = "",
    parent_task_id: str = "",
    attempt_no: int = 1,
    base_goal: str = "",
    session_id: str | None = None,
    run_id: str | None = None,
) -> CycleState:
    """便捷调用入口。

    该函数负责组装默认组件，适合业务层直接调用。
    """
    planner = Planner()
    cycle = ManusCycle(
        executor=StepExecutor(step_runner=step_runner),
        planner=planner,
        config=config,
        event_sink=event_sink,
        cancel_event=cancel_event,
        pause_event=pause_event,
        session_id=session_id,
        run_id=run_id,
    )
    return cycle.run(
        goal,
        available_tools=available_tools,
        confirmed_slots=confirmed_slots,
        resume_plan_snapshot=resume_plan_snapshot,
        root_task_id=root_task_id,
        parent_task_id=parent_task_id,
        attempt_no=attempt_no,
        base_goal=base_goal,
    )
