from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from service.task_steps.query_service import _build_plan_payload
from service.task_steps.sync_service import _normalize_steps


def test_normalize_steps_keeps_calls_and_retry_fields() -> None:
    raw_steps = {
        "s1": {
            "step_id": "s1",
            "objective": "step one",
            "status": "done",
            "completion_criteria": "done",
            "result_summary": "ok",
            "retry_count": 2,
            "fallback_count": 1,
            "last_error": "none",
            "calls": {
                "c2": {
                    "call_id": "c2",
                    "round_index": 2,
                    "method": "tool.call",
                    "tool_name": "file_write",
                    "request": {"path": "a.txt"},
                    "response": {"ok": True},
                },
                "c1": {
                    "call_id": "c1",
                    "round_index": 1,
                    "method": "tool.call",
                    "tool_name": "file_read",
                    "request": {"path": "b.txt"},
                    "response": {"content": "x"},
                },
            },
        }
    }

    rows = _normalize_steps(raw_steps)

    assert len(rows) == 1
    step = rows[0]
    assert step["retry_count"] == 2
    assert step["fallback_count"] == 1
    assert step["last_error"] == "none"
    assert [item["call_id"] for item in step["calls"]] == ["c1", "c2"]


def test_build_plan_payload_includes_call_details() -> None:
    rows = [
        {
            "step_id": "s1",
            "objective": "step one",
            "completion_criteria": "done",
            "task_status": "done",
            "result_summary": "ok",
            "retry_count": 1,
            "fallback_count": 0,
            "last_error": "",
            "run_status": "paused",
            "calls": [
                {
                    "call_id": "c1",
                    "round_index": 1,
                    "method": "tool.call",
                    "tool_name": "file_write",
                    "request": {"path": "a.txt"},
                    "response": {"ok": True},
                }
            ],
        }
    ]

    payload = _build_plan_payload(
        task_id="task-1",
        run_status="paused",
        rows=rows,
        base_goal="goal",
        root_task_id="root-1",
        parent_task_id="parent-1",
        attempt_no=2,
        is_resumable=True,
    )

    assert payload is not None
    assert payload["status"] == "paused"
    assert payload["can_continue"] is True
    assert payload["resume_from_task_id"] == "parent-1"
    assert payload["attempt_no"] == 2
    assert payload["steps"][0]["retry_count"] == 1
    assert payload["steps"][0]["calls"][0]["call_id"] == "c1"
    assert payload["steps"][0]["calls"][0]["tool_name"] == "file_write"
