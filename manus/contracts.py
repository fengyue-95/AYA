"""manus orchestration contracts.

MVP 目标：
- 提供 planner / executor / evaluator / corrector / cycle 的统一数据结构
- 明确状态机状态，避免模块间隐式耦合
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from threading import Event
from typing import Any, Literal


ExecutionMode = Literal["direct_tool", "decide_once", "bounded_react"]
_DEFAULT_LLM_EXECUTION_MODE: ExecutionMode = "decide_once"
_DEFAULT_TOOL_EXECUTION_MODE: ExecutionMode = "direct_tool"
_MAX_BOUNDED_INTERNAL_ROUNDS = 3


def normalize_execution_mode(
    tool_name: str | None,
    execution_mode: str | None,
) -> ExecutionMode:
    """Normalize execution mode using tool-aware defaults."""
    # 非 LLM 工具步骤一律走 direct_tool；
    # 只有 LLM 步骤才允许在白盒协议里选择 decide_once / bounded_react。
    normalized_tool = str(tool_name or "").strip().lower().replace("_", "-")
    requested = str(execution_mode or "").strip().lower()
    if normalized_tool and normalized_tool != "llm":
        return _DEFAULT_TOOL_EXECUTION_MODE
    if requested == "bounded_react":
        return "bounded_react"
    if requested == "direct_tool":
        return "direct_tool"
    return _DEFAULT_LLM_EXECUTION_MODE


def normalize_internal_rounds(
    execution_mode: str | None,
    max_internal_rounds: int | None,
) -> int:
    """Clamp bounded react rounds and force single-shot for other modes."""
    # 只有 bounded_react 可以在步骤内部多轮运行，而且轮次必须由代码硬限制，
    # 这样“什么时候算完成”仍然由编排层掌控，而不是交回给模型。
    mode = str(execution_mode or "").strip().lower()
    if mode != "bounded_react":
        return 1
    try:
        rounds = int(max_internal_rounds or 1)
    except Exception:
        rounds = 1
    return min(_MAX_BOUNDED_INTERNAL_ROUNDS, max(1, rounds))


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
    execution_mode: ExecutionMode = _DEFAULT_LLM_EXECUTION_MODE
    max_internal_rounds: int = 1
    retry_count: int = 0
    fallback_count: int = 0
    result_summary: str = ""
    last_error: str = ""
    call_history: list["StepCallRecord"] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.execution_mode = normalize_execution_mode(self.tool_name, self.execution_mode)
        self.max_internal_rounds = normalize_internal_rounds(
            self.execution_mode,
            self.max_internal_rounds,
        )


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
    execution_mode: ExecutionMode = _DEFAULT_LLM_EXECUTION_MODE
    max_internal_rounds: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.execution_mode = normalize_execution_mode(self.tool, self.execution_mode)
        self.max_internal_rounds = normalize_internal_rounds(
            self.execution_mode,
            self.max_internal_rounds,
        )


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
class StepDecision:
    """Single-step whitebox decision emitted by the LLM executor."""

    kind: Literal["final_answer", "tool_call"]
    final_answer: str = ""
    tool_name: str = ""
    tool_args: dict[str, Any] = field(default_factory=dict)
    assumptions: list[str] = field(default_factory=list)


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

    goal: str  # 当前运行要达成的目标（本轮任务目标）
    plan: Plan  # 规划器生成的执行计划（步骤 DAG）
    base_goal: str = ""  # 原始根目标（多轮续跑时保持不变）
    status: CycleStatus = CycleStatus.RUNNING  # 主循环状态（运行中/暂停/完成/失败等）
    current_step_id: str | None = None  # 当前正在执行的步骤 ID
    round_index: int = 0  # 主循环轮次计数
    completed_steps: int = 0  # 已完成步骤数量
    replan_count: int = 0  # 已触发重规划次数
    outputs: dict[str, str] = field(default_factory=dict)  # 每个步骤的文本输出（step_id -> summary）
    step_artifacts: dict[str, dict[str, Any]] = field(default_factory=dict)  # 每步产物（结构化中间结果）
    action_fingerprints: list[str] = field(default_factory=list)  # 动作指纹历史（用于去重/检测重复尝试）
    action_result_cache: dict[str, ExecutionResult] = field(default_factory=dict)  # 动作结果缓存（fingerprint -> result）
    replan_history: list[ReplanRecord] = field(default_factory=list)  # 重规划映射历史记录
    awaiting_slots: list[str] = field(default_factory=list)  # 当前等待用户确认的槽位列表
    clarification_questions: list[dict[str, Any]] = field(default_factory=list)  # 需要用户澄清的问题列表
    trace: list[CycleTrace] = field(default_factory=list)  # 步骤级执行轨迹（用于观测与调试）
    final_answer: str = ""  # 最终汇总回答
    failure_reason: str = ""  # 失败或中断原因
    session_id: str = ""  # 会话 ID（跨 run 的会话维度）
    run_id: str = ""  # 当前运行 ID（单次执行唯一标识）
    root_task_id: str = ""  # 根任务 ID（任务树根节点）
    parent_task_id: str = ""  # 父任务 ID（续跑/分支来源）
    attempt_no: int = 1  # 第几次尝试执行该任务
    generated_files: list[dict[str, Any]] = field(default_factory=list)  # 本轮收集到的生成文件信息
    cancel_event: Event | None = None  # 取消信号（外部触发后尽快终止）
    pause_event: Event | None = None  # 暂停信号（外部触发后进入暂停态）
