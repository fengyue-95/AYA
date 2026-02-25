from __future__ import annotations

import pathlib
import sys
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import service.chat.turn_goal as turn_goal_module
from service.chat.turn_goal import merge_orchestration_goal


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
    )
    assert result.turn_type == "supplement"
    assert "帮我规划从南京出发到杭州的行程" in result.base_goal
    assert "补充信息：确认" in result.orchestration_goal
