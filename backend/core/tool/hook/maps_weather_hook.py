"""`maps_weather` / `maps-weather` 方法的专用前后置处理。"""
from __future__ import annotations

import json
import logging
from typing import Any

from backend.core.tool.hook.base import (
    PostprocessOutcome,
    PreprocessOutcome,
    ToolMethodHookContext,
    ToolMethodHookProcessor,
    build_tool_method_hook_error_result,
    build_tool_method_needs_user_input_error_result,
)


logger = logging.getLogger(__name__)


def _build_args_debug_payload(method_args: dict[str, Any]) -> dict[str, Any]:
    """构造可读性更高的入参调试快照。"""
    args = dict(method_args or {})
    typed_args: dict[str, dict[str, Any]] = {}
    for key, value in args.items():
        typed_args[str(key)] = {
            "type": type(value).__name__,
            "value": value,
        }
    return {
        "arg_count": len(args),
        "arg_keys": sorted(str(key) for key in args.keys()),
        "args": typed_args,
    }


def _log_method_args(*, stage: str, method_name: str, method_args: dict[str, Any]) -> None:
    """详细打印方法入参（包含键、类型和值）。"""
    payload = _build_args_debug_payload(method_args)
    logger.info(
        "MapsWeatherHookProcessor %s method=%s input_args=%s",
        stage,
        method_name,
        json.dumps(payload, ensure_ascii=False, default=str),
    )


class MapsWeatherHookProcessor(ToolMethodHookProcessor):
    """天气方法钩子实现：仅做入参详细日志与透传。

    pre:
    - 详细打印传入参数（键、类型、值）。

    post:
    - 再次打印传入参数，便于关联执行前后日志；
    - 透传工具输出，不做业务拦截。
    """

    def preprocess(
        self,
        *,
        method_name: str,
        method_args: dict[str, Any],
        context: ToolMethodHookContext,
    ) -> PreprocessOutcome:
        _ = context
        args = dict(method_args or {})
        _log_method_args(stage="preprocess", method_name=method_name, method_args=args)
        raw_city = args.get("city")
        if raw_city is None or not str(raw_city).strip():
            return PreprocessOutcome(
                method_args=args,
                error=build_tool_method_needs_user_input_error_result(
                    phase="pre",
                    method_name=method_name,
                    method_args=args,
                    reason="查询天气前缺少城市信息。",
                    missing_slots=["city"],
                    questions=[
                        {
                            "slot": "city",
                            "question": "请告诉我要查询哪个城市的天气。",
                            "required": True,
                        }
                    ],
                    can_retry_with_other_tool=False,
                ),
            )
        if isinstance(raw_city, (dict, list, tuple, set)):
            return PreprocessOutcome(
                method_args=args,
                error=build_tool_method_hook_error_result(
                    phase="pre",
                    method_name=method_name,
                    method_args=args,
                    error_type="InvalidToolArguments",
                    error_message="maps_weather.city 必须是城市名称字符串或 adcode。",
                    interrupt_payload={
                        "interrupt_type": "retry_tool_call",
                        "user_input_required": False,
                        "can_retry_with_other_tool": False,
                        "likely_cause": "invalid_method_usage",
                        "suggested_fix": "请把 city 改成字符串城市名或 adcode，然后重试当前工具。",
                    },
                ),
            )
        args["city"] = str(raw_city).strip()
        return PreprocessOutcome(method_args=args)

    def postprocess(
        self,
        *,
        method_name: str,
        method_args: dict[str, Any],
        output: Any,
        context: ToolMethodHookContext,
    ) -> PostprocessOutcome:
        _ = context
        _log_method_args(
            stage="postprocess",
            method_name=method_name,
            method_args=dict(method_args or {}),
        )
        return PostprocessOutcome(output=output)
