"""Manus 事件状态机定义（RunFSM + StepFSM + reducer）。

本模块是“事件驱动编排”的核心纯函数层，主要负责三件事：
1) 状态定义：声明 run/step 的允许状态与转换关系；
2) 状态归约：将一条 canonical event 应用到当前 RunState，得到新状态；
3) 副作用描述：只返回“应该做什么”（persist / emit），不直接执行 IO。

关键约束：
- reducer 必须是可重放的：同样输入必须得到同样输出；
- reducer 不依赖外部服务（数据库、Redis、网络）；
- 非法事件（乱序、越权转换、终态后非法写入）统一拒绝并返回 dead-letter effect。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import TypeAdapter

from api.entity.manus_event_schema import (
    AssistantFinalEvent,
    CanonicalEvent,
    CanonicalEventType,
    ClarificationQuestion,
    ClarificationRequestedEvent,
    DeadLetterEffect,
    EmitUiEffect,
    PersistEventEffect,
    PersistSnapshotEffect,
    ReduceResult,
    ReplanAppliedEvent,
    ReplanHistoryItem,
    RunAcceptedEvent,
    RunPausedEvent,
    RunCancelledEvent,
    RunCompletedEvent,
    RunFailedEvent,
    RunReplayedEvent,
    RunState,
    RunStatus,
    StepCallState,
    StepState,
    StepStartedEvent,
    StepStatus,
    StepUpdatedEvent,
    ToolRequestedEvent,
    ToolRespondedEvent,
    TurnMode,
    UserNewIntentReceivedEvent,
    UserSupplementReceivedEvent,
    PlanCreatedEvent,
)

# 统一事件解析器：
# - 输入原始 dict；
# - 基于 discriminator(type) 解析到具体事件模型；
# - 在进入 reducer 前完成基础字段校验。
_CANONICAL_EVENT_ADAPTER = TypeAdapter(CanonicalEvent)


# Run 状态机转移表。
#
# 读取方式：
# - key: 当前 run 状态（RunStatus）
# - value: 事件类型到目标状态的映射（CanonicalEventType -> RunStatus）
#
# 语义说明：
# - INIT 只能被 RUN_ACCEPTED 推进；
# - COMPLETED/FAILED/ABORTED 视为终态，只允许回放或开启新意图；
# - WAITING_USER 允许接收计划/回答快照更新，但仅在用户补充后回到 RUNNING。
RUN_TRANSITIONS: dict[RunStatus, dict[CanonicalEventType, RunStatus]] = {
    RunStatus.INIT: {
        CanonicalEventType.RUN_ACCEPTED: RunStatus.ACCEPTED,
    },
    RunStatus.ACCEPTED: {
        CanonicalEventType.PLAN_CREATED: RunStatus.PLANNING,
        # 兼容 fallback 单次链路：可能没有 plan/step 事件，直接产出最终回答并收口。
        CanonicalEventType.ASSISTANT_FINAL: RunStatus.RUNNING,
        CanonicalEventType.RUN_PAUSED: RunStatus.PAUSED,
        CanonicalEventType.RUN_COMPLETED: RunStatus.COMPLETED,
        CanonicalEventType.RUN_FAILED: RunStatus.FAILED,
        CanonicalEventType.RUN_CANCELLED: RunStatus.ABORTED,
    },
    RunStatus.PLANNING: {
        CanonicalEventType.STEP_STARTED: RunStatus.RUNNING,
        CanonicalEventType.CLARIFICATION_REQUESTED: RunStatus.WAITING_USER,
        CanonicalEventType.RUN_PAUSED: RunStatus.PAUSED,
        CanonicalEventType.RUN_COMPLETED: RunStatus.COMPLETED,
        CanonicalEventType.RUN_FAILED: RunStatus.FAILED,
        CanonicalEventType.RUN_CANCELLED: RunStatus.ABORTED,
    },
    RunStatus.RUNNING: {
        CanonicalEventType.PLAN_CREATED: RunStatus.PLANNING,
        CanonicalEventType.STEP_STARTED: RunStatus.RUNNING,
        CanonicalEventType.TOOL_REQUESTED: RunStatus.RUNNING,
        CanonicalEventType.TOOL_RESPONDED: RunStatus.RUNNING,
        CanonicalEventType.STEP_UPDATED: RunStatus.RUNNING,
        CanonicalEventType.REPLAN_APPLIED: RunStatus.RUNNING,
        CanonicalEventType.CLARIFICATION_REQUESTED: RunStatus.WAITING_USER,
        CanonicalEventType.ASSISTANT_FINAL: RunStatus.RUNNING,
        CanonicalEventType.RUN_PAUSED: RunStatus.PAUSED,
        CanonicalEventType.RUN_COMPLETED: RunStatus.COMPLETED,
        CanonicalEventType.RUN_FAILED: RunStatus.FAILED,
        CanonicalEventType.RUN_CANCELLED: RunStatus.ABORTED,
    },
    RunStatus.WAITING_USER: {
        # 澄清阶段仍可能收到计划刷新与助手追问文本，状态保持 waiting_user。
        CanonicalEventType.PLAN_CREATED: RunStatus.WAITING_USER,
        CanonicalEventType.ASSISTANT_FINAL: RunStatus.WAITING_USER,
        CanonicalEventType.USER_SUPPLEMENT_RECEIVED: RunStatus.RUNNING,
        CanonicalEventType.USER_NEW_INTENT_RECEIVED: RunStatus.ACCEPTED,
        CanonicalEventType.RUN_PAUSED: RunStatus.PAUSED,
        CanonicalEventType.RUN_FAILED: RunStatus.FAILED,
        CanonicalEventType.RUN_CANCELLED: RunStatus.ABORTED,
    },
    RunStatus.PAUSED: {
        CanonicalEventType.RUN_REPLAYED: RunStatus.PAUSED,
        CanonicalEventType.USER_NEW_INTENT_RECEIVED: RunStatus.ACCEPTED,
    },
    RunStatus.COMPLETED: {
        CanonicalEventType.RUN_REPLAYED: RunStatus.COMPLETED,
        CanonicalEventType.USER_NEW_INTENT_RECEIVED: RunStatus.ACCEPTED,
    },
    RunStatus.FAILED: {
        CanonicalEventType.RUN_REPLAYED: RunStatus.FAILED,
        CanonicalEventType.USER_NEW_INTENT_RECEIVED: RunStatus.ACCEPTED,
    },
    RunStatus.ABORTED: {
        CanonicalEventType.RUN_REPLAYED: RunStatus.ABORTED,
        CanonicalEventType.USER_NEW_INTENT_RECEIVED: RunStatus.ACCEPTED,
    },
}


# Step 状态机转移表。
#
# 语义说明：
# - pending -> active：调度器选中并开始执行；
# - active -> done/failed/skipped/pending：执行后进入对应状态；
# - failed -> pending：允许重试该步骤；
# - done/skipped：默认是稳定终态（本实现仅允许幂等写回自身）。
STEP_STATUS_TRANSITIONS: dict[StepStatus, set[StepStatus]] = {
    StepStatus.PENDING: {StepStatus.ACTIVE},
    StepStatus.ACTIVE: {StepStatus.PENDING, StepStatus.DONE, StepStatus.FAILED, StepStatus.SKIPPED},
    StepStatus.FAILED: {StepStatus.PENDING, StepStatus.FAILED},
    StepStatus.DONE: {StepStatus.DONE},
    StepStatus.SKIPPED: {StepStatus.SKIPPED},
}


def parse_canonical_event(raw: dict[str, Any]) -> CanonicalEvent:
    """将原始事件解析为强类型事件对象。

    参数:
    - raw: 外部输入的事件字典（通常来自 WS/队列/日志回放）。

    返回:
    - CanonicalEvent 子类型实例（如 PlanCreatedEvent、ToolRespondedEvent）。
    """
    return _CANONICAL_EVENT_ADAPTER.validate_python(raw)


def _to_event_type(event: CanonicalEvent) -> CanonicalEventType:
    """从事件对象中提取统一事件类型枚举。"""
    return CanonicalEventType(str(getattr(event, "type")))


def _dedupe_ordered(values: list[str]) -> list[str]:
    """去重且保持原顺序。

    用于 awaiting_slots 等“顺序有展示意义”的字段。
    """
    seen: set[str] = set()
    out: list[str] = []
    for item in values:
        value = str(item or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out


def _now() -> datetime:
    """返回 UTC 当前时间。

    该时间仅用于本地兜底（例如事件缺失 ts），不应替代事件真实发生时间。
    """
    return datetime.now(timezone.utc)


def _coerce_step_status(raw: str | None, default: StepStatus) -> StepStatus | None:
    """将外部字符串安全转换为 StepStatus。

    返回值约定：
    - 传入为空：返回 default；
    - 传入非法值：返回 None（由调用方决定 reject 或兜底）。
    """
    value = str(raw or "").strip().lower()
    if not value:
        return default
    try:
        return StepStatus(value)
    except ValueError:
        return None


def _new_state_from_event(event: CanonicalEvent) -> RunState:
    """根据首条事件初始化 RunState。

    设计上允许 state=None 进入 reducer，便于首次事件直接驱动状态机启动。
    """
    ts = event.ts if isinstance(event.ts, datetime) else _now()
    return RunState(
        run_id=event.run_id,
        thread_id=event.thread_id,
        turn_id=event.turn_id,
        goal="",
        base_goal="",
        root_task_id=event.run_id,
        parent_task_id="",
        attempt_no=1,
        can_continue=False,
        status=RunStatus.INIT,
        mode=TurnMode.NEW_INTENT,
        last_seq=0,
        terminal_emitted=False,
        current_step_id="",
        completed_steps=0,
        total_steps=0,
        failure_reason="",
        final_answer="",
        awaiting_slots=[],
        clarification_questions=[],
        replan_history=[],
        steps={},
        created_at=ts,
        updated_at=ts,
    )


def _reject(state: RunState, event: CanonicalEvent, reason: str) -> ReduceResult:
    """拒绝事件并生成 dead-letter 副作用。

    注意：
    - 被拒绝事件不会更新 state.last_seq；
    - 上层可将 dead-letter 落库，供排查乱序/协议不一致问题。
    """
    dead_letter = DeadLetterEffect(
        type="dead_letter",
        event=event.model_dump(mode="json"),
        reason=reason,
    )
    return ReduceResult(
        state=state,
        accepted=False,
        reason=reason,
        effects=[dead_letter],
    )


def _allow_with_effects(state: RunState, event: CanonicalEvent) -> ReduceResult:
    """接纳事件并返回统一副作用集合。

    effect 顺序约定：
    1) persist_event: 先记事实日志（事件）；
    2) persist_snapshot: 再记聚合态快照；
    3) emit_ui: 最后推送给前端。
    """
    event_dump = event.model_dump(mode="json")
    effects = [
        PersistEventEffect(type="persist_event", event=event_dump),
        PersistSnapshotEffect(type="persist_snapshot", run_id=state.run_id, snapshot=state),
        EmitUiEffect(type="emit_ui", event=event_dump),
    ]
    return ReduceResult(state=state, accepted=True, reason="", effects=effects)


def _is_terminal(status: RunStatus) -> bool:
    """判断 run 是否已进入终态。"""
    return status in {RunStatus.PAUSED, RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.ABORTED}


def _next_run_status(current: RunStatus, event_type: CanonicalEventType) -> RunStatus | None:
    """查询 run 状态转移结果，不存在则返回 None。"""
    return RUN_TRANSITIONS.get(current, {}).get(event_type)


def _apply_plan_created(state: RunState, event: PlanCreatedEvent) -> None:
    """应用 plan.created 事件。

    采用“全量快照覆盖”策略：
    - 当前步骤索引会被完整替换；
    - 计数、待补槽位、追问列表、replan 历史同步刷新。
    """
    payload = event.payload
    state.can_continue = False
    goal_text = str(payload.goal or "").strip()
    if goal_text:
        state.goal = goal_text
        if not state.base_goal:
            state.base_goal = goal_text
    # 直接用新计划覆盖老步骤，避免旧步骤残留污染后续执行。
    state.steps = {}
    for item in payload.steps:
        step_status = _coerce_step_status(item.status, StepStatus.PENDING) or StepStatus.PENDING
        state.steps[item.step_id] = StepState(
            step_id=item.step_id,
            objective=item.objective,
            completion_criteria=item.completion_criteria,
            tool_name=item.tool_name,
            tool_args=dict(item.tool_args or {}),
            status=step_status,
            retry_count=int(item.retry_count or 0),
            fallback_count=int(item.fallback_count or 0),
            result_summary=str(item.result_summary or ""),
            last_error=str(item.last_error or ""),
            calls={},
        )
    # 统一回算计数，保证 completed/total 与步骤状态一致。
    state.total_steps = len(state.steps)
    state.completed_steps = sum(1 for step in state.steps.values() if step.status == StepStatus.DONE)
    state.failure_reason = str(payload.failure_reason or "")
    state.final_answer = str(payload.final_answer or "")
    state.awaiting_slots = _dedupe_ordered(list(payload.awaiting_slots or []))
    state.clarification_questions = [
        ClarificationQuestion.model_validate(row)
        for row in list(payload.clarification_questions or [])
        if isinstance(row, dict)
    ]
    state.replan_history = [
        ReplanHistoryItem.model_validate(row)
        for row in list(payload.replan_history or [])
        if isinstance(row, dict)
    ]


def _apply_step_started(state: RunState, event: StepStartedEvent) -> str | None:
    """应用 step.started。

    返回:
    - None: 应用成功；
    - str: 失败原因（由 reducer 统一转为 reject）。
    """
    step = state.steps.get(event.payload.step_id)
    if step is None:
        return f"step not found: {event.payload.step_id}"
    target = _coerce_step_status(event.payload.status, StepStatus.ACTIVE)
    if target is None:
        return f"invalid step status: {event.payload.status}"
    if target not in STEP_STATUS_TRANSITIONS.get(step.status, set()):
        return f"invalid step transition: {step.status.value} -> {target.value}"
    step.status = target
    # current_step_id 仅在 ACTIVE 时生效，用于 UI 高亮“当前执行步骤”。
    state.current_step_id = step.step_id if target == StepStatus.ACTIVE else ""
    return None


def _apply_tool_requested(state: RunState, event: ToolRequestedEvent) -> str | None:
    """应用 tool.requested，建立或更新调用轨迹（call state）。"""
    step = state.steps.get(event.payload.step_id)
    if step is None:
        return f"step not found: {event.payload.step_id}"
    call_id = event.payload.call_id
    call = step.calls.get(call_id)
    if call is None:
        # 首次出现 call_id：创建调用记录并保存请求快照。
        call = StepCallState(
            call_id=call_id,
            round_index=int(event.payload.round_index or 0),
            method="tool.call",
            tool_name=event.payload.tool_name,
            request=dict(event.payload.request or {}),
            response={},
        )
        step.calls[call_id] = call
    else:
        # 重复 call_id：按最新请求覆盖（用于同 call 的参数修正场景）。
        call.round_index = int(event.payload.round_index or call.round_index)
        call.method = "tool.call"
        call.tool_name = event.payload.tool_name or call.tool_name
        call.request = dict(event.payload.request or call.request)
    return None


def _apply_tool_responded(state: RunState, event: ToolRespondedEvent) -> str | None:
    """应用 tool.responded，补齐调用响应与执行结果。"""
    step = state.steps.get(event.payload.step_id)
    if step is None:
        return f"step not found: {event.payload.step_id}"
    call_id = event.payload.call_id
    call = step.calls.get(call_id)
    if call is None:
        # 兼容“先收到响应后收到请求”的异常顺序：先占位，后续可补 request。
        call = StepCallState(
            call_id=call_id,
            round_index=int(event.payload.round_index or 0),
            method="tool.call",
            tool_name=event.payload.tool_name,
            request={},
            response={},
        )
        step.calls[call_id] = call
    # 用响应覆盖执行结果字段。
    call.method = "tool.call"
    call.tool_name = event.payload.tool_name or call.tool_name
    call.round_index = int(event.payload.round_index or call.round_index)
    call.response = dict(event.payload.response or {})
    call.success = event.payload.success
    call.duration_ms = event.payload.duration_ms
    return None


def _apply_step_updated(state: RunState, event: StepUpdatedEvent) -> str | None:
    """应用 step.updated，推进步骤状态并回写摘要/错误。"""
    step = state.steps.get(event.payload.step_id)
    if step is None:
        return f"step not found: {event.payload.step_id}"
    target = _coerce_step_status(event.payload.status, StepStatus.PENDING)
    if target is None:
        return f"invalid step status: {event.payload.status}"
    if target not in STEP_STATUS_TRANSITIONS.get(step.status, set()):
        return f"invalid step transition: {step.status.value} -> {target.value}"
    step.status = target
    step.result_summary = str(event.payload.result_summary or "")
    step.last_error = str(event.payload.error or "")
    if target != StepStatus.ACTIVE and state.current_step_id == step.step_id:
        state.current_step_id = ""
    # 每次步骤更新后重算计数，避免计数字段被多处逻辑分散维护。
    state.completed_steps = sum(1 for item in state.steps.values() if item.status == StepStatus.DONE)
    state.total_steps = len(state.steps)
    return None


def _apply_replan_applied(state: RunState, event: ReplanAppliedEvent) -> None:
    """记录 replan 映射历史，便于审计“旧步骤 -> 新步骤”关系。"""
    state.replan_history.append(
        ReplanHistoryItem(
            round_index=int(event.payload.round_index or 0),
            reason=event.payload.reason,
            replaced_step_id=event.payload.replaced_step_id,
            new_step_ids=list(event.payload.new_step_ids or []),
        )
    )


def _apply_clarification_requested(state: RunState, event: ClarificationRequestedEvent) -> None:
    """进入澄清补充阶段，等待用户提供缺失信息。"""
    state.awaiting_slots = _dedupe_ordered(list(event.payload.missing_slots or []))
    state.clarification_questions = list(event.payload.questions or [])
    state.failure_reason = str(event.payload.reason or "")
    state.mode = TurnMode.SUPPLEMENT_INCREMENTAL


def _apply_assistant_final(state: RunState, event: AssistantFinalEvent) -> None:
    """记录最终回答文本（可被 run.completed 再次覆盖修正）。"""
    state.final_answer = str(event.payload.text or "")


def _apply_run_accepted(state: RunState, event: RunAcceptedEvent) -> None:
    """应用 run.accepted 元数据（任务链继承信息）。"""
    payload = event.payload
    state.parent_task_id = str(payload.resume_from_task_id or "").strip()
    state.root_task_id = str(payload.root_task_id or "").strip() or state.root_task_id or state.run_id
    state.attempt_no = max(1, int(payload.attempt_no or state.attempt_no or 1))
    base_goal = str(payload.base_goal or "").strip()
    if base_goal:
        state.base_goal = base_goal
        if not state.goal:
            state.goal = base_goal
    if state.parent_task_id:
        state.mode = TurnMode.SUPPLEMENT_INCREMENTAL
    state.can_continue = False


def _apply_run_paused(state: RunState, event: RunPausedEvent) -> None:
    """应用 run.paused（当前尝试冻结，可继续）。"""
    state.failure_reason = str(event.payload.message or "")
    state.terminal_emitted = True
    state.can_continue = True


def _apply_run_completed(state: RunState, event: RunCompletedEvent) -> None:
    """应用 run.completed，收敛为成功终态字段。"""
    state.completed_steps = int(event.payload.completed_steps or state.completed_steps)
    state.total_steps = int(event.payload.total_steps or state.total_steps)
    if str(event.payload.final_answer or "").strip():
        state.final_answer = str(event.payload.final_answer)
    state.failure_reason = ""
    state.terminal_emitted = True
    state.can_continue = False


def _apply_run_failed(state: RunState, event: RunFailedEvent | RunCancelledEvent) -> None:
    """应用 run.failed/run.cancelled，共享失败字段处理逻辑。"""
    state.failure_reason = str(event.payload.message or "")
    state.terminal_emitted = True
    state.can_continue = False


def _apply_user_supplement(state: RunState, event: UserSupplementReceivedEvent) -> None:
    """应用用户补充输入，尝试消解 awaiting_slots。"""
    state.mode = TurnMode.SUPPLEMENT_INCREMENTAL
    if not state.awaiting_slots:
        return
    resolved = {str(item).strip() for item in list(event.payload.resolved_slots or []) if str(item).strip()}
    if not resolved:
        # 最小策略：未提供 resolved_slots 时，视为本次补充覆盖全部待补槽位。
        state.awaiting_slots = []
        state.clarification_questions = []
        return
    state.awaiting_slots = [slot for slot in state.awaiting_slots if slot not in resolved]
    if not state.awaiting_slots:
        state.clarification_questions = []


def _apply_user_new_intent(state: RunState) -> None:
    """同一 thread 下启动新任务时，重置执行态但保留 run/thread 标识。

    这保证前端可在同一会话中继续发起任务，但旧任务状态不会污染新任务。
    """
    state.status = RunStatus.ACCEPTED
    state.mode = TurnMode.NEW_INTENT
    state.terminal_emitted = False
    state.can_continue = False
    state.current_step_id = ""
    state.completed_steps = 0
    state.total_steps = 0
    state.failure_reason = ""
    state.final_answer = ""
    state.awaiting_slots = []
    state.clarification_questions = []
    state.replan_history = []
    state.steps = {}
    state.goal = ""
    state.base_goal = ""
    state.parent_task_id = ""
    state.root_task_id = state.run_id
    state.attempt_no = 1


def reduce_canonical_event(state: RunState | None, event: CanonicalEvent) -> ReduceResult:
    """核心 reducer：输入（旧状态 + 事件）=> 输出（新状态 + 副作用）。

    执行顺序（重要）：
    1) 复制或初始化当前状态；
    2) 执行 guard 校验（run/thread、seq、终态限制、转移表）；
    3) 根据事件类型应用字段级变更；
    4) 写入 run 状态迁移、last_seq、updated_at；
    5) 返回统一 effect 列表给上层执行。
    """
    current = state.model_copy(deep=True) if state is not None else _new_state_from_event(event)
    event_type = _to_event_type(event)

    # 守卫 1：run/thread 必须一致，防止跨会话事件串写到错误聚合态。
    if current.run_id != event.run_id:
        return _reject(current, event, f"run_id mismatch: {event.run_id} != {current.run_id}")
    if current.thread_id != event.thread_id:
        return _reject(
            current,
            event,
            f"thread_id mismatch: {event.thread_id} != {current.thread_id}",
        )

    # 守卫 2：seq 必须严格递增（不允许重复，不允许 gap）。
    # 这是“可重放 + 幂等”的基础约束。
    expected_seq = current.last_seq + 1
    if event.seq != expected_seq:
        return _reject(
            current,
            event,
            f"invalid seq: got={event.seq}, expected={expected_seq}",
        )

    # 守卫 3：终态后只接受 RUN_REPLAYED / USER_NEW_INTENT_RECEIVED。
    # 避免 completed/failed 任务被后续普通事件污染。
    if _is_terminal(current.status) and event_type not in {
        CanonicalEventType.RUN_REPLAYED,
        CanonicalEventType.USER_NEW_INTENT_RECEIVED,
    }:
        return _reject(current, event, f"terminal run rejects event: {event_type.value}")

    next_run_status = _next_run_status(current.status, event_type)
    if next_run_status is None:
        return _reject(
            current,
            event,
            f"run transition not allowed: {current.status.value} -> {event_type.value}",
        )

    # 应用事件对应的“状态字段变更”。
    # 约定：apply_xxx 只改内存状态，不直接做 IO。
    if isinstance(event, PlanCreatedEvent):
        _apply_plan_created(current, event)
    elif isinstance(event, StepStartedEvent):
        reason = _apply_step_started(current, event)
        if reason:
            return _reject(current, event, reason)
    elif isinstance(event, ToolRequestedEvent):
        reason = _apply_tool_requested(current, event)
        if reason:
            return _reject(current, event, reason)
    elif isinstance(event, ToolRespondedEvent):
        reason = _apply_tool_responded(current, event)
        if reason:
            return _reject(current, event, reason)
    elif isinstance(event, StepUpdatedEvent):
        reason = _apply_step_updated(current, event)
        if reason:
            return _reject(current, event, reason)
    elif isinstance(event, ReplanAppliedEvent):
        _apply_replan_applied(current, event)
    elif isinstance(event, ClarificationRequestedEvent):
        _apply_clarification_requested(current, event)
    elif isinstance(event, AssistantFinalEvent):
        _apply_assistant_final(current, event)
    elif isinstance(event, RunAcceptedEvent):
        _apply_run_accepted(current, event)
    elif isinstance(event, RunPausedEvent):
        _apply_run_paused(current, event)
    elif isinstance(event, RunCompletedEvent):
        _apply_run_completed(current, event)
    elif isinstance(event, (RunFailedEvent, RunCancelledEvent)):
        _apply_run_failed(current, event)
    elif isinstance(event, UserSupplementReceivedEvent):
        _apply_user_supplement(current, event)
    elif isinstance(event, UserNewIntentReceivedEvent):
        _apply_user_new_intent(current)
    elif isinstance(event, (RunAcceptedEvent, RunReplayedEvent)):
        # 结构事件：不直接改细节字段。
        pass

    # 应用 run 状态迁移（来自 RUN_TRANSITIONS）。
    current.status = next_run_status
    if next_run_status in {RunStatus.PAUSED, RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.ABORTED}:
        current.terminal_emitted = True

    # 更新公共元字段：序号、回合、时间戳。
    current.last_seq = event.seq
    current.turn_id = event.turn_id or current.turn_id
    current.updated_at = event.ts if isinstance(event.ts, datetime) else _now()
    return _allow_with_effects(current, event)


def reduce_raw_event(state: RunState | None, raw: dict[str, Any]) -> ReduceResult:
    """便捷入口：原始 dict -> canonical event -> reducer。"""
    event = parse_canonical_event(raw)
    return reduce_canonical_event(state, event)
