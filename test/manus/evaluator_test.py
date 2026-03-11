from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from manus.contracts import Action, CycleState, EvaluationOutcome, ExecutionResult, Plan, PlanStep
from manus.evaluator import StepEvaluator
from manus.runtime import OrchestrationConfig


def _build_test_context() -> tuple[CycleState, PlanStep, Action, OrchestrationConfig]:
    step = PlanStep(
        step_id="s1",
        objective="确定问候语回复的基本格式和内容",
        completion_criteria="返回简短问候语",
    )
    state = CycleState(goal="你好", plan=Plan(goal="你好", steps=[step]))
    action = Action(step_id="s1", instruction=step.objective, tool="llm")
    config = OrchestrationConfig(max_rounds=4, drift_review_interval=0)
    return state, step, action, config


def test_evaluator_greeting_with_qingwen_is_not_missing_input(monkeypatch) -> None:
    monkeypatch.setenv("MANUS_EVAL_LLM_CRITERIA_ENABLED", "0")
    state, step, action, config = _build_test_context()
    result = ExecutionResult(success=True, output="你好！请问有什么可以帮你？")

    outcome = StepEvaluator().evaluate(state, step, action, result, config)

    assert outcome.passed is True
    assert outcome.failure_kind is None


def test_evaluator_detects_missing_input_request_when_llm_disabled(monkeypatch) -> None:
    monkeypatch.setenv("MANUS_EVAL_LLM_CRITERIA_ENABLED", "0")
    state, step, action, config = _build_test_context()
    result = ExecutionResult(success=True, output="请提供出发地和目的地，才能继续。")

    outcome = StepEvaluator().evaluate(state, step, action, result, config)

    assert outcome.passed is False
    assert outcome.failure_kind == "implicit_unmet_criteria"


def test_evaluator_uses_llm_judge_when_available(monkeypatch) -> None:
    monkeypatch.setenv("MANUS_EVAL_LLM_CRITERIA_ENABLED", "1")
    state, step, action, config = _build_test_context()
    result = ExecutionResult(success=True, output="请提供出发地和目的地，才能继续。")
    monkeypatch.setattr(
        StepEvaluator,
        "_evaluate_completion_by_llm",
        staticmethod(lambda **_kwargs: EvaluationOutcome(passed=True)),
    )

    outcome = StepEvaluator().evaluate(state, step, action, result, config)

    assert outcome.passed is True
    assert outcome.failure_kind is None


def test_evaluator_marks_bounded_react_exhausted_as_unmet_criteria(monkeypatch) -> None:
    monkeypatch.setenv("MANUS_EVAL_LLM_CRITERIA_ENABLED", "0")
    state, step, action, config = _build_test_context()
    result = ExecutionResult(
        success=True,
        output="still searching",
        metadata={"bounded_react_exhausted": True},
    )

    outcome = StepEvaluator().evaluate(state, step, action, result, config)

    assert outcome.passed is False
    assert outcome.failure_kind == "implicit_unmet_criteria"
