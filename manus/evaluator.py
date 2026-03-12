"""MVP evaluator.

职责：
- 判断某一步骤是否通过
- 区分显性失败（异常/报错）与隐性失败（空结果/循环/跑偏）
"""
from __future__ import annotations

import json
import os
import re

from manus.contracts import Action, CycleState, EvaluationOutcome, ExecutionResult, PlanStep
from manus.runtime import OrchestrationConfig
from service.common.langchain_factory import build_default_chat_llm

_JSON_BLOCK_PATTERN = re.compile(r"\{[\s\S]*\}")
_CAPABILITY_LIMIT_HINTS = (
    "无法直接获取",
    "工具调用限制",
    "受限",
    "无法完成",
    "无法提供",
    "不支持",
    "需要您手动",
    "请使用导航软件",
    "不能",
    "unable to",
    "cannot",
)
_MISSING_INPUT_HINTS = (
    "请告诉我",
    "请提供",
    "请补充",
    "请确认",
    "我需要知道",
    "为继续执行",
    "以便我继续",
    "才能继续",
    "继续前请",
    "缺少",
)


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _extract_json(raw: str) -> dict | None:
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = text.strip("`")
        lines = [line for line in text.splitlines() if line.strip().lower() != "json"]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    match = _JSON_BLOCK_PATTERN.search(raw or "")
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _build_eval_llm() -> object | None:
    return build_default_chat_llm()


def _looks_like_missing_input_request(output: str) -> bool:
    """识别“要求用户补充缺失参数”的输出。"""
    text = (output or "").strip()
    if not text:
        return False
    for hint in _MISSING_INPUT_HINTS:
        if hint in text:
            return True
    return False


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
        - implicit_unmet_criteria：输出未满足步骤完成判据
        - tool_capability_limit：工具能力限制导致步骤目标未达成
        """

        if not result.success:
            reason = result.error_message or "execution failed"
            return EvaluationOutcome(passed=False, reason=reason, failure_kind="explicit")

        if bool(result.metadata.get("bounded_react_exhausted")):
            return EvaluationOutcome(
                passed=False,
                reason="bounded react exhausted before satisfying completion criteria",
                failure_kind="implicit_unmet_criteria",
            )

        output = (result.output or "").strip()
        if not output:
            return EvaluationOutcome(
                passed=False,
                reason="empty output is treated as implicit failure",
                failure_kind="implicit_empty",
            )

        # for hint in _CAPABILITY_LIMIT_HINTS:
        #     if hint in output:
        #         return EvaluationOutcome(
        #             passed=False,
        #             reason=f"tool capability limit detected: {hint}",
        #             failure_kind="tool_capability_limit",
        #         )

        llm_judge_enabled = _bool_env("MANUS_EVAL_LLM_CRITERIA_ENABLED", True)
        if llm_judge_enabled:
            llm_outcome = self._evaluate_completion_by_llm(step=step, action=action, output=output)
            if llm_outcome is not None:
                return llm_outcome

        # if _looks_like_missing_input_request(output):
        #     return EvaluationOutcome(
        #         passed=False,
        #         reason="output asks user for missing inputs instead of delivering result",
        #         failure_kind="implicit_unmet_criteria",
        #     )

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

    @staticmethod
    def _evaluate_completion_by_llm(
        *,
        step: PlanStep,
        action: Action,
        output: str,
    ) -> EvaluationOutcome | None:
        llm = _build_eval_llm()
        if llm is None:
            return None
        prompt = (
            "你是步骤完成判据评估器，请判断输出是否基本满足该步骤的完成判据。\n"
            "输出严格 JSON，不要 markdown，不要解释。\n"
            "JSON 格式：\n"
            "{\n"
            '  "passed": true,\n'
            '  "failure_kind": "implicit_unmet_criteria|tool_capability_limit|none",\n'
            '  "reason": "简短原因"\n'
            "}\n"
            f"步骤目标: {step.objective}\n"
            f"完成判据: {step.completion_criteria}\n"
            f"建议工具: {action.tool}\n"
            f"步骤输出: {output[:3000]}"
        )
        try:
            response = llm.invoke(prompt)
        except Exception:
            return None
        payload = _extract_json(str(getattr(response, "content", "") or ""))
        if not payload:
            return None
        passed = bool(payload.get("passed"))
        if passed:
            return EvaluationOutcome(passed=True)
        reason = str(payload.get("reason") or "output does not satisfy completion criteria").strip()
        kind = str(payload.get("failure_kind") or "implicit_unmet_criteria").strip()
        if kind not in {"implicit_unmet_criteria", "tool_capability_limit"}:
            kind = "implicit_unmet_criteria"
        return EvaluationOutcome(
            passed=False,
            reason=reason,
            failure_kind=kind,
        )
