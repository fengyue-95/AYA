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


def test_planner_outputs_steps_only_and_executor_defaults_to_llm() -> None:
    class FakeTool:
        name = "browser_session_start"
        description = "start browser hitl session"

    def fake_generator(_goal: str, _tools: list[dict[str, str]]):
        return {
            "steps": [
                {
                    "objective": "启动浏览器任务",
                    "completion_criteria": "返回会话信息",
                }
            ]
        }

    planner = Planner(plan_generator=fake_generator)
    plan = planner.create_plan("启动浏览器任务", available_tools=[FakeTool()])
    assert len(plan.steps) == 1
    assert plan.steps[0].execution_mode == "decide_once"

    executor = StepExecutor(step_runner=lambda _a, _s: ExecutionResult(success=True, output="ok"))
    action = executor.build_action(plan.steps[0])
    assert action.tool == "llm"
    assert action.tool_args == {}
    assert action.execution_mode == "decide_once"


def test_planner_max_steps_from_env(monkeypatch) -> None:
    monkeypatch.setenv("MANUS_MAX_STEPS", "2")

    def fake_generator(_goal: str, _tools: list[dict[str, str]]):
        return {
            "steps": [
                {
                    "objective": "step1",
                    "completion_criteria": "done1",
                },
                {
                    "objective": "step2",
                    "completion_criteria": "done2",
                },
                {
                    "objective": "step3",
                    "completion_criteria": "done3",
                },
            ]
        }

    planner = Planner(plan_generator=fake_generator)
    plan = planner.create_plan("目标")
    assert len(plan.steps) == 2


def test_planner_enforces_multistep_for_web_build_and_local_run_goal() -> None:
    class FileWriteTool:
        name = "file_write"
        description = "write file"

    class BashBackgroundTool:
        name = "bash_background"
        description = "run command in background"

    class BrowserTool:
        name = "browser_session_start"
        description = "start browser hitl session"

    def fake_generator(_goal: str, _tools):
        return {
            "steps": [
                {
                    "objective": "用html写一个俄罗斯方块小游戏，并在本地浏览器中运行这个小游戏",
                    "completion_criteria": "完成需求",
                }
            ]
        }

    planner = Planner(plan_generator=fake_generator)
    plan = planner.create_plan(
        "用html写一个俄罗斯方块小游戏，并在本地浏览器中运行这个小游戏",
        available_tools=[FileWriteTool(), BashBackgroundTool(), BrowserTool()],
    )

    assert len(plan.steps) == 4
    assert plan.steps[0].objective
    assert plan.steps[1].objective
    assert plan.steps[2].objective
    assert plan.steps[3].objective


def test_planner_generate_plan_by_llm_does_not_inject_tool_specs(monkeypatch) -> None:
    class FakeTool:
        name = "query-tickets"
        description = "query train tickets"

    captured = {"called": False, "tool_specs_count": -1, "user_prompt": ""}

    def fake_generate_answer_with_tools(*, system_prompt, user_prompt, tool_specs, session_id, max_rounds):
        _ = max_rounds
        captured["called"] = True
        captured["tool_specs_count"] = len(tool_specs or [])
        captured["user_prompt"] = user_prompt
        return (
            '{"steps":[{"objective":"查询车票","completion_criteria":"返回车次"}]}'
        )

    import service.chat.llm_generation as llm_generation

    monkeypatch.setattr(llm_generation, "generate_answer_with_tools", fake_generate_answer_with_tools)

    planner = Planner()
    payload = planner._generate_plan_by_llm("查询南京到杭州高铁", [FakeTool()])
    assert captured["called"] is True
    assert captured["tool_specs_count"] == 0
    assert "fewest meaningful steps" in captured["user_prompt"]
    assert "Do not decompose tasks into micro-steps" in captured["user_prompt"]
    assert "must not specify concrete tool names" in captured["user_prompt"]
    assert "atomic and independent" not in captured["user_prompt"]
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


def test_cycle_stores_step_artifacts_and_payload() -> None:
    def runner(_action, _state):
        return ExecutionResult(
            success=True,
            output="结构化摘要",
            metadata={
                "step_completion_source": "tool_output",
                "step_artifact": {
                    "tool_name": "query-tickets",
                    "clean_text": "结构化摘要",
                    "screenshot_url": "https://example.com/shot.png",
                },
            },
        )

    state = run_manus_cycle(
        goal="生成结构化摘要",
        step_runner=runner,
        config=OrchestrationConfig(max_rounds=3),
    )

    assert state.step_artifacts["s1"]["tool_name"] == "query-tickets"
    payload = build_cycle_plan_payload(state)
    assert payload["step_artifacts"]["s1"]["screenshot_url"] == "https://example.com/shot.png"
    assert payload["steps"][0]["artifact"]["tool_name"] == "query-tickets"


def test_cycle_enters_needs_user_input_and_emits_clarification() -> None:
    emitted: list[tuple[str, dict]] = []

    def runner(_action, _state):
        return ExecutionResult(
            success=True,
            output='需要补充的内容是 "city"。',
            metadata={
                "control_signal": "needs_user_input",
                "needs_user_input_payload": {
                    "reason": "缺少出发城市",
                    "missing_slots": ["city"],
                    "questions": [
                        {"slot": "city", "question": "请告诉我出发城市。", "required": True}
                    ],
                    "user_message": '需要补充的内容是 "city"。',
                },
                "step_artifact": {
                    "tool_name": "ask-user",
                    "clean_text": '需要补充的内容是 "city"。',
                    "control_signal": "needs_user_input",
                    "awaiting_slots": ["city"],
                    "clarification_questions": [
                        {"slot": "city", "question": "请告诉我出发城市。", "required": True}
                    ],
                },
            },
        )

    state = run_manus_cycle(
        goal="查询天气",
        step_runner=runner,
        config=OrchestrationConfig(max_rounds=3),
        event_sink=lambda event_type, payload: emitted.append((event_type, dict(payload or {}))),
    )

    assert state.status == CycleStatus.NEEDS_USER_INPUT
    assert state.failure_reason == "请告诉我出发城市。"
    assert state.awaiting_slots == ["city"]
    assert state.clarification_questions == [
        {"slot": "city", "question": "请告诉我出发城市。", "required": True}
    ]
    clarification_events = [item for item in emitted if item[0] == "clarification.requested"]
    assert clarification_events
    assert clarification_events[-1][1]["missing_slots"] == ["city"]
    payload = build_cycle_plan_payload(state)
    assert payload["status"] == "needs_user_input"
    assert payload["awaiting_slots"] == ["city"]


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


def test_runtime_resolver_prefers_step_artifacts(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class FakeResolverLLM:
        def invoke(self, _prompt: str):
            return SimpleNamespace(content='{"resource":"已引用 artifact"}')

    def fake_build_llm():
        return FakeResolverLLM()

    def fake_resolve_by_llm(self, *, step, previous_results, unresolved_keys):
        _ = (step, unresolved_keys)
        captured["previous_results"] = previous_results
        return {"resource": "已引用 artifact"}

    import manus.tool_arg_resolver as resolver_module

    monkeypatch.setattr(resolver_module, "_build_llm", fake_build_llm)
    monkeypatch.setattr(RuntimeToolArgResolver, "_resolve_by_llm", fake_resolve_by_llm)

    step1 = PlanStep(
        step_id="s1",
        objective="浏览页面",
        completion_criteria="拿到页面摘要",
        tool_name="browser_session_start",
        status=StepStatus.DONE,
        result_summary="页面已打开",
    )
    step2 = PlanStep(
        step_id="s2",
        objective="读取截图链接",
        completion_criteria="拿到截图 URL",
        tool_name="extract_resource",
        tool_args={"resource": "上一步结果"},
        status=StepStatus.PENDING,
    )
    state = CycleState(
        goal="读取截图",
        plan=Plan(goal="读取截图", steps=[step1, step2]),
        outputs={"s1": "页面已打开"},
        step_artifacts={
            "s1": {
                "tool_name": "browser-session-start",
                "clean_text": "页面主要内容",
                "screenshot_url": "https://example.com/s1.png",
            }
        },
    )

    resolved = RuntimeToolArgResolver(enabled=True).resolve(step2, state)

    assert resolved.tool_args["resource"] == "已引用 artifact"
    previous_results = captured["previous_results"]
    assert isinstance(previous_results, list) and previous_results
    assert "screenshot_url" in str(previous_results[0]["artifact"])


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


def test_resume_snapshot_rehydrates_done_step_output_from_calls() -> None:
    captured: dict[str, str] = {"s1_output_seen_by_s2": ""}

    def runner(action, state):
        if action.step_id == "s2":
            captured["s1_output_seen_by_s2"] = str(state.outputs.get("s1") or "")
            return ExecutionResult(success=True, output="s2 完成")
        return ExecutionResult(success=True, output="unexpected")

    snapshot = {
        "steps": [
            {
                "step_id": "s1",
                "objective": "生成计算器文件",
                "completion_criteria": "写入 calculator.html",
                "status": "done",
                "result_summary": "",
                "calls": [
                    {
                        "round_index": 1,
                        "method": "tool.call",
                        "tool_name": "file_write",
                        "request": {"path": "calculator.html"},
                        "response": {"output": "已写入文件 calculator.html"},
                    }
                ],
            },
            {
                "step_id": "s2",
                "objective": "测试计算器功能",
                "completion_criteria": "返回测试结果",
                "status": "pending",
                "result_summary": "",
                "calls": [],
            },
        ]
    }

    state = run_manus_cycle(
        goal="继续测试计算器",
        step_runner=runner,
        config=OrchestrationConfig(max_rounds=3, drift_review_interval=0),
        resume_plan_snapshot=snapshot,
    )

    assert state.status == CycleStatus.COMPLETED
    assert captured["s1_output_seen_by_s2"] == "已写入文件 calculator.html"
