"""MVP corrector.

职责：
- 根据评估结果决定下一步纠错策略
- 控制策略升级顺序，防止无限重试
"""
from __future__ import annotations

from manus.contracts import (
    Action,
    CorrectionDecision,
    CorrectionStrategy,
    CycleState,
    EvaluationOutcome,
    ExecutionResult,
    PlanStep,
)
from manus.runtime import OrchestrationConfig


class StepCorrector:
    """按失败类型进行升级纠错。"""

    def decide(
        self,
        state: CycleState,
        step: PlanStep,
        action: Action,
        result: ExecutionResult,
        outcome: EvaluationOutcome,
        config: OrchestrationConfig,
    ) -> CorrectionDecision:
        """返回下一步纠错动作。

        升级顺序（MVP）：
        - 显性失败：retry -> fallback -> replan -> abort
        - 隐性失败：fallback -> retry -> replan -> abort
        """
        kind = outcome.failure_kind or "unknown"
        reason = outcome.reason or result.error_message or "step failed"
        normalized_tool = str(action.tool or "").strip().lower().replace("-", "_")
        error_type = str(result.error_type or "").strip()

        # browser_session_start 必须等到终态（done/failed/stopped）后才允许步骤结束。
        # 因此当会话仍未终态时，不允许通过 replan 绕过浏览器步骤。
        if normalized_tool == "browser_session_start" and error_type in {
            "BrowserSessionNotCompleted",
            "BrowserSessionTimeout",
        }:
            if step.retry_count < config.max_step_retries:
                return CorrectionDecision(
                    strategy=CorrectionStrategy.RETRY,
                    reason=f"retry waiting browser terminal state: {reason}",
                )
            return CorrectionDecision(
                strategy=CorrectionStrategy.ABORT,
                reason=f"browser session still running after retries exhausted: {reason}",
            )

        if kind == "explicit":
            # 1) 先尝试同策略重试（成本最低）。
            if step.retry_count < config.max_step_retries:
                return CorrectionDecision(
                    strategy=CorrectionStrategy.RETRY,
                    reason=f"retry explicit failure: {reason}",
                )
            # 2) 重试超限后改走 fallback（换策略）。
            if step.fallback_count < config.max_fallbacks_per_step:
                fallback_action = Action(
                    step_id=action.step_id,
                    tool=action.tool,
                    instruction=f"{action.instruction}\n请换一种方式，优先给出最小可验证结果。",
                    tool_args=dict(action.tool_args or {}),
                )
                return CorrectionDecision(
                    strategy=CorrectionStrategy.FALLBACK,
                    reason=f"fallback after explicit failure: {reason}",
                    updated_action=fallback_action,
                )
            # 3) fallback 仍失败，尝试重规划失败分支。
            if state.replan_count < config.max_replans:
                return CorrectionDecision(
                    strategy=CorrectionStrategy.REPLAN,
                    reason=f"replan after explicit failure: {reason}",
                )
            # 4) 兜底终止，避免无限消耗。
            return CorrectionDecision(
                strategy=CorrectionStrategy.ABORT,
                reason=f"abort after explicit failure: {reason}",
            )

        if kind in {"implicit_unmet_criteria", "tool_capability_limit"}:
            # 输出不满足完成判据 / 工具能力不足时，优先重规划该步骤（通常需要换工具或改执行路径）。
            if state.replan_count < config.max_replans:
                return CorrectionDecision(
                    strategy=CorrectionStrategy.REPLAN,
                    reason=f"replan on {kind}: {reason}",
                )
            # 重规划额度耗尽后再尝试一次 fallback。
            if step.fallback_count < config.max_fallbacks_per_step:
                fallback_action = Action(
                    step_id=action.step_id,
                    tool=action.tool,
                    instruction=f"{action.instruction}\n请基于已知限制给出可执行替代方案。",
                    tool_args=dict(action.tool_args or {}),
                )
                return CorrectionDecision(
                    strategy=CorrectionStrategy.FALLBACK,
                    reason=f"fallback on {kind}: {reason}",
                    updated_action=fallback_action,
                )
            return CorrectionDecision(
                strategy=CorrectionStrategy.ABORT,
                reason=f"abort on {kind} after auto-recovery exhausted: {reason}",
            )

        if kind in {"implicit_empty", "implicit_loop", "implicit_drift"}:
            # 隐性失败优先改策略，避免在原路径原地打转。
            if step.fallback_count < config.max_fallbacks_per_step:
                fallback_action = Action(
                    step_id=action.step_id,
                    tool=action.tool,
                    instruction=f"{action.instruction}\n请改变策略，避免重复路径，并输出可验证内容。",
                    tool_args=dict(action.tool_args or {}),
                )
                return CorrectionDecision(
                    strategy=CorrectionStrategy.FALLBACK,
                    reason=f"fallback on {kind}: {reason}",
                    updated_action=fallback_action,
                )
            if step.retry_count < config.max_step_retries:
                return CorrectionDecision(
                    strategy=CorrectionStrategy.RETRY,
                    reason=f"retry on {kind}: {reason}",
                )
            if state.replan_count < config.max_replans:
                return CorrectionDecision(
                    strategy=CorrectionStrategy.REPLAN,
                    reason=f"replan on {kind}: {reason}",
                )
            # 走到这里说明自动修复已接近上限，直接终止，避免继续消耗。
            return CorrectionDecision(
                strategy=CorrectionStrategy.ABORT,
                reason=f"abort on {kind} after auto-recovery exhausted: {reason}",
            )

        # 未知失败类型保守处理：直接中止，避免不可控行为扩散。
        return CorrectionDecision(
            strategy=CorrectionStrategy.ABORT,
            reason=f"abort on unknown failure kind: {reason}",
        )
