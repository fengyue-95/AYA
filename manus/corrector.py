"""MVP corrector."""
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
        """返回下一步纠错动作。"""
        kind = outcome.failure_kind or "unknown"
        reason = outcome.reason or result.error_message or "step failed"

        if kind == "explicit":
            if step.retry_count < config.max_step_retries:
                return CorrectionDecision(
                    strategy=CorrectionStrategy.RETRY,
                    reason=f"retry explicit failure: {reason}",
                )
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
            if state.replan_count < config.max_replans:
                return CorrectionDecision(
                    strategy=CorrectionStrategy.REPLAN,
                    reason=f"replan after explicit failure: {reason}",
                )
            return CorrectionDecision(
                strategy=CorrectionStrategy.ABORT,
                reason=f"abort after explicit failure: {reason}",
            )

        if kind in {"implicit_empty", "implicit_loop", "implicit_drift"}:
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
            return CorrectionDecision(
                strategy=CorrectionStrategy.ASK_USER,
                reason=f"need user input on {kind}: {reason}",
            )

        return CorrectionDecision(
            strategy=CorrectionStrategy.ABORT,
            reason=f"abort on unknown failure kind: {reason}",
        )
