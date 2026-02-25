"""Pre-flight engine pipeline."""
from __future__ import annotations

import time
from dataclasses import replace
from typing import Any

from manus.preflight.config import PreflightConfig
from manus.preflight.contracts import (
    NodeMode,
    NodeTrace,
    PreflightContext,
    PreflightInput,
    PreflightIssue,
    PreflightResult,
    Severity,
)
from manus.preflight.registry import NodeRegistry, build_default_registry


class PreflightEngine:
    def __init__(self, config: PreflightConfig, registry: NodeRegistry | None = None) -> None:
        self._config = config
        self._registry = registry or build_default_registry()
        self._nodes = self._registry.build(config.node_order, config)

    @staticmethod
    def _merge_context(context: PreflightContext, updates: dict[str, Any]) -> None:
        for key, value in updates.items():
            if value is None:
                continue
            if key == "policy_lines":
                current = list(getattr(context, key, []) or [])
                incoming = [line for line in value if line]
                setattr(context, key, [*current, *incoming])
                continue
            if hasattr(context, key):
                setattr(context, key, value)

    def _node_mode(self, node_name: str) -> NodeMode:
        modes = self._config.node_modes or {}
        return modes.get(node_name, self._config.default_mode)

    def run(self, data: PreflightInput) -> PreflightResult:
        if not self._config.enabled:
            return PreflightResult(
                ok=True,
                blocked=False,
                context=PreflightContext(),
                normalized_tool_args=dict(data.tool_args or {}),
                metadata={"enabled": False, "node_count": 0},
            )

        context = PreflightContext()
        tool_args_state = dict(data.tool_args or {})
        issues: list[PreflightIssue] = []
        patches = []
        trace: list[NodeTrace] = []
        blocked = False

        for node in self._nodes:
            mode = self._node_mode(node.name)
            started = time.perf_counter()
            status = "skipped"
            message = ""
            node_issues: list[PreflightIssue] = []
            node_patches = []

            try:
                node_input = replace(data, tool_args=dict(tool_args_state))
                if not node.applies(node_input):
                    message = "not applicable"
                else:
                    status = "applied"
                    outcome = node.run(node_input, context, mode)
                    if outcome.context_updates:
                        self._merge_context(context, outcome.context_updates)
                    if outcome.tool_args is not None:
                        tool_args_state = dict(outcome.tool_args)
                    node_issues = list(outcome.issues or [])
                    node_patches = list(outcome.patches or [])
                    issues.extend(node_issues)
                    patches.extend(node_patches)
            except Exception as exc:
                status = "error"
                message = str(exc)
                severity = Severity.ERROR if mode == NodeMode.ENFORCE else Severity.WARN
                issue = PreflightIssue(
                    node=node.name,
                    code="NODE_EXECUTION_ERROR",
                    message=f"preflight node failed: {exc}",
                    severity=severity,
                )
                node_issues = [issue]
                issues.append(issue)

            if mode == NodeMode.ENFORCE and any(item.severity == Severity.ERROR for item in node_issues):
                blocked = True

            duration_ms = int((time.perf_counter() - started) * 1000)
            trace.append(
                NodeTrace(
                    node=node.name,
                    mode=mode,
                    status=status,
                    duration_ms=duration_ms,
                    issue_count=len(node_issues),
                    patch_count=len(node_patches),
                    blocked=blocked,
                    message=message,
                )
            )

            if blocked and self._config.fail_fast:
                break

        return PreflightResult(
            ok=not blocked,
            blocked=blocked,
            context=context,
            issues=issues,
            patches=patches,
            trace=trace,
            normalized_tool_args=tool_args_state,
            metadata={
                "enabled": True,
                "node_count": len(self._nodes),
            },
        )
