"""Preflight node: normalize date args for query-tickets."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from manus.preflight.config import PreflightConfig
from manus.preflight.contracts import (
    NodeMode,
    NodeRunResult,
    PreflightContext,
    PreflightInput,
    PreflightIssue,
    PreflightPatch,
    Severity,
)


@dataclass(frozen=True)
class _DateResolution:
    value: str | None
    reason: str = ""


class DateArgGuardNode:
    """保护 query-tickets 的 date 入参，避免过去日期导致工具失败。"""

    name = "date_arg_guard"
    _TARGET_TOOLS = {"query-tickets"}

    def __init__(self, config: PreflightConfig) -> None:
        self._config = config

    def applies(self, data: PreflightInput) -> bool:
        tool = (data.tool_name or "").strip().lower()
        if tool not in self._TARGET_TOOLS:
            return False
        return "date" in dict(data.tool_args or {})

    def _today(self) -> datetime:
        return datetime.now(ZoneInfo(self._config.timezone))

    def _resolve_date(self, raw: object) -> _DateResolution:
        now = self._today()
        today = now.date()
        text = str(raw or "").strip()
        if not text:
            return _DateResolution(value=None, reason="date is empty")

        if text in {"今天", "today"}:
            return _DateResolution(value=today.isoformat(), reason="relative date normalized")
        if text in {"明天", "tomorrow"}:
            return _DateResolution(
                value=(today + timedelta(days=1)).isoformat(),
                reason="relative date normalized",
            )
        if text in {"后天"}:
            return _DateResolution(
                value=(today + timedelta(days=2)).isoformat(),
                reason="relative date normalized",
            )

        try:
            parsed = datetime.strptime(text, "%Y-%m-%d").date()
        except Exception:
            return _DateResolution(value=None, reason="invalid date format")

        if parsed >= today:
            return _DateResolution(value=parsed.isoformat())

        target = today if self._config.past_date_strategy == "today" else (today + timedelta(days=1))
        return _DateResolution(
            value=target.isoformat(),
            reason=f"past date auto-corrected by strategy={self._config.past_date_strategy}",
        )

    def run(
        self,
        data: PreflightInput,
        context: PreflightContext,  # noqa: ARG002
        mode: NodeMode,
    ) -> NodeRunResult:
        tool_args = dict(data.tool_args or {})
        original = tool_args.get("date")
        resolved = self._resolve_date(original)

        if resolved.value is None:
            issue = PreflightIssue(
                node=self.name,
                code="INVALID_DATE_ARG",
                message=f"query-tickets.date invalid: {original}",
                severity=Severity.ERROR if mode == NodeMode.ENFORCE else Severity.WARN,
                field="date",
                raw_value=original,
                suggestion="use YYYY-MM-DD/today/tomorrow",
            )
            return NodeRunResult(tool_args=tool_args, issues=[issue])

        if str(original) == resolved.value and not resolved.reason:
            return NodeRunResult(tool_args=tool_args)

        tool_args["date"] = resolved.value
        patch = PreflightPatch(
            node=self.name,
            target="tool_args.date",
            before=original,
            after=resolved.value,
            reason=resolved.reason or "normalized date arg",
            applied=True,
        )
        return NodeRunResult(tool_args=tool_args, patches=[patch])
