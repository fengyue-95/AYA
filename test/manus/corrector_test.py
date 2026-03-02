from __future__ import annotations

from manus.contracts import (
    Action,
    CorrectionStrategy,
    CycleState,
    EvaluationOutcome,
    ExecutionResult,
    Plan,
    PlanStep,
    StepStatus,
)
from manus.corrector import StepCorrector
from manus.runtime import OrchestrationConfig


def _build_state_and_step() -> tuple[CycleState, PlanStep]:
    step = PlanStep(
        step_id="s1",
        objective="启动浏览器会话验证页面",
        completion_criteria="浏览器会话进入终态",
        tool_name="browser_session_start",
        tool_args={"task": "open local page"},
        status=StepStatus.ACTIVE,
    )
    state = CycleState(goal="验证页面", plan=Plan(goal="验证页面", steps=[step]))
    return state, step


def _build_config() -> OrchestrationConfig:
    return OrchestrationConfig(
        max_rounds=8,
        max_step_retries=1,
        max_fallbacks_per_step=1,
        max_replans=1,
        loop_window=3,
        drift_review_interval=4,
    )


def test_browser_session_not_completed_retries_first() -> None:
    state, step = _build_state_and_step()
    action = Action(
        step_id="s1",
        instruction=step.objective,
        tool="browser_session_start",
        tool_args={"task": "open local page"},
    )
    result = ExecutionResult(
        success=False,
        error_type="BrowserSessionNotCompleted",
        error_message="browser session is not completed yet",
    )
    outcome = EvaluationOutcome(
        passed=False,
        failure_kind="explicit",
        reason="browser session is not completed yet",
    )

    decision = StepCorrector().decide(state, step, action, result, outcome, _build_config())
    assert decision.strategy == CorrectionStrategy.RETRY
    assert "waiting browser terminal state" in decision.reason


def test_browser_session_timeout_asks_user_after_retry_exhausted() -> None:
    state, step = _build_state_and_step()
    step.retry_count = 1
    action = Action(
        step_id="s1",
        instruction=step.objective,
        tool="browser_session_start",
        tool_args={"task": "open local page"},
    )
    result = ExecutionResult(
        success=False,
        error_type="BrowserSessionTimeout",
        error_message="browser session is not completed yet: timeout",
    )
    outcome = EvaluationOutcome(
        passed=False,
        failure_kind="explicit",
        reason="browser session is not completed yet: timeout",
    )

    decision = StepCorrector().decide(state, step, action, result, outcome, _build_config())
    assert decision.strategy == CorrectionStrategy.ASK_USER
    assert "browser session still running" in decision.reason

