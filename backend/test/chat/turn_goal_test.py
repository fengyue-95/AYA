from __future__ import annotations

import pathlib
import sys
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import service.chat.turn_goal as turn_goal_module
from backend.service.chat.turn_goal import TurnRuntimeContext, merge_orchestration_goal


def test_merge_goal_forced_new_intent_skips_supplement() -> None:
    messages = [
        SimpleNamespace(role="user", content="帮我规划南京到杭州行程，含高铁和住宿"),
        SimpleNamespace(role="assistant", content="请补充出发日期"),
        SimpleNamespace(role="user", content="明天"),
    ]
    result = merge_orchestration_goal(
        messages=messages,
        standalone_query="明天",
        force_new_intent=True,
    )
    assert result.turn_type == "new_intent"
    assert result.reason == "forced_new_intent_after_failure"
    assert result.orchestration_goal == "明天"
    assert result.supplement == ""


def test_merge_goal_fallback_keeps_task_base_after_multi_supplements(monkeypatch) -> None:
    monkeypatch.setattr(turn_goal_module, "_build_llm", lambda _sid: None)
    messages = [
        SimpleNamespace(role="user", content="帮我规划从南京出发到杭州的行程，包括高铁、美食、住宿"),
        SimpleNamespace(role="assistant", content="请补充出发时间"),
        SimpleNamespace(role="user", content="2026-02-27 下午三点以后"),
        SimpleNamespace(role="assistant", content="请确认出发时间是否为 2026-02-27 下午三点以后"),
        SimpleNamespace(role="user", content="确认"),
    ]
    result = merge_orchestration_goal(
        messages=messages,
        standalone_query="确认",
        runtime_context=TurnRuntimeContext(
            last_run_status="needs_user_input",
            base_goal="帮我规划从南京出发到杭州的行程，包括高铁、美食、住宿",
            awaiting_slots=["出发时间"],
        ),
    )
    assert result.turn_type == "supplement"
    assert "帮我规划从南京出发到杭州的行程" in result.base_goal
    assert "补充信息：确认" in result.orchestration_goal


def test_merge_goal_llm_supplement_bad_base_is_corrected(monkeypatch) -> None:
    class FakeLLM:
        def invoke(self, _prompt: str):
            return SimpleNamespace(
                content=(
                    '{"turn_type":"supplement","base_goal":"2026-02-27 下午三点以后",'
                    '"supplement":"确认","orchestration_goal":"2026-02-27 下午三点以后\\n补充信息：确认",'
                    '"reason":"llm"}'
                )
            )

    monkeypatch.setattr(turn_goal_module, "_build_llm", lambda _sid: FakeLLM())
    messages = [
        SimpleNamespace(role="user", content="帮我规划从南京出发到杭州的行程，包括高铁、美食、住宿"),
        SimpleNamespace(role="assistant", content="请补充出发时间"),
        SimpleNamespace(role="user", content="2026-02-27 下午三点以后"),
        SimpleNamespace(role="assistant", content="请确认出发时间是否为 2026-02-27 下午三点以后"),
        SimpleNamespace(role="user", content="确认"),
    ]
    result = merge_orchestration_goal(
        messages=messages,
        standalone_query="确认",
        runtime_context=TurnRuntimeContext(
            last_run_status="needs_user_input",
            base_goal="帮我规划从南京出发到杭州的行程，包括高铁、美食、住宿",
            awaiting_slots=["出发时间"],
        ),
    )
    assert result.turn_type == "supplement"
    assert "帮我规划从南京出发到杭州的行程" in result.base_goal
    assert "补充信息：确认" in result.orchestration_goal


def test_merge_goal_runtime_awaiting_slots_prefers_supplement() -> None:
    messages = [
        SimpleNamespace(role="user", content="帮我规划南京到杭州行程，含高铁和酒店"),
        SimpleNamespace(role="assistant", content="请补充出发日期"),
        SimpleNamespace(role="user", content="2026-02-28"),
    ]
    result = merge_orchestration_goal(
        messages=messages,
        standalone_query="2026-02-28",
        runtime_context=TurnRuntimeContext(
            last_run_status="needs_user_input",
            base_goal="帮我规划南京到杭州行程，含高铁和酒店",
            awaiting_slots=["出发日期"],
        ),
    )
    assert result.turn_type == "supplement"
    assert result.reason == "runtime_awaiting_slots"
    assert result.supplement_mode == "incremental"
    assert "补充信息：2026-02-28" in result.orchestration_goal
    assert "追加操作：" in result.effective_goal


def test_merge_goal_runtime_failed_prefers_new_intent() -> None:
    messages = [
        SimpleNamespace(role="user", content="继续"),
    ]
    result = merge_orchestration_goal(
        messages=messages,
        standalone_query="重新查南京天气",
        runtime_context=TurnRuntimeContext(
            last_run_status="failed",
            base_goal="老任务",
            awaiting_slots=["出发日期"],
        ),
    )
    assert result.turn_type == "new_intent"
    assert result.reason == "runtime_failed_or_aborted"
    assert result.orchestration_goal == "重新查南京天气"


def test_merge_goal_completed_keeps_new_intent_for_short_ambiguous_input() -> None:
    messages = [
        SimpleNamespace(role="user", content="继续"),
    ]
    result = merge_orchestration_goal(
        messages=messages,
        standalone_query="继续帮我规划行程",
        runtime_context=TurnRuntimeContext(
            last_run_status="completed",
            base_goal="老任务",
            awaiting_slots=["出发日期"],
        ),
    )
    assert result.turn_type == "new_intent"
    assert result.orchestration_goal == "继续帮我规划行程"


def test_merge_goal_completed_allows_append_requirement_supplement(monkeypatch) -> None:
    class FakeLLM:
        def invoke(self, _prompt: str):
            return SimpleNamespace(
                content=(
                    '{"turn_type":"supplement",'
                    '"base_goal":"",'
                    '"supplement":"把结果发送到 1339148474@qq.com",'
                    '"orchestration_goal":"把结果发送到 1339148474@qq.com",'
                    '"reason":"append_requirement"}'
                )
            )

    monkeypatch.setattr(turn_goal_module, "_build_llm", lambda _sid: FakeLLM())
    messages = [
        SimpleNamespace(role="user", content="把结果发送到 1339148474@qq.com"),
    ]
    result = merge_orchestration_goal(
        messages=messages,
        standalone_query="学习计划 帮我把结果发送到1339148474qqcom",
        runtime_context=TurnRuntimeContext(
            last_run_status="completed",
            base_goal="规划2026-03-01从南京到杭州的行程",
            awaiting_slots=[],
        ),
    )
    assert result.turn_type == "supplement"
    assert result.supplement_mode == "incremental"
    assert result.base_goal == "规划2026-03-01从南京到杭州的行程"
    assert "补充信息：把结果发送到 1339148474@qq.com" in result.orchestration_goal
    assert "追加操作：把结果发送到 1339148474@qq.com" in result.effective_goal


def test_merge_goal_completed_full_replan_by_heuristic(monkeypatch) -> None:
    monkeypatch.setenv("CHAT_SUPPLEMENT_MODE_USE_LLM", "0")
    messages = [
        SimpleNamespace(role="user", content="请重新规划，预算改成 3000，行程改 3 天"),
    ]
    result = merge_orchestration_goal(
        messages=messages,
        standalone_query="请重新规划，预算改成 3000，行程改 3 天",
        runtime_context=TurnRuntimeContext(
            last_run_status="completed",
            base_goal="规划南京到杭州 5 天行程，预算 5000",
            awaiting_slots=[],
        ),
    )
    assert result.turn_type == "supplement"
    assert result.supplement_mode == "full_replan"
    assert "新增约束：" in result.effective_goal
    assert "重新规划完整方案" in result.effective_goal


def test_merge_goal_prefers_latest_user_for_new_intent_goal() -> None:
    messages = [
        SimpleNamespace(role="user", content="把上一轮结果发邮箱"),
    ]
    result = merge_orchestration_goal(
        messages=messages,
        standalone_query="学习计划 帮我把结果发送到邮箱",
        runtime_context=TurnRuntimeContext(
            last_run_status="failed",
            base_goal="旧目标",
            awaiting_slots=[],
        ),
    )
    assert result.turn_type == "new_intent"
    assert result.orchestration_goal == "把上一轮结果发邮箱"


def test_merge_goal_injects_langfuse_session_metadata(monkeypatch) -> None:
    class FakeLLM:
        def __init__(self) -> None:
            self.last_config = None

        def invoke(self, _prompt: str, config=None):
            self.last_config = config
            return SimpleNamespace(
                content='{"turn_type":"new_intent","base_goal":"新目标","supplement":"","orchestration_goal":"新目标","reason":"llm"}'
            )

    fake_llm = FakeLLM()
    monkeypatch.setattr(turn_goal_module, "_build_llm", lambda _sid: fake_llm)
    messages = [
        SimpleNamespace(role="user", content="帮我看下天气"),
    ]
    result = merge_orchestration_goal(
        messages=messages,
        standalone_query="帮我看下天气",
        session_id="sess-abc",
        user_id=19950617,
        runtime_context=TurnRuntimeContext(
            last_run_status="completed",
            base_goal="旧目标",
            awaiting_slots=[],
        ),
    )
    assert result.turn_type == "new_intent"
    assert isinstance(fake_llm.last_config, dict)
    metadata = fake_llm.last_config.get("metadata") or {}
    assert metadata.get("session_id") == "sess-abc"
    assert metadata.get("langfuse_session_id") == "sess-abc"
    assert metadata.get("user_id") == "19950617"
    assert metadata.get("langfuse_user_id") == "19950617"
