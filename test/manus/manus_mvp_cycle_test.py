from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from manus.contracts import CycleStatus, ExecutionResult
from manus.cycle import build_cycle_plan_payload
from manus.executor import StepExecutor
from manus.planner import Planner
from manus.plan_act_flow import run_manus_cycle
from manus.runtime import OrchestrationConfig


def test_mvp_cycle_completes_on_success() -> None:
    def runner(action, _state):
        return ExecutionResult(success=True, output=f"ok: {action.instruction}")

    state = run_manus_cycle(
        goal="整理用户需求并输出结论",
        step_runner=runner,
        config=OrchestrationConfig(max_rounds=5),
    )
    assert state.status == CycleStatus.COMPLETED
    assert state.final_answer
    assert state.completed_steps >= 1


def test_mvp_cycle_retries_explicit_error_then_succeeds() -> None:
    calls = {"count": 0}

    def runner(_action, _state):
        calls["count"] += 1
        if calls["count"] == 1:
            return ExecutionResult(
                success=False,
                error_type="RuntimeError",
                error_message="mock failure",
            )
        return ExecutionResult(success=True, output="recovered")

    state = run_manus_cycle(
        goal="输出恢复结果",
        step_runner=runner,
        config=OrchestrationConfig(max_rounds=4, max_step_retries=1),
    )
    assert state.status == CycleStatus.COMPLETED
    assert calls["count"] == 2
    assert state.plan.steps[0].retry_count == 1


def test_mvp_cycle_handles_empty_success_with_fallback() -> None:
    calls = {"count": 0}

    def runner(action, _state):
        calls["count"] += 1
        if calls["count"] == 1:
            return ExecutionResult(success=True, output="")
        assert "改变策略" in action.instruction
        return ExecutionResult(success=True, output="fallback output")

    state = run_manus_cycle(
        goal="输出非空结果",
        step_runner=runner,
        config=OrchestrationConfig(
            max_rounds=4,
            max_step_retries=0,
            max_fallbacks_per_step=1,
            max_replans=0,
        ),
    )
    assert state.status == CycleStatus.COMPLETED
    assert state.final_answer == "fallback output"
    assert state.plan.steps[0].fallback_count == 1


def test_planner_returns_tool_and_args_and_executor_uses_it() -> None:
    class FakeTool:
        name = "web_search"
        description = "search the web"

    def fake_generator(_goal: str, _tools: list[dict[str, str]]):
        return {
            "steps": [
                {
                    "objective": "检索最近新闻",
                    "completion_criteria": "返回新闻摘要",
                    "tool": "web_search",
                    "tool_args": {"query": "AI news"},
                }
            ]
        }

    planner = Planner(plan_generator=fake_generator)
    plan = planner.create_plan("帮我看新闻", available_tools=[FakeTool()])
    assert len(plan.steps) == 1
    assert plan.steps[0].tool_name == "web_search"
    assert plan.steps[0].tool_args == {"query": "AI news"}

    executor = StepExecutor(step_runner=lambda _a, _s: ExecutionResult(success=True, output="ok"))
    action = executor.build_action(plan.steps[0])
    assert action.tool == "web_search"
    assert action.tool_args == {"query": "AI news"}


def test_planner_max_steps_from_env(monkeypatch) -> None:
    monkeypatch.setenv("MANUS_MAX_STEPS", "2")

    def fake_generator(_goal: str, _tools: list[dict[str, str]]):
        return {
            "steps": [
                {
                    "objective": "step1",
                    "completion_criteria": "done1",
                    "tool": "llm",
                    "tool_args": {},
                },
                {
                    "objective": "step2",
                    "completion_criteria": "done2",
                    "tool": "llm",
                    "tool_args": {},
                },
                {
                    "objective": "step3",
                    "completion_criteria": "done3",
                    "tool": "llm",
                    "tool_args": {},
                },
            ]
        }

    planner = Planner(plan_generator=fake_generator)
    plan = planner.create_plan("目标")
    assert len(plan.steps) == 2


def test_cycle_plan_payload_contains_call_details() -> None:
    def runner(action, _state):
        return ExecutionResult(
            success=True,
            output=f"output for {action.instruction}",
            metadata={"mock": True},
        )

    state = run_manus_cycle(
        goal="生成一条结果",
        step_runner=runner,
        config=OrchestrationConfig(max_rounds=3),
    )
    payload = build_cycle_plan_payload(state)
    assert payload["steps"]
    step = payload["steps"][0]
    assert step["calls"]
    first_call = step["calls"][0]
    assert first_call["method"] == "executor.execute"
    assert "request" in first_call
    assert "response" in first_call
