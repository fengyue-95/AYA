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
from typing import Annotated, Any, Callable, TypedDict

from manus.contracts import (
    Action,
    CorrectionStrategy,
    CycleState,
    CycleStatus,
    CycleTrace,
    ExecutionResult,
    Plan,
    PlanStep,
    ReplanRecord,
    StepCallRecord,
    StepStatus,
    normalize_execution_mode,
    normalize_internal_rounds,
)
from manus.corrector import StepCorrector
from manus.dag import dag_cycle_error, normalize_dependencies, ready_steps
from manus.evaluator import StepEvaluator
from manus.executor import StepExecutor, StepRunner
from manus.needs_user_input import normalize_needs_user_input_payload
from manus.planner import Planner
from manus.runtime import OrchestrationConfig

try:
    from langgraph.graph import END, START, StateGraph
except Exception:  # noqa: BLE001
    END = "__end__"
    START = "__start__"
    StateGraph = None

CycleEventSink = Callable[[str, dict[str, Any]], None]


def _merge_wave_results(
    left: dict[str, dict[str, Any]],
    right: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    merged = dict(left or {})
    merged.update(dict(right or {}))
    return merged


class ParallelWaveState(TypedDict):
    results: Annotated[dict[str, dict[str, Any]], _merge_wave_results]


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


def _coerce_resume_step_artifacts(snapshot: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    payload = snapshot if isinstance(snapshot, dict) else {}
    artifacts: dict[str, dict[str, Any]] = {}
    top_level = payload.get("step_artifacts")
    if isinstance(top_level, dict):
        for step_id, item in top_level.items():
            if isinstance(item, dict):
                artifacts[str(step_id)] = dict(item)

    rows = payload.get("steps")
    if isinstance(rows, list):
        for item in rows:
            if not isinstance(item, dict):
                continue
            step_id = str(item.get("step_id") or "").strip()
            if not step_id:
                continue
            artifact = item.get("artifact")
            if isinstance(artifact, dict):
                artifacts[step_id] = dict(artifact)
    return artifacts


def _build_prompt_safe_artifact_view(
    artifact: dict[str, Any] | None,
    *,
    text_limit: int = 2000,
    list_limit: int = 5,
) -> dict[str, Any]:
    payload = artifact if isinstance(artifact, dict) else {}
    if not payload:
        return {}
    out: dict[str, Any] = {}
    for key, value in payload.items():
        if key in {"raw_output", "html", "screenshot_base64"}:
            continue
        if isinstance(value, str):
            out[key] = value if len(value) <= text_limit else f"{value[:text_limit]}..."
            continue
        if isinstance(value, list):
            trimmed = value[:list_limit]
            out[key] = trimmed
            continue
        if isinstance(value, dict):
            nested: dict[str, Any] = {}
            for nested_key, nested_value in value.items():
                if isinstance(nested_value, str):
                    nested[nested_key] = (
                        nested_value
                        if len(nested_value) <= text_limit
                        else f"{nested_value[:text_limit]}..."
                    )
                else:
                    nested[nested_key] = nested_value
            out[key] = nested
            continue
        out[key] = value
    return out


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
        raw_depends = item.get("depends_on")
        depends_on: list[str] = []
        if isinstance(raw_depends, list):
            depends_on = [str(dep or "").strip() for dep in raw_depends if str(dep or "").strip()]
        elif isinstance(raw_depends, str):
            depends_on = [part.strip() for part in raw_depends.split(",") if part.strip()]
        if not result_summary and call_history:
            result_summary = _derive_reuse_summary(
                PlanStep(
                    step_id=step_id,
                    objective=objective,
                    completion_criteria=completion_criteria,
                    depends_on=depends_on,
                    call_history=call_history,
                )
            )
        steps.append(
            PlanStep(
                step_id=step_id,
                objective=objective,
                completion_criteria=completion_criteria,
                depends_on=depends_on,
                tool_name=str(item.get("tool_name") or item.get("tool") or "llm").strip() or "llm",
                tool_args=dict(item.get("tool_args") or {}) if isinstance(item.get("tool_args"), dict) else {},
                status=_normalize_resume_step_status(item.get("status")),
                execution_mode=str(item.get("execution_mode") or "").strip() or "decide_once",
                max_internal_rounds=_safe_int(item.get("max_internal_rounds"), default=1, minimum=1),
                retry_count=max(0, int(item.get("retry_count") or 0)),
                fallback_count=max(0, int(item.get("fallback_count") or 0)),
                result_summary=result_summary,
                last_error=last_error,
                call_history=call_history,
            )
        )
    if not steps:
        return None
    normalize_dependencies(steps)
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
    def _ready_steps(state: CycleState) -> list[PlanStep]:
        """返回当前可执行步骤（所有依赖已完成）。"""
        return ready_steps(state.plan.steps)

    @staticmethod
    def _recompute_completed_steps(state: CycleState) -> None:
        """按当前计划快照重算已完成步骤数。"""
        state.completed_steps = sum(1 for step in state.plan.steps if step.status == StepStatus.DONE)

    @staticmethod
    def _append_generated_file(state: CycleState, file_info: dict[str, Any]) -> None:
        """Collect generated files and dedupe by session+relative_path/path."""
        if not isinstance(file_info, dict):
            return
        path = str(file_info.get("path") or "").strip()
        rel = str(file_info.get("relative_path") or "").strip()
        session_id = str(file_info.get("session_id") or state.session_id or "").strip()
        run_id = str(file_info.get("run_id") or state.run_id or "").strip()
        if not path and not rel:
            return
        enriched = dict(file_info)
        enriched["session_id"] = session_id
        enriched["run_id"] = run_id
        signature = f"{session_id}|{run_id}|{rel}|{path}"
        for index, item in enumerate(state.generated_files):
            old_session = str(item.get("session_id") or "").strip()
            old_run = str(item.get("run_id") or "").strip()
            old_rel = str(item.get("relative_path") or "").strip()
            old_path = str(item.get("path") or "").strip()
            if signature == f"{old_session}|{old_run}|{old_rel}|{old_path}":
                state.generated_files[index] = enriched
                return
        state.generated_files.append(enriched)

    @staticmethod
    def _build_ephemeral_state(state: CycleState) -> CycleState:
        """构建只读快照，供并行执行节点隔离使用。"""
        return CycleState(
            goal=state.goal,
            plan=state.plan,
            base_goal=state.base_goal,
            status=state.status,
            current_step_id=state.current_step_id,
            round_index=state.round_index,
            completed_steps=state.completed_steps,
            replan_count=state.replan_count,
            outputs=dict(state.outputs),
            step_artifacts=dict(state.step_artifacts),
            action_fingerprints=list(state.action_fingerprints),
            action_result_cache=dict(state.action_result_cache),
            replan_history=list(state.replan_history),
            awaiting_slots=list(state.awaiting_slots),
            clarification_questions=list(state.clarification_questions),
            trace=list(state.trace),
            final_answer=state.final_answer,
            failure_reason=state.failure_reason,
            session_id=state.session_id,
            run_id=state.run_id,
            root_task_id=state.root_task_id,
            parent_task_id=state.parent_task_id,
            attempt_no=state.attempt_no,
            generated_files=[],
            cancel_event=state.cancel_event,
            pause_event=state.pause_event,
        )

    def _execute_action(
        self,
        state: CycleState,
        step: PlanStep,
        *,
        isolated_state: bool = False,
    ) -> tuple[Action, ExecutionResult, list[dict[str, Any]]]:
        action = self._executor.build_action(step, state)
        exec_state = self._build_ephemeral_state(state) if isolated_state else state
        result = self._executor.execute(action, exec_state)
        generated_files = list(exec_state.generated_files) if isolated_state else []
        return action, result, generated_files

    def _execute_ready_steps_parallel(
        self,
        state: CycleState,
        steps: list[PlanStep],
    ) -> dict[str, dict[str, Any]]:
        """使用 LangGraph 并行执行当前 ready 步骤。"""
        if not steps:
            return {}
        # 单步骤执行，DEFAULT_PARALLEL_EXECUTION_ENABLED并行开关
        if len(steps) == 1 or StateGraph is None or not self._config.parallel_execution_enabled:
            payloads: dict[str, dict[str, Any]] = {}
            for step in steps:
                action, result, generated_files = self._execute_action(state, step, isolated_state=False)
                payloads[step.step_id] = {
                    "action": action,
                    "result": result,
                    "generated_files": generated_files,
                }
            return payloads

        graph = StateGraph(ParallelWaveState)
        for idx, step in enumerate(steps):
            node_name = f"step_{idx}"

            def _make_node(bound_step: PlanStep):
                def _node(_input: ParallelWaveState) -> dict[str, dict[str, dict[str, Any]]]:
                    action, result, generated_files = self._execute_action(
                        state,
                        bound_step,
                        isolated_state=True,
                    )
                    return {
                        "results": {
                            bound_step.step_id: {
                                "action": action,
                                "result": result,
                                "generated_files": generated_files,
                            }
                        }
                    }

                return _node

            graph.add_node(node_name, _make_node(step))
            graph.add_edge(START, node_name)
            graph.add_edge(node_name, END)
        app = graph.compile()
        try:
            output = app.invoke(
                {"results": {}},
                config={
                    "max_concurrency": max(1, int(self._config.parallel_max_workers)),
                },
            )
        except Exception:
            # LangGraph 运行异常时退回串行，保证任务可继续。
            payloads: dict[str, dict[str, Any]] = {}
            for step in steps:
                action, result, generated_files = self._execute_action(state, step, isolated_state=False)
                payloads[step.step_id] = {
                    "action": action,
                    "result": result,
                    "generated_files": generated_files,
                }
            return payloads
        raw_results = output.get("results") if isinstance(output, dict) else {}
        return raw_results if isinstance(raw_results, dict) else {}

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
        original_parent_deps = list(failed_step.depends_on or [])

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
            if idx == 1:
                injected_depends = list(original_parent_deps)
            else:
                injected_depends = [injected_steps[-1].step_id]
            injected_steps.append(
                PlanStep(
                    step_id=new_id,
                    objective=step.objective,
                    completion_criteria=step.completion_criteria,
                    depends_on=injected_depends,
                    tool_name=step.tool_name,
                    tool_args=dict(step.tool_args or {}),
                    execution_mode=step.execution_mode,
                    max_internal_rounds=step.max_internal_rounds,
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
        failed_step.execution_mode = normalize_execution_mode(failed_step.tool_name, "")
        failed_step.max_internal_rounds = normalize_internal_rounds(
            failed_step.execution_mode,
            1,
        )
        failed_step.depends_on = [injected_steps[-1].step_id] if injected_steps else list(original_parent_deps)

        state.outputs.pop(failed_step.step_id, None)
        state.plan.steps = (
            state.plan.steps[:failed_index]
            + injected_steps
            + [failed_step]
            + state.plan.steps[failed_index + 1 :]
        )
        normalize_dependencies(state.plan.steps)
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

    def _enter_needs_user_input(
        self,
        *,
        state: CycleState,
        step: PlanStep,
        payload: dict[str, Any],
    ) -> None:
        """将当前运行切换到现有的 needs_user_input 状态路径。

        这里再次做一次 payload 规整，确保即使上游直接塞入了
        LLM 原始文案，最终对前端展示的仍然是后端模板生成的稳定中文提示。
        """
        normalized_payload = normalize_needs_user_input_payload(
            payload,
            fallback_reason=str(payload.get("reason") or "").strip(),
        ) or dict(payload)
        message = str(
            normalized_payload.get("user_message")
            or normalized_payload.get("reason")
            or "缺少继续执行所需的信息"
        ).strip()
        missing_slots = [
            str(item).strip()
            for item in list(normalized_payload.get("missing_slots") or [])
            if str(item).strip()
        ]
        questions = [
            dict(item)
            for item in list(normalized_payload.get("questions") or [])
            if isinstance(item, dict)
        ]
        step.status = StepStatus.PENDING
        step.last_error = message
        step.result_summary = ""
        state.outputs.pop(step.step_id, None)
        state.status = CycleStatus.NEEDS_USER_INPUT
        state.failure_reason = message
        state.awaiting_slots = missing_slots
        state.clarification_questions = questions
        self._emit(
            "step.updated",
            {
                "step_id": step.step_id,
                "status": step.status.value,
                "result_summary": "",
                "error": _trim_text(message),
            },
        )
        self._emit("plan.created", build_cycle_plan_payload(state))
        self._emit(
            "clarification.requested",
            {
                "needs_input": True,
                "reason": message,
                "missing_slots": missing_slots,
                "questions": questions,
            },
        )
        self._trace(state, step, "needs_user_input", message or "waiting user supplement")

    def _process_step_result(
        self,
        *,
        state: CycleState,
        step: PlanStep,
        action: Action,
        result: ExecutionResult,
        available_tools: list[object] | None,
        generated_files: list[dict[str, Any]] | None = None,
    ) -> tuple[bool, bool]:
        """处理单步执行结果。

        返回：
        - stop_wave: 是否提前结束当前调度波次（例如 replan/abort）
        - stop_loop: 是否提前结束主循环（例如 abort/cancel）
        """
        for file_info in list(generated_files or []):
            self._append_generated_file(state, file_info)

        artifact = result.metadata.get("step_artifact")
        if isinstance(artifact, dict):
            merged_artifact = dict(artifact)
        else:
            merged_artifact = {}
        if generated_files:
            # 生成文件只挂到 artifact/state 上，不再回灌进 prompt 历史。
            # 后续步骤通过状态引用这些文件，避免上下文继续膨胀。
            merged_artifact["generated_files"] = list(generated_files)
            merged_artifact.setdefault("raw_ref", list(generated_files)[0].get("relative_path") or list(generated_files)[0].get("path"))
        if merged_artifact:
            state.step_artifacts[step.step_id] = merged_artifact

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
        needs_user_input_payload = result.metadata.get("needs_user_input_payload")
        if isinstance(needs_user_input_payload, dict):
            self._enter_needs_user_input(
                state=state,
                step=step,
                payload=needs_user_input_payload,
            )
            return True, True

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

        fingerprint = str(result.metadata.get("action_fingerprint") or "").strip()
        if fingerprint:
            state.action_fingerprints.append(fingerprint)

        if outcome.passed:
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
            return False, False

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
            return False, False

        if decision.strategy == CorrectionStrategy.FALLBACK:
            step.fallback_count += 1
            step.status = StepStatus.PENDING
            if decision.updated_action:
                step.objective = decision.updated_action.instruction
                step.tool_name = decision.updated_action.tool or step.tool_name
                step.tool_args = dict(decision.updated_action.tool_args or step.tool_args)
                step.execution_mode = decision.updated_action.execution_mode
                step.max_internal_rounds = decision.updated_action.max_internal_rounds
            self._emit(
                "step.updated",
                {
                    "step_id": step.step_id,
                    "status": step.status.value,
                    "result_summary": _trim_text(step.result_summary),
                    "error": _trim_text(step.last_error),
                },
            )
            return False, False

        if decision.strategy == CorrectionStrategy.REPLAN:
            state.replan_count += 1
            injected = self._inject_replanned_steps(
                state=state,
                failed_step=step,
                reason=decision.reason,
                available_tools=available_tools,
            )
            if not injected:
                step.status = StepStatus.PENDING
                self._planner.replan(state.plan, step.step_id, decision.reason)
            normalize_dependencies(state.plan.steps)
            self._emit("plan.created", build_cycle_plan_payload(state))
            return True, False

        state.status = CycleStatus.ABORTED
        state.failure_reason = decision.reason
        self._emit(
            "run.error",
            {
                "code": "ABORTED",
                "message": state.failure_reason,
            },
        )
        return True, True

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
        #恢复快照中的任务
        plan = _build_plan_from_resume_snapshot(goal, resume_plan_snapshot)
        if plan is None:
            plan = self._planner.create_plan(
                goal,
                available_tools=available_tools,
                session_id=self._session_id,
            )
        #CycleState 代表外层循环，CycleState.plan 代表内层循环，goal是用户原始目标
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
        #恢复运行时回填步骤产物
        state.step_artifacts.update(_coerce_resume_step_artifacts(resume_plan_snapshot))
        #构建任务的依赖关系
        normalize_dependencies(state.plan.steps)
        #DAG 无环检测
        cycle_error = dag_cycle_error(state.plan.steps)
        #DAG存在环结构
        if cycle_error:
            state.status = CycleStatus.FAILED
            state.failure_reason = cycle_error
            self._emit(
                "run.error",
                {"code": "PLAN_HAS_CYCLE", "message": cycle_error},
            )
            return state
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
            if step.step_id not in state.step_artifacts:
                state.step_artifacts[step.step_id] = {
                    "tool_name": step.tool_name,
                    "clean_text": reuse_summary,
                }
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

            ready = self._ready_steps(state)
            if not ready:
                state.status = CycleStatus.FAILED
                state.failure_reason = "no executable step found (dependency deadlock or unfinished prerequisites)"
                self._emit(
                    "run.error",
                    {"code": "NO_READY_STEP", "message": state.failure_reason},
                )
                break

            # 进入新一轮波次执行：可同时执行多个无依赖冲突步骤。
            state.round_index += 1
            for step in ready:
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
                    f"start objective: {step.objective}; tool={step.tool_name}; tool_args={step.tool_args}; "
                    f"depends_on={step.depends_on}",
                )

            wave_results = self._execute_ready_steps_parallel(state, ready)
            stop_loop = False
            for step in ready:
                payload = wave_results.get(step.step_id)
                if not isinstance(payload, dict):
                    action, result, generated_files = self._execute_action(state, step, isolated_state=False)
                else:
                    action = payload.get("action")
                    result = payload.get("result")
                    generated_files = payload.get("generated_files")
                    if not isinstance(action, Action) or not isinstance(result, ExecutionResult):
                        action, result, generated_files = self._execute_action(state, step, isolated_state=False)

                stop_wave, stop_loop = self._process_step_result(
                    state=state,
                    step=step,
                    action=action,
                    result=result,
                    available_tools=available_tools,
                    generated_files=generated_files if isinstance(generated_files, list) else None,
                )
                if stop_wave or stop_loop:
                    break
            state.current_step_id = None
            if stop_loop:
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
                "depends_on": list(step.depends_on),
                "tool_name": step.tool_name,
                "tool_args": dict(step.tool_args or {}),
                "status": step.status.value,
                "execution_mode": step.execution_mode,
                "max_internal_rounds": step.max_internal_rounds,
                "retry_count": step.retry_count,
                "fallback_count": step.fallback_count,
                "result_summary": _trim_text(step.result_summary),
                "last_error": _trim_text(step.last_error),
                "artifact": _build_prompt_safe_artifact_view(state.step_artifacts.get(step.step_id)),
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
        "step_artifacts": {
            step_id: _build_prompt_safe_artifact_view(artifact)
            for step_id, artifact in state.step_artifacts.items()
        },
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
