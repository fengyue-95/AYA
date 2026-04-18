from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.service.chat.chat import _compute_next_turn_goal_base
from backend.service.chat.turn_goal import TurnGoalResult


def _goal(
    *,
    turn_type: str = "supplement",
    base_goal: str = "base",
    orchestration_goal: str = "base\n补充信息：A",
    effective_goal: str = "effective",
    supplement_mode: str = "incremental",
) -> TurnGoalResult:
    return TurnGoalResult(
        turn_type=turn_type,
        orchestration_goal=orchestration_goal,
        base_goal=base_goal,
        supplement="A",
        reason="test",
        supplement_mode=supplement_mode,
        effective_goal=effective_goal,
        mode_reason="test",
    )


def test_incremental_supplement_completed_keeps_accumulated_goal() -> None:
    turn_goal = _goal()
    next_base = _compute_next_turn_goal_base(
        turn_goal=turn_goal,
        manus_plan_payload={"status": "completed"},
        assistant_reply="ok",
    )
    assert next_base == "base\n补充信息：A"


def test_incremental_supplement_failed_keeps_original_base_goal() -> None:
    turn_goal = _goal()
    next_base = _compute_next_turn_goal_base(
        turn_goal=turn_goal,
        manus_plan_payload={"status": "failed"},
        assistant_reply="",
    )
    assert next_base == "base"


def test_full_replan_uses_new_goal() -> None:
    turn_goal = _goal(
        supplement_mode="full_replan",
        orchestration_goal="new full goal",
        effective_goal="new full goal effective",
    )
    next_base = _compute_next_turn_goal_base(
        turn_goal=turn_goal,
        manus_plan_payload={"status": "completed"},
        assistant_reply="ok",
    )
    assert next_base == "new full goal"


def test_new_intent_stays_on_base_goal() -> None:
    turn_goal = _goal(turn_type="new_intent", base_goal="intent goal", orchestration_goal="intent goal")
    next_base = _compute_next_turn_goal_base(
        turn_goal=turn_goal,
        manus_plan_payload={"status": "completed"},
        assistant_reply="ok",
    )
    assert next_base == "intent goal"
