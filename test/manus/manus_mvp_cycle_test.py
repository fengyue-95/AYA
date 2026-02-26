from __future__ import annotations

import pathlib
import sys
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from manus.contracts import CycleState, CycleStatus, ExecutionResult, Plan, PlanStep, StepStatus
from manus.cycle import ManusCycle, build_cycle_plan_payload
from manus.executor import StepExecutor
from manus.planner import Planner
from manus.plan_act_flow import run_manus_cycle
from manus.runtime import OrchestrationConfig
from manus.tool_arg_resolver import RuntimeToolArgResolver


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


def test_planner_backfills_known_args_at_plan_time(monkeypatch) -> None:
    class FakeTool:
        name = "query-tickets"
        description = "query train tickets"

    def fake_generate_answer_with_tools(*, system_prompt, user_prompt, tool_specs, session_id, max_rounds):
        return '{"assignments":[{"step_id":"s1","tool_args":{"date":"2026-03-01","from_station":"南京","to_station":"杭州"}}]}'

    import service.chat.llm_generation as llm_generation

    monkeypatch.setattr(llm_generation, "generate_answer_with_tools", fake_generate_answer_with_tools)

    def fake_generator(_goal: str, _tools):
        return {
            "steps": [
                {
                    "objective": "查询车票",
                    "completion_criteria": "返回车次信息",
                    "tool": "query-tickets",
                    "tool_args": {
                        "from_station": "南京",
                        "to_station": "杭州",
                        "date": "待补充",
                    },
                }
            ]
        }

    planner = Planner(plan_generator=fake_generator)
    plan = planner.create_plan("查询 2026-03-01 南京到杭州高铁", available_tools=[FakeTool()])
    assert plan.steps[0].tool_args["date"] == "2026-03-01"
    assert plan.steps[0].tool_args["from_station"] == "南京"
    assert plan.steps[0].tool_args["to_station"] == "杭州"


def test_planner_generate_plan_by_llm_prefers_agent_when_tools_present(monkeypatch) -> None:
    class FakeTool:
        name = "query-tickets"
        description = "query train tickets"

    captured = {"called": False, "tool_count": 0}

    def fake_generate_answer_with_tools(*, system_prompt, user_prompt, tool_specs, session_id, max_rounds):
        captured["called"] = True
        captured["tool_count"] = len(tool_specs or [])
        return (
            '{"steps":[{"objective":"查询车票","completion_criteria":"返回车次",'
            '"tool":"query-tickets","tool_args":{"from_station":"南京南","to_station":"杭州东","train_date":"2026-03-01"}}]}'
        )

    import service.chat.llm_generation as llm_generation

    monkeypatch.setattr(llm_generation, "generate_answer_with_tools", fake_generate_answer_with_tools)

    planner = Planner()
    payload = planner._generate_plan_by_llm("查询南京到杭州高铁", [FakeTool()])
    assert captured["called"] is True
    assert captured["tool_count"] == 1
    assert isinstance(payload, dict)
    steps = payload.get("steps")
    assert isinstance(steps, list) and len(steps) == 1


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


def test_executor_build_action_resolves_args_from_previous_results() -> None:
    step1 = PlanStep(
        step_id="s1",
        objective="查询订单A",
        completion_criteria="拿到订单A详情",
        tool_name="query_order",
        tool_args={"order_id": "A"},
        status=StepStatus.DONE,
        result_summary="订单A: start=上海, end=杭州",
    )
    step2 = PlanStep(
        step_id="s2",
        objective="查询司机B",
        completion_criteria="拿到司机B信息",
        tool_name="query_driver",
        tool_args={"driver_id": "B"},
        status=StepStatus.DONE,
        result_summary="司机B: 可用车型=快车",
    )
    step3 = PlanStep(
        step_id="s3",
        objective="创建派单",
        completion_criteria="拿到派单结果",
        tool_name="dispatch_create",
        tool_args={"from": "上一步结果", "to": "上一步结果", "car_type": "上一步结果"},
        status=StepStatus.PENDING,
    )
    state = CycleState(
        goal="规划路线",
        plan=Plan(goal="规划路线", steps=[step1, step2, step3]),
        outputs={
            "s1": step1.result_summary,
            "s2": step2.result_summary,
        },
    )
    class FakeResolver:
        def resolve(self, _step, _state):
            return SimpleNamespace(
                tool_args={"from": "上海", "to": "杭州", "car_type": "快车"},
                metadata={
                    "arg_resolution_source": "llm",
                    "arg_resolution_used_history": True,
                },
            )

    executor = StepExecutor(
        step_runner=lambda action, _state: ExecutionResult(success=True, output=str(action.tool_args)),
        tool_arg_resolver=FakeResolver(),
    )
    action = executor.build_action(step3, state)
    assert action.tool_args["from"] == "上海"
    assert action.tool_args["to"] == "杭州"
    assert action.tool_args["car_type"] == "快车"
    result = executor.execute(action, state)
    assert result.success is True
    assert result.metadata.get("arg_resolution_used_history") is True


def test_runtime_resolver_only_fills_unresolved_args(monkeypatch) -> None:
    class FakeLLM:
        def invoke(self, _prompt: str):
            return SimpleNamespace(
                content='{"from":"深圳","to":"杭州","car_type":"快车"}'
            )

    import manus.tool_arg_resolver as resolver_module

    monkeypatch.setattr(resolver_module, "_build_llm", lambda: FakeLLM())
    resolver = RuntimeToolArgResolver(enabled=True)

    step1 = PlanStep(
        step_id="s1",
        objective="查询地址",
        completion_criteria="返回地址",
        tool_name="query_profile",
        tool_args={"id": "u1"},
        status=StepStatus.DONE,
        result_summary="用户地址：深圳",
    )
    step2 = PlanStep(
        step_id="s2",
        objective="创建行程",
        completion_criteria="行程创建成功",
        tool_name="trip_create",
        tool_args={"from": "上一步结果", "to": "杭州", "car_type": "待补充"},
        status=StepStatus.PENDING,
    )
    state = CycleState(
        goal="创建行程",
        plan=Plan(goal="创建行程", steps=[step1, step2]),
        outputs={"s1": "用户地址：深圳"},
    )
    resolved = resolver.resolve(step2, state)
    # from/car_type 属于未确定参数，应允许回填
    assert resolved.tool_args["from"] == "深圳"
    assert resolved.tool_args["car_type"] == "快车"
    # to 已是确定值，不应被 LLM 覆盖
    assert resolved.tool_args["to"] == "杭州"


def test_replan_injects_substeps_from_create_plan() -> None:
    def fake_generator(goal: str, _tools: list[dict[str, str]]):
        if "失败步骤目标" in goal:
            return {
                "steps": [
                    {
                        "objective": "子步骤A：补采集可验证结果",
                        "completion_criteria": "拿到A结果",
                        "tool": "llm",
                        "tool_args": {},
                    },
                    {
                        "objective": "子步骤B：汇总并输出",
                        "completion_criteria": "拿到B结果",
                        "tool": "llm",
                        "tool_args": {},
                    },
                ]
            }
        return {
            "steps": [
                {
                    "objective": "原始步骤：先执行会失败",
                    "completion_criteria": "原始步骤完成",
                    "tool": "llm",
                    "tool_args": {},
                },
                {
                    "objective": "后续步骤：应在重规划后继续执行",
                    "completion_criteria": "后续步骤完成",
                    "tool": "llm",
                    "tool_args": {},
                },
            ]
        }

    planner = Planner(plan_generator=fake_generator)

    def runner(action, _state):
        if action.instruction == "原始步骤：先执行会失败":
            return ExecutionResult(
                success=False,
                error_type="MockFailed",
                error_message="need replan",
            )
        return ExecutionResult(success=True, output=f"ok: {action.instruction}")

    emitted_events: list[tuple[str, dict]] = []

    cycle = ManusCycle(
        planner=planner,
        executor=StepExecutor(step_runner=runner),
        config=OrchestrationConfig(
            max_rounds=8,
            max_step_retries=0,
            max_fallbacks_per_step=0,
            max_replans=1,
        ),
        event_sink=lambda event_type, payload: emitted_events.append((event_type, payload)),
    )
    state = cycle.run(goal="验证 replan 注入", available_tools=None)

    assert state.status == CycleStatus.COMPLETED
    assert state.replan_count == 1
    objectives = [step.objective for step in state.plan.steps]
    assert objectives == [
        "子步骤A：补采集可验证结果",
        "子步骤B：汇总并输出",
        "基于子步骤结果复核并完成：原始步骤：先执行会失败",
        "后续步骤：应在重规划后继续执行",
    ]
    assert all(step.status.value == "done" for step in state.plan.steps)
    payload = build_cycle_plan_payload(state)
    assert payload["replan_history"]
    latest_mapping = payload["replan_history"][-1]
    assert latest_mapping["replaced_step_id"] == "s1"
    assert latest_mapping["new_step_ids"][:2] == ["s1.rp1.1", "s1.rp1.2"]
    assert latest_mapping["new_step_ids"][-1] == "s1"
    replan_events = [item for item in emitted_events if item[0] == "replan.applied"]
    assert replan_events
