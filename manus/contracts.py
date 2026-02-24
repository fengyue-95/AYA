"""manus orchestration contracts.

MVP 目标：
- 提供 planner / executor / evaluator / corrector / cycle 的统一数据结构
- 明确状态机状态，避免模块间隐式耦合
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class StepStatus(str, Enum):
    """计划步骤状态。"""

    PENDING = "pending"
    ACTIVE = "active"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


class CycleStatus(str, Enum):
    """编排循环状态。"""

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    NEEDS_USER_INPUT = "needs_user_input"
    ABORTED = "aborted"


class CorrectionStrategy(str, Enum):
    """纠错升级策略。"""

    NONE = "none"
    RETRY = "retry"
    FALLBACK = "fallback"
    REPLAN = "replan"
    ASK_USER = "ask-user"
    ABORT = "abort"


@dataclass
class PlanStep:
    """单个可执行步骤。"""

    step_id: str
    objective: str
    completion_criteria: str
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
    """任务计划快照。"""

    goal: str
    steps: list[PlanStep]


@dataclass
class Action:
    """执行器接收的原子动作。"""

    step_id: str
    instruction: str
    tool: str = "llm"
    tool_args: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ExecutionResult:
    """动作执行结果（统一成功/失败结构）。"""

    success: bool
    output: str = ""
    error_type: str | None = None
    error_message: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class EvaluationOutcome:
    """评估器输出。"""

    passed: bool
    reason: str = ""
    failure_kind: str | None = None


@dataclass
class CorrectionDecision:
    """纠错器输出。"""

    strategy: CorrectionStrategy
    reason: str = ""
    updated_action: Action | None = None


@dataclass
class CycleTrace:
    """循环轨迹事件。"""

    round_index: int
    step_id: str
    phase: str
    message: str


@dataclass
class StepCallRecord:
    """步骤内的方法/工具调用记录。"""

    round_index: int
    method: str
    tool_name: str = ""
    request: dict[str, Any] = field(default_factory=dict)
    response: dict[str, Any] = field(default_factory=dict)


@dataclass
class CycleState:
    """主循环共享状态。"""

    goal: str
    plan: Plan
    status: CycleStatus = CycleStatus.RUNNING
    current_step_id: str | None = None
    round_index: int = 0
    completed_steps: int = 0
    replan_count: int = 0
    outputs: dict[str, str] = field(default_factory=dict)
    action_fingerprints: list[str] = field(default_factory=list)
    trace: list[CycleTrace] = field(default_factory=list)
    final_answer: str = ""
    failure_reason: str = ""
