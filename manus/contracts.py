"""manus orchestration contracts.

MVP 目标：
- 提供 planner / executor / evaluator / corrector / cycle 的统一数据结构
- 明确状态机状态，避免模块间隐式耦合
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from threading import Event
from typing import Any


class StepStatus(str, Enum):
    """计划步骤状态。

    说明：
    - PENDING：等待调度
    - ACTIVE：当前正在执行
    - DONE：执行通过并完成
    - FAILED：本轮失败（可能被后续纠错重置回 pending）
    - SKIPPED：被上层策略主动跳过
    """

    PENDING = "pending"
    ACTIVE = "active"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


class CycleStatus(str, Enum):
    """编排循环状态（针对整条任务）。"""

    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    NEEDS_USER_INPUT = "needs_user_input"
    ABORTED = "aborted"


class CorrectionStrategy(str, Enum):
    """纠错升级策略（按优先级逐步升级）。"""

    NONE = "none"
    RETRY = "retry"
    FALLBACK = "fallback"
    REPLAN = "replan"
    ABORT = "abort"


@dataclass
class PlanStep:
    """单个可执行步骤。

    字段约束：
    - step_id：步骤唯一标识（如 s1/s2）
    - objective：步骤目标，尽量保持“单一步骤做一件事”
    - completion_criteria：判定步骤是否完成的最小标准
    - depends_on：当前步骤依赖的前置步骤 step_id 列表（用于 DAG 调度）
    - tool_name/tool_args：执行层动作快照（planner 阶段默认 llm + {}）
    - call_history：该步骤完整调用轨迹（便于前端展示与排障）
    """

    step_id: str
    objective: str
    completion_criteria: str
    depends_on: list[str] = field(default_factory=list)
    tool_name: str = "llm"
    tool_args: dict[str, Any] = field(default_factory=dict)
    status: StepStatus = StepStatus.PENDING
    retry_count: int = 0
    fallback_count: int = 0
    result_summary: str = ""
    last_error: str = ""
    call_history: list["StepCallRecord"] = field(default_factory=list)


@dataclass
class Plan:
    """任务计划快照（随执行实时更新）。"""

    goal: str
    steps: list[PlanStep]


@dataclass
class Action:
    """执行器接收的原子动作。

    约定：
    - Action 是 Step 在某一轮被调度时的“执行快照”
    - 可与 PlanStep 解耦，便于在 fallback/replan 时局部覆盖
    """

    step_id: str
    instruction: str
    tool: str = "llm"
    tool_args: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ExecutionResult:
    """动作执行结果（统一成功/失败结构）。

    设计目的：
    - 即便 runner 抛异常，也会被标准化为该结构
    - metadata 用于记录耗时、工具信息、指纹等附加上下文
    """

    success: bool
    output: str = ""
    error_type: str | None = None
    error_message: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class EvaluationOutcome:
    """评估器输出（判断是否通过 + 失败类型）。"""

    passed: bool
    reason: str = ""
    failure_kind: str | None = None


@dataclass
class CorrectionDecision:
    """纠错器输出（下一步策略决策）。"""

    strategy: CorrectionStrategy
    reason: str = ""
    updated_action: Action | None = None


@dataclass
class CycleTrace:
    """循环轨迹事件（轻量文本日志）。"""

    round_index: int
    step_id: str
    phase: str
    message: str


@dataclass
class StepCallRecord:
    """步骤内的方法/工具调用记录。

    该结构会直接透给前端用于“任务进度 -> 调用详情”展示。
    """

    round_index: int
    method: str
    tool_name: str = ""
    request: dict[str, Any] = field(default_factory=dict)
    response: dict[str, Any] = field(default_factory=dict)


@dataclass
class ReplanRecord:
    """一次重规划映射记录。"""

    round_index: int
    reason: str
    replaced_step_id: str
    new_step_ids: list[str] = field(default_factory=list)


@dataclass
class CycleState:
    """主循环共享状态。

    说明：
    - 这是 orchestration 的单一事实来源（single source of truth）
    - planner/executor/evaluator/corrector 都围绕该状态读写
    """

    goal: str
    plan: Plan
    base_goal: str = ""
    status: CycleStatus = CycleStatus.RUNNING
    current_step_id: str | None = None
    round_index: int = 0
    completed_steps: int = 0
    replan_count: int = 0
    outputs: dict[str, str] = field(default_factory=dict)
    action_fingerprints: list[str] = field(default_factory=list)
    action_result_cache: dict[str, ExecutionResult] = field(default_factory=dict)
    replan_history: list[ReplanRecord] = field(default_factory=list)
    awaiting_slots: list[str] = field(default_factory=list)
    clarification_questions: list[dict[str, Any]] = field(default_factory=list)
    trace: list[CycleTrace] = field(default_factory=list)
    final_answer: str = ""
    failure_reason: str = ""
    session_id: str = ""
    run_id: str = ""
    root_task_id: str = ""
    parent_task_id: str = ""
    attempt_no: int = 1
    generated_files: list[dict[str, Any]] = field(default_factory=list)
    cancel_event: Event | None = None
    pause_event: Event | None = None
