from __future__ import annotations

import pathlib
import sys
from types import SimpleNamespace

from langchain_core.messages import HumanMessage, SystemMessage

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from manus.contracts import Action, CycleState, Plan, PlanStep, StepDecision, StepStatus
from manus.llm_client import _StepDecisionAttempt, _decide_step, build_chat_step_runner


def _build_state() -> CycleState:
    step = PlanStep(
        step_id="s1",
        objective="查询车票",
        completion_criteria="返回车次",
        tool_name="query-tickets",
        tool_args={},
        status=StepStatus.PENDING,
    )
    return CycleState(goal="查询车票", plan=Plan(goal="查询车票", steps=[step]))


def _build_document_state() -> CycleState:
    step = PlanStep(
        step_id="s1",
        objective="撰写技术综述文档",
        completion_criteria="生成一份技术综述文档并保存为文件",
        tool_name="llm",
        tool_args={},
        status=StepStatus.PENDING,
    )
    return CycleState(goal="生成文档", plan=Plan(goal="生成文档", steps=[step]))


def _attempt(decision: StepDecision | None, **kwargs) -> _StepDecisionAttempt:
    return _StepDecisionAttempt(decision=decision, **kwargs)


def test_build_chat_step_runner_filters_tools_by_action_tool(monkeypatch) -> None:
    captured: dict[str, object] = {"llm_called": False}

    def fake_generate_answer_with_tools(*, system_prompt, user_prompt, tool_specs, session_id, max_rounds):
        captured["llm_called"] = True
        return "ok"

    import service.chat.llm_generation as llm_generation

    monkeypatch.setattr(llm_generation, "generate_answer_with_tools", fake_generate_answer_with_tools)

    class FakeTicketTool:
        name = "query-tickets"
        description = ""

        def invoke(self, args):
            return {"success": True, "args": args, "trains": []}

    class FakeGeoTool:
        name = "maps_geo"
        description = ""

        def invoke(self, args):
            return {"ok": True, "args": args}

    tools = [FakeTicketTool(), FakeGeoTool()]
    runner = build_chat_step_runner(
        system_prompt="sys",
        user_prompt="user",
        tool_specs=tools,
        session_id="s-test",
        max_rounds=2,
    )
    action = Action(
        step_id="s1",
        instruction="查询南京到杭州高铁",
        tool="query_tickets",
        tool_args={"from_station": "南京", "to_station": "杭州", "train_date": "2026-03-01"},
    )

    result = runner(action, _build_state())
    assert result.success is True
    assert captured["llm_called"] is False
    assert '"success": true' in result.output
    assert '"from_station": "南京"' in result.output


def test_build_chat_step_runner_keeps_all_tools_for_llm_decision(monkeypatch) -> None:
    captured: dict[str, list[str]] = {}

    def fake_attempt_step(**kwargs):
        captured["tool_names"] = [str(getattr(item, "name", "")) for item in kwargs["tool_specs"]]
        return _attempt(StepDecision(kind="final_answer", final_answer="ok"))

    import manus.llm_client as llm_client_module

    monkeypatch.setattr(llm_client_module, "_attempt_step_decision", fake_attempt_step)

    tools = [
        SimpleNamespace(name="query-tickets", description=""),
        SimpleNamespace(name="maps_geo", description=""),
    ]
    runner = build_chat_step_runner(
        system_prompt="sys",
        user_prompt="user",
        tool_specs=tools,
        session_id="s-test",
        max_rounds=2,
    )
    action = Action(
        step_id="s1",
        instruction="整理结果",
        tool="llm",
        tool_args={},
    )

    result = runner(action, _build_state())
    assert result.success is True
    assert captured["tool_names"] == ["query-tickets", "maps_geo"]
    assert result.metadata.get("step_completion_source") == "bounded_react"


def test_decide_step_uses_system_and_human_messages(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class FakeLLM:
        def invoke(self, messages, config=None):
            captured["messages"] = list(messages or [])
            captured["config"] = config
            return SimpleNamespace(content='{"kind":"final_answer","final_answer":"ok"}')

    import manus.llm_client as llm_client_module

    monkeypatch.setattr(llm_client_module, "build_default_chat_llm", lambda session_id=None: FakeLLM())
    monkeypatch.setattr(
        llm_client_module,
        "build_langchain_invoke_config",
        lambda **_kwargs: {"callbacks": []},
    )

    step = PlanStep(
        step_id="s1",
        objective="查询天气",
        completion_criteria="返回天气结论",
        tool_name="llm",
        status=StepStatus.PENDING,
    )
    state = CycleState(goal="今天天气怎么样", plan=Plan(goal="今天天气怎么样", steps=[step]))
    action = Action(step_id="s1", instruction="查询天气", tool="llm", tool_args={})

    decision = _decide_step(
        system_prompt="你是天气助理，先确认地点。",
        user_prompt="今天天气怎么样",
        action=action,
        state=state,
        tool_specs=[],
        session_id="s-test",
    )

    assert decision is not None
    messages = captured["messages"]
    assert isinstance(messages, list)
    assert len(messages) == 2
    assert isinstance(messages[0], SystemMessage)
    assert isinstance(messages[1], HumanMessage)
    assert "你是天气助理" in str(messages[0].content)
    assert "### Original User Request" in str(messages[1].content)


def test_build_chat_step_runner_applies_tool_summary(monkeypatch) -> None:
    class FakeSummarizer:
        def __init__(self, session_id=None):
            _ = session_id

        def summarize_if_needed(self, *, tool_name, instruction, raw_output):
            _ = (tool_name, instruction, raw_output)
            return "总结后的工具输出", {"tool_output_summary_applied": True}

    import manus.llm_client as llm_client_module

    monkeypatch.setattr(llm_client_module, "ToolOutputSummarizer", FakeSummarizer)

    class FakeTicketTool:
        name = "query-tickets"
        description = ""

        def invoke(self, args):
            return {"success": True, "args": args, "trains": [{"train_no": "G1"}]}

    runner = build_chat_step_runner(
        system_prompt="sys",
        user_prompt="user",
        tool_specs=[FakeTicketTool()],
        session_id="s-test",
        max_rounds=2,
    )
    action = Action(
        step_id="s1",
        instruction="查询南京到杭州高铁",
        tool="query_tickets",
        tool_args={"from_station": "南京", "to_station": "杭州", "train_date": "2026-03-01"},
    )

    result = runner(action, _build_state())
    assert result.success is True
    assert result.output == "总结后的工具输出"
    assert result.metadata.get("tool_output_summary_applied") is True


def test_build_chat_step_runner_decide_once_requires_final_answer_after_tool_call(monkeypatch) -> None:
    decisions = iter(
        [
            StepDecision(
                kind="tool_call",
                tool_name="query-tickets",
                tool_args={"from_station": "南京", "to_station": "杭州", "train_date": "2026-03-01"},
                assumptions=["使用默认成人票"],
            ),
            StepDecision(kind="final_answer", final_answer="查票完成"),
        ]
    )

    def fake_attempt_step(**_kwargs):
        return _attempt(next(decisions))

    import manus.llm_client as llm_client_module

    monkeypatch.setattr(llm_client_module, "_attempt_step_decision", fake_attempt_step)

    class FakeTicketTool:
        name = "query-tickets"
        description = ""

        def invoke(self, args):
            return {"success": True, "args": args, "trains": [{"train_no": "G1"}]}

    runner = build_chat_step_runner(
        system_prompt="sys",
        user_prompt="user",
        tool_specs=[FakeTicketTool()],
        session_id="s-test",
    )
    action = Action(step_id="s1", instruction="查票", tool="llm", tool_args={})

    result = runner(action, _build_state())

    assert result.success is True
    assert result.output == "查票完成"
    assert result.metadata.get("step_completion_source") == "bounded_react"
    artifact = result.metadata.get("step_artifact") or {}
    assert artifact.get("tool_name") == "llm"


def test_build_chat_step_runner_decide_once_ask_user_returns_control_signal(monkeypatch) -> None:
    def fake_attempt_step(**_kwargs):
        return _attempt(StepDecision(
            kind="tool_call",
            tool_name="ask-user",
            tool_args={
                "reason": "缺少出发城市",
                "missing_slots": ["city"],
                "questions": [{"slot": "city", "question": "请告诉我出发城市。", "required": True}],
            },
        ))

    import manus.llm_client as llm_client_module

    monkeypatch.setattr(llm_client_module, "_attempt_step_decision", fake_attempt_step)

    class AskUserTool:
        name = "ask-user"
        description = ""

        def invoke(self, args):
            return {
                "control_signal": "needs_user_input",
                "reason": args["reason"],
                "missing_slots": list(args["missing_slots"]),
                "questions": list(args["questions"]),
                "user_message": '需要补充的内容是 "city"。',
            }

    runner = build_chat_step_runner(
        system_prompt="sys",
        user_prompt="user",
        tool_specs=[AskUserTool()],
        session_id="s-test",
    )
    action = Action(step_id="s1", instruction="补充出发城市", tool="llm", tool_args={})

    result = runner(action, _build_state())

    assert result.success is True
    assert result.output == "请告诉我出发城市。"
    assert result.metadata.get("control_signal") == "needs_user_input"
    payload = result.metadata.get("needs_user_input_payload")
    assert isinstance(payload, dict)
    assert payload.get("missing_slots") == ["city"]
    assert payload.get("user_message") == "请告诉我出发城市。"
    artifact = result.metadata.get("step_artifact") or {}
    assert artifact.get("control_signal") == "needs_user_input"
    assert artifact.get("awaiting_slots") == ["city"]


def test_build_chat_step_runner_bounded_react_completes(monkeypatch) -> None:
    decisions = iter(
        [
            StepDecision(kind="tool_call", tool_name="query-tickets", tool_args={"from_station": "南京"}),
            StepDecision(kind="final_answer", final_answer="已完成收敛"),
        ]
    )

    def fake_attempt_step(**_kwargs):
        return _attempt(next(decisions))

    import manus.llm_client as llm_client_module

    monkeypatch.setattr(llm_client_module, "_attempt_step_decision", fake_attempt_step)

    class FakeTicketTool:
        name = "query-tickets"
        description = ""

        def invoke(self, args):
            return {"success": True, "args": args, "trains": [{"train_no": "G1"}]}

    runner = build_chat_step_runner(
        system_prompt="sys",
        user_prompt="user",
        tool_specs=[FakeTicketTool()],
        session_id="s-test",
    )
    action = Action(
        step_id="s1",
        instruction="查票并汇总",
        tool="llm",
        tool_args={},
        execution_mode="bounded_react",
        max_internal_rounds=3,
    )

    result = runner(action, _build_state())

    assert result.success is True
    assert result.output == "已完成收敛"
    assert result.metadata.get("step_completion_source") == "bounded_react"


def test_build_chat_step_runner_bounded_react_exhausts(monkeypatch) -> None:
    def fake_attempt_step(**_kwargs):
        return _attempt(
            StepDecision(kind="tool_call", tool_name="query-tickets", tool_args={"from_station": "南京"})
        )

    import manus.llm_client as llm_client_module

    monkeypatch.setattr(llm_client_module, "_attempt_step_decision", fake_attempt_step)

    class FakeTicketTool:
        name = "query-tickets"
        description = ""

        def invoke(self, args):
            return {"success": True, "args": args, "trains": [{"train_no": "G1"}]}

    runner = build_chat_step_runner(
        system_prompt="sys",
        user_prompt="user",
        tool_specs=[FakeTicketTool()],
        session_id="s-test",
    )
    action = Action(
        step_id="s1",
        instruction="查票并汇总",
        tool="llm",
        tool_args={},
        execution_mode="bounded_react",
        max_internal_rounds=2,
    )

    result = runner(action, _build_state())

    assert result.success is False
    assert result.error_type == "BoundedReactExhausted"
    assert result.metadata.get("bounded_react_exhausted") is True


def test_build_chat_step_runner_bounded_react_feeds_method_hook_failure_to_llm(monkeypatch) -> None:
    seen_observations: list[list[dict[str, object]]] = []
    call_index = {"value": 0}

    def fake_attempt_step(**kwargs):
        call_index["value"] += 1
        current = [dict(item) for item in list(kwargs.get("observations") or [])]
        seen_observations.append(current)
        if call_index["value"] == 1:
            return _attempt(StepDecision(
                kind="tool_call",
                tool_name="browser-session-start",
                tool_args={"task": "打开并检查页面"},
            ))
        return _attempt(StepDecision(kind="final_answer", final_answer="根据失败反馈已完成修复"))

    import manus.llm_client as llm_client_module

    monkeypatch.setattr(llm_client_module, "_attempt_step_decision", fake_attempt_step)

    class BrowserStartTool:
        name = "browser-session-start"
        description = ""

        def invoke(self, args):
            _ = args
            return {"session_id": "s-1", "status": "running"}

    runner = build_chat_step_runner(
        system_prompt="sys",
        user_prompt="user",
        tool_specs=[BrowserStartTool()],
        session_id="s-test",
    )
    action = Action(
        step_id="s1",
        instruction="通过浏览器完成任务",
        tool="llm",
        tool_args={},
        execution_mode="bounded_react",
        max_internal_rounds=2,
    )

    result = runner(action, _build_state())

    assert result.success is True
    assert result.output == "根据失败反馈已完成修复"
    assert len(seen_observations) >= 2
    feedback = seen_observations[1][0].get("method_hook_feedback")
    assert isinstance(feedback, dict)
    assert feedback.get("phase") == "post"
    assert feedback.get("method_name") == "browser-session-start"


def test_build_chat_step_runner_decide_once_repair_round_from_method_hook_failure(monkeypatch) -> None:
    seen_observations: list[list[dict[str, object]]] = []
    call_index = {"value": 0}

    def fake_attempt_step(**kwargs):
        call_index["value"] += 1
        current = [dict(item) for item in list(kwargs.get("observations") or [])]
        seen_observations.append(current)
        if call_index["value"] == 1:
            return _attempt(StepDecision(
                kind="tool_call",
                tool_name="browser-session-start",
                tool_args={"task": "打开并检查页面"},
            ))
        return _attempt(StepDecision(kind="final_answer", final_answer="修复轮完成"))

    import manus.llm_client as llm_client_module

    monkeypatch.setattr(llm_client_module, "_attempt_step_decision", fake_attempt_step)

    class BrowserStartTool:
        name = "browser-session-start"
        description = ""

        def invoke(self, args):
            _ = args
            return {"session_id": "s-2", "status": "running"}

    runner = build_chat_step_runner(
        system_prompt="sys",
        user_prompt="user",
        tool_specs=[BrowserStartTool()],
        session_id="s-test",
    )
    action = Action(step_id="s1", instruction="执行浏览器步骤", tool="llm", tool_args={})

    result = runner(action, _build_state())

    assert result.success is True
    assert result.output == "修复轮完成"
    assert call_index["value"] == 2
    assert len(seen_observations) >= 2
    feedback = seen_observations[1][0].get("method_hook_feedback")
    assert isinstance(feedback, dict)
    assert feedback.get("phase") == "post"


def test_build_chat_step_runner_auto_materializes_long_form_final_answer(monkeypatch) -> None:
    long_text = "# 白皮书\n\n" + ("正文内容\n" * 400)

    def fake_attempt_step(**_kwargs):
        return _attempt(StepDecision(kind="final_answer", final_answer=long_text))

    import manus.llm_client as llm_client_module

    monkeypatch.setattr(llm_client_module, "_attempt_step_decision", fake_attempt_step)

    class FakeFileWriteTool:
        name = "file_write"
        description = ""

        def invoke(self, args):
            return {
                "status": "ok",
                "path": f"/tmp/{args['path']}",
                "relative_path": args["path"],
                "name": "whitepaper.md",
                "download_url": "https://example.com/download/whitepaper.md",
            }

    runner = build_chat_step_runner(
        system_prompt="sys",
        user_prompt="生成一份关于生成式AI医疗影像应用的白皮书",
        tool_specs=[FakeFileWriteTool()],
        session_id="s-test",
    )
    action = Action(step_id="s1", instruction="撰写完整白皮书文档", tool="llm", tool_args={})

    result = runner(action, _build_state())

    assert result.success is True
    assert "已生成并保存为文件" in result.output
    assert result.metadata.get("auto_file_materialized") is True
    artifact = result.metadata.get("step_artifact") or {}
    assert artifact.get("tool_name") == "file-write"
    assert artifact.get("relative_path", "").startswith("deliverables/")


def test_build_chat_step_runner_requires_real_generated_file_for_document_step(monkeypatch) -> None:
    decisions = iter(
        [
            StepDecision(kind="final_answer", final_answer="技术综述文档已整理完成，请查收。"),
            StepDecision(kind="tool_call", tool_name="file_write", tool_args={"path": "deliverables/s1-技术综述.md", "content": "# 技术综述\n\n正文"}),
            StepDecision(kind="final_answer", final_answer="技术综述文档已生成并保存为文件。"),
        ]
    )

    def fake_attempt_step(**_kwargs):
        return _attempt(next(decisions))

    import manus.llm_client as llm_client_module
    import manus.contracts as contracts_module

    monkeypatch.setattr(llm_client_module, "_attempt_step_decision", fake_attempt_step)
    monkeypatch.setattr(contracts_module, "get_bounded_react_max_internal_rounds", lambda: 3)

    class FakeFileWriteTool:
        name = "file_write"
        description = ""

        def invoke(self, args):
            return {
                "status": "ok",
                "path": f"/tmp/{args['path']}",
                "relative_path": args["path"],
                "name": "s1-技术综述.md",
                "download_url": "https://example.com/download/s1-技术综述.md",
            }

    runner = build_chat_step_runner(
        system_prompt="sys",
        user_prompt="生成技术综述文档",
        tool_specs=[FakeFileWriteTool()],
        session_id="s-test",
    )
    action = Action(
        step_id="s1",
        instruction="撰写技术综述文档",
        tool="llm",
        tool_args={},
        execution_mode="bounded_react",
    )

    result = runner(action, _build_document_state())

    assert result.success is True
    assert result.output == "技术综述文档已生成并保存为文件。"
    artifact = result.metadata.get("step_artifact") or {}
    assert artifact.get("relative_path") == "deliverables/s1-技术综述.md"
    assert artifact.get("download_url") == "https://example.com/download/s1-技术综述.md"


def test_build_chat_step_runner_rejects_document_step_without_generated_file(monkeypatch) -> None:
    def fake_attempt_step(**_kwargs):
        return _attempt(StepDecision(kind="final_answer", final_answer="技术综述文档已整理完成，请查收。"))

    import manus.llm_client as llm_client_module
    import manus.contracts as contracts_module

    monkeypatch.setattr(llm_client_module, "_attempt_step_decision", fake_attempt_step)
    monkeypatch.setattr(contracts_module, "get_bounded_react_max_internal_rounds", lambda: 2)

    runner = build_chat_step_runner(
        system_prompt="sys",
        user_prompt="生成技术综述文档",
        tool_specs=[],
        session_id="s-test",
    )
    action = Action(
        step_id="s1",
        instruction="撰写技术综述文档",
        tool="llm",
        tool_args={},
        execution_mode="bounded_react",
    )

    result = runner(action, _build_document_state())

    assert result.success is False
    assert result.error_type == "MissingGeneratedFile"
    assert result.metadata.get("required_generated_file") is True


def test_build_chat_step_runner_invalid_step_decision_exposes_diagnostics(monkeypatch) -> None:
    def fake_attempt_step(**_kwargs):
        return _attempt(
            None,
            raw_content='{"kind":"final_answer"}',
            payload={"kind": "final_answer"},
            error_type="DecisionPayloadInvalid",
            error_detail="parsed JSON did not match the whitebox decision schema",
        )

    import manus.llm_client as llm_client_module

    monkeypatch.setattr(llm_client_module, "_attempt_step_decision", fake_attempt_step)

    runner = build_chat_step_runner(
        system_prompt="sys",
        user_prompt="生成文档",
        tool_specs=[],
        session_id="s-test",
    )
    action = Action(step_id="s1", instruction="生成文档", tool="llm", tool_args={})

    result = runner(action, _build_state())

    assert result.success is False
    assert result.error_type == "InvalidStepDecision"
    assert result.metadata.get("step_decision_error_type") == "DecisionPayloadInvalid"
    assert result.metadata.get("step_decision_payload") == {"kind": "final_answer"}
    assert result.metadata.get("step_decision_raw_preview") == '{"kind":"final_answer"}'
