"""`maps_weather` / `maps-weather` 方法的专用前后置处理。"""
from __future__ import annotations

import json
import logging
from typing import Any

from manus.tool.hook.base import (
    PostprocessOutcome,
    PreprocessOutcome,
    ToolMethodHookContext,
    ToolMethodHookProcessor,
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
