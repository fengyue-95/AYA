"""Manus 统一事件协议与状态模型（Pydantic 草稿）。

设计目标：
1) 提供“事件流 + 状态机 + 投影”统一契约；
2) 将当前分散在多个模块的状态表达，收敛为明确的数据结构；
3) 为后续 reducer/adapter 实现提供类型约束与字段语义说明。

边界声明：
- 本文件只定义“数据模型”，不实现业务逻辑；
- 不做数据库/Redis 写入，不做状态转移判断；
- 仅作为编排层（cycle/ws/frontend）之间的标准协议。
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field


class CanonicalEventType(str, Enum):
    """统一事件类型。

    命名规则：
    - 全大写蛇形命名；
    - 尽量使用“业务语义”而非“实现细节”；
    - 允许一个业务事件拆成多个底层事件（如 tool.start/args/end/result）。
    """

    RUN_ACCEPTED = "RUN_ACCEPTED"
    PLAN_CREATED = "PLAN_CREATED"
    STEP_STARTED = "STEP_STARTED"
    TOOL_REQUESTED = "TOOL_REQUESTED"
    TOOL_RESPONDED = "TOOL_RESPONDED"
    STEP_UPDATED = "STEP_UPDATED"
    REPLAN_APPLIED = "REPLAN_APPLIED"
    CLARIFICATION_REQUESTED = "CLARIFICATION_REQUESTED"
    ASSISTANT_FINAL = "ASSISTANT_FINAL"
    RUN_PAUSED = "RUN_PAUSED"
    RUN_COMPLETED = "RUN_COMPLETED"
    RUN_FAILED = "RUN_FAILED"
    RUN_CANCELLED = "RUN_CANCELLED"
    RUN_REPLAYED = "RUN_REPLAYED"
    USER_SUPPLEMENT_RECEIVED = "USER_SUPPLEMENT_RECEIVED"
    USER_NEW_INTENT_RECEIVED = "USER_NEW_INTENT_RECEIVED"


class RunStatus(str, Enum):
    """Run 状态机状态（任务级）。

    - INIT:      初始态，尚未接收任务
    - ACCEPTED:  已接收请求，等待规划
    - PLANNING:  已下发计划快照（plan.created）
    - RUNNING:   正在执行步骤
    - WAITING_USER: 需要用户补充信息
    - PAUSED:   用户主动暂停（可恢复）
    - COMPLETED: 正常完成
    - FAILED:    失败结束
    - ABORTED:   主动取消/终止
    """

    INIT = "init"
    ACCEPTED = "accepted"
    PLANNING = "planning"
    RUNNING = "running"
    WAITING_USER = "waiting_user"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    ABORTED = "aborted"


class StepStatus(str, Enum):
    """Step 状态机状态（步骤级）。

    - PENDING: 等待调度
    - ACTIVE:  执行中
    - DONE:    已通过判据
    - FAILED:  当前轮失败（可能被重置为 pending）
    - SKIPPED: 被策略跳过
    """

    PENDING = "pending"
    ACTIVE = "active"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


class TurnMode(str, Enum):
    """多轮意图调度模式（会话级）。

    - NEW_INTENT:            新任务
    - SUPPLEMENT_INCREMENTAL: 对既有任务的增量补充
    - SUPPLEMENT_FULL_REPLAN: 对既有任务做全量重排
    """

    NEW_INTENT = "new_intent"
    SUPPLEMENT_INCREMENTAL = "supplement_incremental"
    SUPPLEMENT_FULL_REPLAN = "supplement_full_replan"


class ModelBase(BaseModel):
    """基础模型。

    约定：
    - `extra="allow"`：允许先透传新字段，便于灰度演进；
    - 在协议稳定后可切换为 forbid 收紧约束。
    """

    model_config = ConfigDict(extra="allow")


class ClarificationQuestion(ModelBase):
    """缺失信息追问项。"""

    slot: str = Field(default="", description="槽位名称（如出发日期/目的地）")
    question: str = Field(description="展示给用户的追问文案")
    required: bool = Field(default=True, description="是否必填")


class PlanStepSnapshot(ModelBase):
    """计划步骤快照（用于 plan.created 全量同步）。"""

    step_id: str = Field(description="步骤 ID（如 s1 / s1.rp1.1）")
    objective: str = Field(description="步骤目标")
    completion_criteria: str = Field(description="完成判据")
    tool_name: str = Field(default="llm", description="建议工具名")
    tool_args: dict[str, Any] = Field(default_factory=dict, description="建议工具入参")
    status: str = Field(default="pending", description="步骤状态字符串（兼容旧字段）")
    retry_count: int = Field(default=0, description="重试次数")
    fallback_count: int = Field(default=0, description="降级次数")
    result_summary: str = Field(default="", description="结果摘要")
    last_error: str = Field(default="", description="最后错误")
    calls: list[dict[str, Any]] = Field(default_factory=list, description="调用轨迹（原始结构）")


class StepCallState(ModelBase):
    """步骤调用状态（request/response 成对记录）。"""

    call_id: str = Field(description="单次调用唯一 ID")
    round_index: int = Field(default=0, description="发生调用的主循环轮次")
    method: str = Field(default="", description="调用方法名（如 tool.call / evaluator.evaluate）")
    tool_name: str = Field(default="", description="工具名称")
    request: dict[str, Any] = Field(default_factory=dict, description="请求参数")
    response: dict[str, Any] = Field(default_factory=dict, description="响应结果")
    success: bool | None = Field(default=None, description="是否成功（可选）")
    duration_ms: int | None = Field(default=None, description="耗时毫秒（可选）")


class StepState(ModelBase):
    """单步骤状态（reducer 内部聚合态）。"""

    step_id: str = Field(description="步骤唯一标识")
    objective: str = Field(default="", description="步骤目标")
    completion_criteria: str = Field(default="", description="完成判据")
    tool_name: str = Field(default="llm", description="当前执行工具")
    tool_args: dict[str, Any] = Field(default_factory=dict, description="当前执行入参")
    status: StepStatus = Field(default=StepStatus.PENDING, description="步骤状态机状态")
    retry_count: int = Field(default=0, description="重试计数")
    fallback_count: int = Field(default=0, description="降级计数")
    result_summary: str = Field(default="", description="步骤产出摘要")
    last_error: str = Field(default="", description="最近失败原因")
    calls: dict[str, StepCallState] = Field(default_factory=dict, description="调用明细索引（call_id -> call）")


class ReplanHistoryItem(ModelBase):
    """重规划映射记录。"""

    round_index: int = Field(default=0, description="触发重规划时的轮次")
    reason: str = Field(default="", description="重规划原因")
    replaced_step_id: str = Field(default="", description="被替换步骤 ID")
    new_step_ids: list[str] = Field(default_factory=list, description="注入的新步骤 ID 列表")


class RunState(ModelBase):
    """Run 聚合状态（single source of truth）。

    这是 reducer 的核心状态对象，前端/UI/存储都应从它投影，不应各自维护独立真相。
    """

    run_id: str = Field(description="本次运行 ID")
    thread_id: str = Field(description="线程/会话 ID（通常等于 session_id）")
    turn_id: str = Field(default="", description="对话回合 ID（可选）")
    goal: str = Field(default="", description="当前运行目标（可用于恢复执行）")
    base_goal: str = Field(default="", description="任务基座目标（续跑时优先使用）")
    root_task_id: str = Field(default="", description="任务链根 run_id")
    parent_task_id: str = Field(default="", description="直接父 run_id（续跑来源）")
    attempt_no: int = Field(default=1, ge=1, description="同一任务链尝试次数")
    can_continue: bool = Field(default=False, description="当前 run 是否可继续")
    status: RunStatus = Field(default=RunStatus.INIT, description="run 状态机状态")
    mode: TurnMode = Field(default=TurnMode.NEW_INTENT, description="多轮调度模式")
    last_seq: int = Field(default=0, ge=0, description="已处理的最大事件序号")
    terminal_emitted: bool = Field(default=False, description="是否已进入终态")
    current_step_id: str = Field(default="", description="当前执行步骤 ID")
    completed_steps: int = Field(default=0, ge=0, description="已完成步骤数")
    total_steps: int = Field(default=0, ge=0, description="总步骤数")
    failure_reason: str = Field(default="", description="失败原因")
    final_answer: str = Field(default="", description="最终回答")
    awaiting_slots: list[str] = Field(default_factory=list, description="待用户补充槽位")
    clarification_questions: list[ClarificationQuestion] = Field(default_factory=list, description="待追问问题")
    replan_history: list[ReplanHistoryItem] = Field(default_factory=list, description="重规划历史")
    steps: dict[str, StepState] = Field(default_factory=dict, description="步骤状态索引")
    created_at: datetime = Field(description="状态创建时间")
    updated_at: datetime = Field(description="状态更新时间")


# ===== Event Payloads =====


class RunAcceptedPayload(ModelBase):
    """run.start 被系统接收后的确认载荷。"""

    message: str = Field(description="确认文案")
    user_id: int | None = Field(default=None, description="用户 ID（可选）")
    force_new_intent: bool | None = Field(default=None, description="是否强制新任务")
    messages: list[dict[str, Any]] = Field(default_factory=list, description="输入消息快照")
    resume_from_task_id: str | None = Field(default=None, description="续跑来源 task_id")
    root_task_id: str | None = Field(default=None, description="任务链根 task_id")
    attempt_no: int | None = Field(default=None, description="任务链尝试次数")
    base_goal: str | None = Field(default=None, description="续跑基座目标")


class PlanCreatedPayload(ModelBase):
    """计划创建/刷新事件载荷。"""

    goal: str = Field(description="本次任务目标")
    status: str = Field(description="计划状态")
    steps: list[PlanStepSnapshot] = Field(default_factory=list)
    round_index: int = Field(default=0, description="当前轮次")
    completed_steps: int = Field(default=0, description="已完成步骤")
    replan_count: int = Field(default=0, description="重规划次数")
    failure_reason: str = Field(default="", description="失败原因")
    final_answer: str = Field(default="", description="最终答案")
    awaiting_slots: list[str] = Field(default_factory=list, description="待补槽位")
    clarification_questions: list[dict[str, Any]] = Field(default_factory=list, description="追问列表")
    replan_history: list[dict[str, Any]] = Field(default_factory=list, description="重规划历史")


class StepStartedPayload(ModelBase):
    """步骤开始执行。"""

    step_id: str = Field(description="步骤 ID")
    status: str = Field(description="步骤状态（一般为 active）")
    round_index: int | None = Field(default=None, description="轮次")


class ToolRequestedPayload(ModelBase):
    """工具请求发起事件。"""

    call_id: str = Field(description="调用 ID")
    step_id: str = Field(description="所属步骤 ID")
    tool_name: str = Field(description="工具名")
    request: dict[str, Any] = Field(default_factory=dict, description="请求参数")
    round_index: int | None = Field(default=None, description="轮次")


class ToolRespondedPayload(ModelBase):
    """工具请求响应事件。"""

    call_id: str = Field(description="调用 ID")
    step_id: str = Field(description="所属步骤 ID")
    tool_name: str = Field(description="工具名")
    response: dict[str, Any] = Field(default_factory=dict, description="响应内容")
    round_index: int | None = Field(default=None, description="轮次")
    success: bool | None = Field(default=None, description="调用成功标记")
    duration_ms: int | None = Field(default=None, description="耗时毫秒")


class StepUpdatedPayload(ModelBase):
    """步骤状态更新事件。"""

    step_id: str = Field(description="步骤 ID")
    status: str = Field(description="目标状态")
    result_summary: str = Field(default="", description="结果摘要")
    error: str = Field(default="", description="错误信息")


class ReplanAppliedPayload(ModelBase):
    """重规划应用事件。"""

    replaced_step_id: str = Field(description="被替换步骤")
    new_step_ids: list[str] = Field(default_factory=list, description="新步骤列表")
    reason: str = Field(description="触发原因")
    round_index: int | None = Field(default=None, description="轮次")


class ClarificationRequestedPayload(ModelBase):
    """需要用户补充信息事件。"""

    needs_input: bool = Field(description="是否需要用户输入")
    reason: str = Field(default="", description="缺失原因")
    missing_slots: list[str] = Field(default_factory=list, description="缺失槽位")
    questions: list[ClarificationQuestion] = Field(default_factory=list, description="追问清单")


class AssistantFinalPayload(ModelBase):
    """最终回答事件。"""

    text: str = Field(description="最终回答文本")
    message_id: str | None = Field(default=None, description="回答消息 ID")


class RunPausedPayload(ModelBase):
    """运行暂停事件。"""

    code: str = Field(description="暂停码（如 PAUSED）")
    message: str = Field(description="暂停原因")


class RunCompletedPayload(ModelBase):
    """运行完成事件。"""

    status: str = Field(description="运行状态")
    completed_steps: int = Field(description="完成步骤数")
    total_steps: int = Field(description="总步骤数")
    final_answer: str = Field(default="", description="最终答案（可选）")


class RunFailedPayload(ModelBase):
    """运行失败事件。"""

    code: str = Field(description="错误码")
    message: str = Field(description="错误信息")
    detail: str = Field(default="", description="详细原因")


class RunCancelledPayload(ModelBase):
    """运行取消事件。"""

    code: str = Field(description="取消码（如 CANCELLED）")
    message: str = Field(description="取消原因")


class RunReplayedPayload(ModelBase):
    """事件回放完成通知。"""

    count: int = Field(description="回放条数")
    source: str = Field(description="回放来源（memory/redis）")
    from_seq: int | None = Field(default=None, description="起始序号")
    to_seq: int | None = Field(default=None, description="结束序号")


class UserSupplementReceivedPayload(ModelBase):
    """用户补充输入事件。"""

    text: str = Field(description="补充文本")
    resolved_slots: list[str] = Field(default_factory=list, description="已填补槽位")


class UserNewIntentReceivedPayload(ModelBase):
    """用户新任务输入事件。"""

    text: str = Field(description="新任务文本")


# ===== Canonical Event Envelopes =====


class EventBase(ModelBase):
    """统一事件封套。

    设计要点：
    - `seq` 是 run 内逻辑时钟，用于幂等与回放；
    - `ts` 是物理时间，用于审计与观测；
    - `raw_event` 保留原始数据，便于调试和兼容迁移。
    """

    event_id: str = Field(description="事件唯一 ID（建议 UUID）")
    run_id: str = Field(description="运行 ID")
    thread_id: str = Field(description="线程/会话 ID")
    seq: int = Field(ge=0, description="run 内单调递增序号")
    ts: datetime = Field(description="事件时间戳")
    turn_id: str = Field(default="", description="多轮回合 ID")
    source: str = Field(default="", description="事件来源组件")
    causation_id: str = Field(default="", description="直接因果事件 ID")
    correlation_id: str = Field(default="", description="链路关联 ID")
    raw_event: dict[str, Any] = Field(default_factory=dict, description="原始事件")


class RunAcceptedEvent(EventBase):
    """事件：运行请求已被接收。"""

    type: Literal["RUN_ACCEPTED"]
    payload: RunAcceptedPayload


class PlanCreatedEvent(EventBase):
    """事件：计划已创建或已刷新。"""

    type: Literal["PLAN_CREATED"]
    payload: PlanCreatedPayload


class StepStartedEvent(EventBase):
    """事件：步骤进入执行态。"""

    type: Literal["STEP_STARTED"]
    payload: StepStartedPayload


class ToolRequestedEvent(EventBase):
    """事件：步骤触发工具请求。"""

    type: Literal["TOOL_REQUESTED"]
    payload: ToolRequestedPayload


class ToolRespondedEvent(EventBase):
    """事件：工具请求返回。"""

    type: Literal["TOOL_RESPONDED"]
    payload: ToolRespondedPayload


class StepUpdatedEvent(EventBase):
    """事件：步骤状态更新（done/failed/pending 等）。"""

    type: Literal["STEP_UPDATED"]
    payload: StepUpdatedPayload


class ReplanAppliedEvent(EventBase):
    """事件：重规划已生效。"""

    type: Literal["REPLAN_APPLIED"]
    payload: ReplanAppliedPayload


class ClarificationRequestedEvent(EventBase):
    """事件：需要用户补充信息。"""

    type: Literal["CLARIFICATION_REQUESTED"]
    payload: ClarificationRequestedPayload


class AssistantFinalEvent(EventBase):
    """事件：输出最终回答。"""

    type: Literal["ASSISTANT_FINAL"]
    payload: AssistantFinalPayload


class RunPausedEvent(EventBase):
    """事件：运行暂停。"""

    type: Literal["RUN_PAUSED"]
    payload: RunPausedPayload


class RunCompletedEvent(EventBase):
    """事件：运行完成。"""

    type: Literal["RUN_COMPLETED"]
    payload: RunCompletedPayload


class RunFailedEvent(EventBase):
    """事件：运行失败。"""

    type: Literal["RUN_FAILED"]
    payload: RunFailedPayload


class RunCancelledEvent(EventBase):
    """事件：运行被取消。"""

    type: Literal["RUN_CANCELLED"]
    payload: RunCancelledPayload


class RunReplayedEvent(EventBase):
    """事件：历史事件回放完成。"""

    type: Literal["RUN_REPLAYED"]
    payload: RunReplayedPayload


class UserSupplementReceivedEvent(EventBase):
    """事件：收到用户补充输入。"""

    type: Literal["USER_SUPPLEMENT_RECEIVED"]
    payload: UserSupplementReceivedPayload


class UserNewIntentReceivedEvent(EventBase):
    """事件：收到用户新任务输入。"""

    type: Literal["USER_NEW_INTENT_RECEIVED"]
    payload: UserNewIntentReceivedPayload


CanonicalEvent = Annotated[
    Union[
        RunAcceptedEvent,
        PlanCreatedEvent,
        StepStartedEvent,
        ToolRequestedEvent,
        ToolRespondedEvent,
        StepUpdatedEvent,
        ReplanAppliedEvent,
        ClarificationRequestedEvent,
        AssistantFinalEvent,
        RunPausedEvent,
        RunCompletedEvent,
        RunFailedEvent,
        RunCancelledEvent,
        RunReplayedEvent,
        UserSupplementReceivedEvent,
        UserNewIntentReceivedEvent,
    ],
    Field(discriminator="type"),
]
"""统一事件联合类型（按 `type` 自动分派）。"""


# ===== Reducer Effects / Result =====


class EmitUiEffect(ModelBase):
    """副作用：向前端派发事件。"""

    type: Literal["emit_ui"]
    event: dict[str, Any] = Field(description="派发给 UI 的事件对象")


class PersistSnapshotEffect(ModelBase):
    """副作用：持久化当前 run 状态快照。"""

    type: Literal["persist_snapshot"]
    run_id: str = Field(description="运行 ID")
    snapshot: RunState = Field(description="完整快照")


class PersistEventEffect(ModelBase):
    """副作用：持久化事件日志。"""

    type: Literal["persist_event"]
    event: dict[str, Any] = Field(description="需要持久化的事件")


class DeadLetterEffect(ModelBase):
    """副作用：写入死信（非法/乱序/不可处理事件）。"""

    type: Literal["dead_letter"]
    event: dict[str, Any] = Field(description="原始事件")
    reason: str = Field(description="写入死信原因")


ReducerEffect = Annotated[
    Union[
        EmitUiEffect,
        PersistSnapshotEffect,
        PersistEventEffect,
        DeadLetterEffect,
    ],
    Field(discriminator="type"),
]
"""Reducer 副作用联合类型（按 `type` 分派）。"""


class ReduceResult(ModelBase):
    """Reducer 输出。

    - state: 归约后的最新状态；
    - accepted: 是否接纳该事件；
    - reason: 拒绝/降级原因；
    - effects: 需要执行的副作用列表（投影、持久化、死信等）。
    """

    state: RunState
    accepted: bool
    reason: str = Field(default="")
    effects: list[ReducerEffect] = Field(default_factory=list)
