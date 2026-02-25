"""Preflight node: inject current time context."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from manus.preflight.config import PreflightConfig
from manus.preflight.contracts import NodeMode, NodeRunResult, PreflightContext, PreflightInput


class TimeSyncNode:
    """补充当前时间上下文，降低模型时间幻觉风险。"""

    name = "time_sync"

    def __init__(self, config: PreflightConfig) -> None:
        self._config = config

    def applies(self, data: PreflightInput) -> bool:  # noqa: ARG002
        return True

    def run(
        self,
        data: PreflightInput,  # noqa: ARG002
        context: PreflightContext,  # noqa: ARG002
        mode: NodeMode,  # noqa: ARG002
    ) -> NodeRunResult:
        now = datetime.now(ZoneInfo(self._config.timezone))
        current_datetime = now.strftime("%Y-%m-%d %H:%M:%S")
        today = now.strftime("%Y-%m-%d")
        updates = {
            "current_datetime": current_datetime,
            "today": today,
            "timezone": self._config.timezone,
            "context_line": f"Current Context: {current_datetime} ({self._config.timezone})",
        }
        if self._config.include_policy:
            updates["policy_lines"] = [
                "当用户提到今天/明天/后天时，请严格基于当前上下文日期换算后再调用工具。",
            ]
        return NodeRunResult(context_updates=updates)
