from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.service.chat.store.runtime_state import SessionRuntimeState, apply_user_supplement_to_awaiting_slots


def test_apply_user_supplement_matches_only_target_slot() -> None:
    state = SessionRuntimeState(
        conversation_mode="needs_user_input",
        last_run_status="needs_user_input",
        awaiting_slots=["出发日期", "所在城市"],
    )
    apply_user_supplement_to_awaiting_slots(state, "明天")
    assert state.resolved_slots.get("出发日期") == "明天"
    assert state.awaiting_slots == ["所在城市"]

    apply_user_supplement_to_awaiting_slots(state, "南京")
    assert state.resolved_slots.get("所在城市") == "南京"
    assert state.awaiting_slots == []


def test_runtime_state_normalize_dedupes_slot_aliases() -> None:
    state = SessionRuntimeState(
        awaiting_slots=["发车时间", "出发时间", "出发时段"],
        asked_slots=["发车时间", "出发时间"],
        resolved_slots={"发车时间": "明天下午三点", "出发时间": "明天下午三点"},
    )
    state.normalize()
    assert state.awaiting_slots == ["出发时间"]
    assert state.asked_slots == ["出发时间"]
    assert list(state.resolved_slots.keys()) == ["出发时间"]
