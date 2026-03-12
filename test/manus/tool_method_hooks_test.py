from __future__ import annotations

import logging
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from manus.contracts import ExecutionResult
from manus.tool_method_hooks import execute_tool_with_method_hooks


def _normalize_tool_name(name: str | None) -> str:
    return str(name or "").strip().lower().replace("_", "-")


def test_maps_weather_hook_logs_input_args(caplog) -> None:
    caplog.set_level(logging.INFO, logger="manus.tool.hook.maps_weather_hook")
    requested_args = {
        "city": "南京",
        "days": 3,
        "include_hourly": True,
    }

    def _invoke_tool(args: dict[str, object]) -> dict[str, object]:
        return {"ok": True, "args": dict(args)}

    output, hook_error = execute_tool_with_method_hooks(
        method_name="maps_weather",
        tool_specs=[],
        requested_tool_args=dict(requested_args),
        normalize_tool_name=_normalize_tool_name,
        invoke_tool=_invoke_tool,
        wait_browser_result_until_terminal=lambda start_output, _rows: start_output,
        coerce_mapping=lambda value: value if isinstance(value, dict) else {},
        extract_browser_status=lambda _payload: "",
        extract_browser_session_id=lambda _payload: "",
        build_browser_error_result=lambda _snapshot, _status, _session_id: ExecutionResult(success=True),
    )

    assert hook_error is None
    assert isinstance(output, dict)
    assert output.get("ok") is True
    assert output.get("args") == requested_args

    combined = "\n".join(record.getMessage() for record in caplog.records)
    assert "MapsWeatherHookProcessor preprocess" in combined
    assert "MapsWeatherHookProcessor postprocess" in combined
    assert '"city"' in combined
    assert '"type": "str"' in combined
    assert '"value": "南京"' in combined


def test_maps_weather_hook_returns_needs_user_input_when_city_missing(caplog) -> None:
    caplog.set_level(logging.INFO, logger="manus.tool.hook.maps_weather_hook")

    output, hook_error = execute_tool_with_method_hooks(
        method_name="maps_weather",
        tool_specs=[],
        requested_tool_args={},
        normalize_tool_name=_normalize_tool_name,
        invoke_tool=lambda _args: {"ok": True},
        wait_browser_result_until_terminal=lambda start_output, _rows: start_output,
        coerce_mapping=lambda value: value if isinstance(value, dict) else {},
        extract_browser_status=lambda _payload: "",
        extract_browser_session_id=lambda _payload: "",
        build_browser_error_result=lambda _snapshot, _status, _session_id: ExecutionResult(success=True),
    )

    assert output is None
    assert hook_error is not None
    assert hook_error.success is False
    assert hook_error.error_type == "NeedsUserInput"
    assert hook_error.error_message == "请告诉我要查询哪个城市的天气。"
    feedback = hook_error.metadata.get("method_hook_feedback")
    assert isinstance(feedback, dict)
    assert feedback.get("interrupt_type") == "needs_user_input"
    assert feedback.get("user_input_required") is True
    assert feedback.get("missing_slots") == ["city"]
    questions = feedback.get("questions")
    assert isinstance(questions, list) and questions
    assert questions[0]["slot"] == "city"
    assert questions[0]["question"] == "请告诉我要查询哪个城市的天气。"
