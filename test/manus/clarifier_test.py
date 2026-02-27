from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from manus.clarifier import detect_missing_info_by_llm
from manus.contracts import PlanStep


def _build_plan_steps() -> list[PlanStep]:
    return [
        PlanStep(
            step_id="s1",
            objective="查询南京到杭州高铁",
            completion_criteria="拿到车次和余票信息",
            tool_name="query-tickets",
            tool_args={"from_station": "南京", "to_station": "杭州", "date": "待补充"},
        )
    ]


def test_clarifier_skips_confirmed_slots(monkeypatch) -> None:
    import service.chat.llm_generation as llm_generation

    monkeypatch.setattr(
        llm_generation,
        "generate_answer_with_tools",
        lambda **_: (
            '{"needs_input":true,"reason":"缺失出发日期",'
            '"missing_slots":["出发日期"],'
            '"questions":[{"slot":"出发日期","question":"请提供出发日期","required":true}]}'
        ),
    )
    result = detect_missing_info_by_llm(
        goal="规划南京到杭州行程",
        plan_steps=_build_plan_steps(),
        available_tools=[],
        confirmed_slots=["出发日期"],
    )
    assert result is None


def test_clarifier_retains_unconfirmed_slots(monkeypatch) -> None:
    import service.chat.llm_generation as llm_generation

    monkeypatch.setattr(
        llm_generation,
        "generate_answer_with_tools",
        lambda **_: (
            '{"needs_input":true,"reason":"仍缺信息",'
            '"missing_slots":["出发日期","出发时间"],'
            '"questions":[{"slot":"出发日期","question":"请提供出发日期","required":true},'
            '{"slot":"出发时间","question":"请提供出发时间","required":true}]}'
        ),
    )
    result = detect_missing_info_by_llm(
        goal="规划南京到杭州行程",
        plan_steps=_build_plan_steps(),
        available_tools=[],
        confirmed_slots=["出发日期"],
    )
    assert result is not None
    assert result.needs_input is True
    assert result.missing_slots == ["出发时间"]
    assert len(result.questions) == 1
    assert result.questions[0].slot == "出发时间"


def test_clarifier_skips_confirmed_slot_alias(monkeypatch) -> None:
    import service.chat.llm_generation as llm_generation

    monkeypatch.setattr(
        llm_generation,
        "generate_answer_with_tools",
        lambda **_: (
            '{"needs_input":true,"reason":"缺失发车时间",'
            '"missing_slots":["发车时间"],'
            '"questions":[{"slot":"发车时间","question":"请提供发车时间","required":true}]}'
        ),
    )
    result = detect_missing_info_by_llm(
        goal="规划南京到杭州行程",
        plan_steps=_build_plan_steps(),
        available_tools=[],
        confirmed_slots=["出发时间"],
    )
    assert result is None
