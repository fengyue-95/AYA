"""Pre-flight contracts.

定义预检层统一输入/输出模型，保证节点可插拔扩展。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Sequence


class Severity(str, Enum):
    """预检问题级别。"""

    INFO = "info"
    WARN = "warn"
    ERROR = "error"


class NodeMode(str, Enum):
    """节点运行模式。"""

    MONITOR = "monitor"
    WARN = "warn"
    ENFORCE = "enforce"


@dataclass(frozen=True)
class PreflightInput:
    """预检输入上下文。"""

    user_id: int
    session_id: str
    messages: Sequence[dict[str, Any]] = field(default_factory=tuple)
    latest_user_text: str = ""
    tool_name: str = ""
    tool_args: dict[str, Any] = field(default_factory=dict)
    request_meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class PreflightContext:
    """预检产出的上下文信息。"""

    current_datetime: str = ""
    today: str = ""
    timezone: str = ""
    context_line: str = ""
    policy_lines: list[str] = field(default_factory=list)

    def to_lines(self) -> list[str]:
        """输出可注入 Prompt 的文本行。"""
        out: list[str] = []
        if self.context_line:
            out.append(self.context_line)
        elif self.current_datetime:
            out.append(f"Current Context: {self.current_datetime}")
        if self.timezone:
            out.append(f"Timezone: {self.timezone}")
        if self.today:
            out.append(f"Today: {self.today}")
        out.extend([line for line in self.policy_lines if line])
        return out


@dataclass(frozen=True)
class PreflightIssue:
    """预检发现的问题。"""

    node: str
    code: str
    message: str
    severity: Severity = Severity.WARN
    field: str = ""
    raw_value: Any = None
    suggestion: str = ""


@dataclass(frozen=True)
class PreflightPatch:
    """预检修复动作。"""

    node: str
    target: str
    before: Any
    after: Any
    reason: str
    applied: bool = True


@dataclass(frozen=True)
class NodeTrace:
    """节点执行轨迹。"""

    node: str
    mode: NodeMode
    status: str
    duration_ms: int
    issue_count: int = 0
    patch_count: int = 0
    blocked: bool = False
    message: str = ""


@dataclass
class NodeRunResult:
    """节点执行结果（增量）。"""

    context_updates: dict[str, Any] = field(default_factory=dict)
    issues: list[PreflightIssue] = field(default_factory=list)
    patches: list[PreflightPatch] = field(default_factory=list)
    tool_args: dict[str, Any] | None = None


@dataclass
class PreflightResult:
    """预检总输出。"""

    ok: bool
    blocked: bool
    context: PreflightContext
    issues: list[PreflightIssue] = field(default_factory=list)
    patches: list[PreflightPatch] = field(default_factory=list)
    trace: list[NodeTrace] = field(default_factory=list)
    normalized_tool_args: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
