"""MVP evaluator.

职责：
- 判断某一步骤是否通过
- 区分显性失败（异常/报错）与隐性失败（空结果/循环/跑偏）
"""
from __future__ import annotations

from manus.contracts import Action, CycleState, EvaluationOutcome, ExecutionResult, PlanStep
from manus.runtime import OrchestrationConfig


class StepEvaluator:
    """执行结果评估器。"""

    @staticmethod
    def _is_loop(
        fingerprints: list[str], current_fingerprint: str, loop_window: int
    ) -> bool:
        """检测是否出现重复动作循环。"""
        if loop_window <= 1:
            return False
        recent = fingerprints[-(loop_window - 1):] if loop_window > 1 else []
        if len(recent) != loop_window - 1:
            return False
        return all(value == current_fingerprint for value in recent)

    def evaluate(
        self,
        state: CycleState,
        step: PlanStep,
        action: Action,
        result: ExecutionResult,
        config: OrchestrationConfig,
    ) -> EvaluationOutcome:
        """返回当前 step 是否通过，以及失败类型。

        返回类型约定：
        - explicit：显性错误（程序层面失败）
        - implicit_empty：空成功（无报错但无有效输出）
        - implicit_loop：重复动作循环
        - implicit_drift：阶段性检查无进展，视为跑偏
        """

        #更改成由llm判断
        if not result.success:
            reason = result.error_message or "execution failed"
            return EvaluationOutcome(passed=False, reason=reason, failure_kind="explicit")

        output = (result.output or "").strip()
        if not output:
            return EvaluationOutcome(
                passed=False,
                reason="empty output is treated as implicit failure",
                failure_kind="implicit_empty",
            )

        current_fingerprint = str(
            result.metadata.get("action_fingerprint")
            or f"{action.tool}:{action.instruction.strip().lower()}"
        )
        if self._is_loop(state.action_fingerprints, current_fingerprint, config.loop_window):
            return EvaluationOutcome(
                passed=False,
                reason="detected repetitive action loop",
                failure_kind="implicit_loop",
            )

        if (
            config.drift_review_interval > 0
            and state.round_index % config.drift_review_interval == 0
            and state.completed_steps == 0
        ):
            # 周期性回顾：连续多轮无完成步骤时，认为任务可能跑偏。
            return EvaluationOutcome(
                passed=False,
                reason="no progress after periodic review",
                failure_kind="implicit_drift",
            )

        return EvaluationOutcome(passed=True)
