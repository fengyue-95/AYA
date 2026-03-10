"""MCP 工具策略层（风险分级 + HITL gate）。

策略目标：
- 将“是否允许执行工具”的判断从调用路径中解耦出来。
- 用统一策略对象表达风险等级、是否需要人工确认、决策原因。
- 为后续前端审批流预留结构化字段。
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MCPToolPolicy:
    """MCP 工具策略声明。"""

    server_id: str
    tool_name: str
    risk_level: str = "low"
    hitl_required: bool = False


@dataclass(frozen=True)
class PolicyDecision:
    """策略决策结果。"""

    allowed: bool
    requires_human: bool
    reason_code: str
    message: str


def _env_bool(name: str, default: bool) -> bool:
    raw = str(os.getenv(name, "") or "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return default


def _normalize_risk_level(value: str | None) -> str:
    raw = str(value or "").strip().lower()
    if raw in {"low", "medium", "high"}:
        return raw
    return "low"


def _env_csv_set(name: str) -> set[str]:
    raw = str(os.getenv(name, "") or "").strip()
    if not raw:
        return set()
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def _approval_key(server_id: str, tool_name: str) -> str:
    return f"{server_id}:{tool_name}".strip().lower()


def evaluate_mcp_tool_policy(policy: MCPToolPolicy) -> PolicyDecision:
    """评估 MCP 工具是否允许执行。

    默认策略：
    - 仅当 `risk_level=high` 或 `hitl_required=true` 时触发 HITL gate。
    - 可通过环境变量开启/关闭 gate，或对特定工具放行。
    """
    risk_level = _normalize_risk_level(policy.risk_level)
    hitl_gate_enabled = _env_bool("MCP_HITL_GATE_ENABLED", True)
    auto_allow = _env_csv_set("MCP_HITL_APPROVED_TOOLS")
    gate_risk_levels = _env_csv_set("MCP_HITL_RISK_LEVELS") or {"high"}

    # 低风险工具直接放行，避免对现有流程造成不必要阻断。
    needs_human = bool(policy.hitl_required) or risk_level in gate_risk_levels
    if not needs_human:
        return PolicyDecision(
            allowed=True,
            requires_human=False,
            reason_code="ALLOW_NO_HITL",
            message="tool execution allowed",
        )

    if not hitl_gate_enabled:
        return PolicyDecision(
            allowed=True,
            requires_human=True,
            reason_code="ALLOW_GATE_DISABLED",
            message="hitl gate disabled by config",
        )

    key = _approval_key(policy.server_id, policy.tool_name)
    if key in auto_allow:
        return PolicyDecision(
            allowed=True,
            requires_human=True,
            reason_code="ALLOW_BY_APPROVAL_LIST",
            message="tool approved by MCP_HITL_APPROVED_TOOLS",
        )

    return PolicyDecision(
        allowed=False,
        requires_human=True,
        reason_code="DENY_HITL_REQUIRED",
        message=(
            "tool execution blocked by MCP HITL policy; "
            "add approval or complete human review before retry"
        ),
    )


def build_policy_from_metadata(
    *,
    server_id: str,
    tool_name: str,
    metadata: dict[str, Any] | None,
) -> MCPToolPolicy:
    """从 metadata 构造策略对象。"""
    payload = metadata or {}
    return MCPToolPolicy(
        server_id=str(server_id or "").strip(),
        tool_name=str(tool_name or "").strip(),
        risk_level=_normalize_risk_level(str(payload.get("risk_level") or "low")),
        hitl_required=bool(payload.get("hitl_required")),
    )

