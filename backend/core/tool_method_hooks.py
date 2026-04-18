"""工具方法前后置处理统一入口。

模块职责：
1. 提供统一执行流程：preprocess -> invoke -> postprocess；
2. 管理“方法名 -> 处理器子类”的注册与分发；
3. 将 hook 失败转换为结构化 observation，供 LLM 修复轮使用。

实现分层：
- 抽象基类与通用类型在 `core/tool/hook/base.py`；
- 方法专用实现放在 `core/tool/hook/` 下（例如 browser_session_start_hook.py）。
"""
from __future__ import annotations

from typing import Any, Callable

from backend.core.contracts import ExecutionResult
from backend.core.tool.hook.base import (
    PostprocessOutcome,
    PreprocessOutcome,
    ToolMethodHookContext,
    ToolMethodHookProcessor,
    build_tool_method_hook_error_result,
)
from backend.core.tool.hook.browser_session_start_hook import BrowserSessionStartHookProcessor
from backend.core.tool.hook.maps_weather_hook import MapsWeatherHookProcessor


class DefaultToolMethodHookProcessor(ToolMethodHookProcessor):
    """默认处理器：未注册方法走透传，不做额外业务处理。"""

    def preprocess(
        self,
        *,
        method_name: str,
        method_args: dict[str, Any],
        context: ToolMethodHookContext,
    ) -> PreprocessOutcome:
        _ = (method_name, context)
        return PreprocessOutcome(method_args=dict(method_args or {}))

    def postprocess(
        self,
        *,
        method_name: str,
        method_args: dict[str, Any],
        output: Any,
        context: ToolMethodHookContext,
    ) -> PostprocessOutcome:
        _ = (method_name, method_args, context)
        return PostprocessOutcome(output=output)


_DEFAULT_PROCESSOR = DefaultToolMethodHookProcessor()
# 方法名 -> 处理器映射表。
# 新增方法专用逻辑时，只需要新增子类并在此注册，不需要改 llm_client。
_MAPS_WEATHER_PROCESSOR = MapsWeatherHookProcessor()
_METHOD_HOOK_PROCESSORS: dict[str, ToolMethodHookProcessor] = {
    "browser-session-start": BrowserSessionStartHookProcessor(),
    "maps-weather": _MAPS_WEATHER_PROCESSOR,
    "maps_weather": _MAPS_WEATHER_PROCESSOR,
}


def _resolve_method_hook_processor(
    *,
    method_name: str,
    context: ToolMethodHookContext,
) -> ToolMethodHookProcessor:
    """根据标准化方法名获取处理器，未命中则返回默认处理器。"""
    normalized = context.normalize_tool_name(method_name)
    if not normalized:
        return _DEFAULT_PROCESSOR
    return _METHOD_HOOK_PROCESSORS.get(normalized, _DEFAULT_PROCESSOR)


def execute_tool_with_method_hooks(
    *,
    method_name: str,
    tool_specs: list[Any],
    requested_tool_args: dict[str, Any],
    normalize_tool_name: Callable[[str | None], str],
    invoke_tool: Callable[[dict[str, Any]], Any],
    wait_browser_result_until_terminal: Callable[[Any, list[Any]], Any],
    coerce_mapping: Callable[[Any], dict[str, Any]],
    extract_browser_status: Callable[[dict[str, Any]], str],
    extract_browser_session_id: Callable[[dict[str, Any]], str],
    build_browser_error_result: Callable[[dict[str, Any], str, str], ExecutionResult],
) -> tuple[Any, ExecutionResult | None]:
    """统一执行入口：前置 -> 调用 -> 后置。

    返回约定：
    - 成功：`(output, None)`
    - 失败：`(None, ExecutionResult)`，并包含可回灌的 method_hook_feedback。
    """
    context = ToolMethodHookContext(
        tool_specs=list(tool_specs or []),
        normalize_tool_name=normalize_tool_name,
        wait_browser_result_until_terminal=wait_browser_result_until_terminal,
        coerce_mapping=coerce_mapping,
        extract_browser_status=extract_browser_status,
        extract_browser_session_id=extract_browser_session_id,
        build_browser_error_result=build_browser_error_result,
    )
    normalized_name = context.normalize_tool_name(method_name) or str(method_name or "").strip()
    processor = _resolve_method_hook_processor(method_name=normalized_name, context=context)

    try:
        preprocess = processor.preprocess(
            method_name=normalized_name,
            method_args=dict(requested_tool_args or {}),
            context=context,
        )
    except Exception as exc:
        return None, build_tool_method_hook_error_result(
            phase="pre",
            method_name=normalized_name,
            method_args=dict(requested_tool_args or {}),
            error_type="ToolMethodPreprocessError",
            error_message=str(exc) or "tool method preprocess raised",
            base_metadata={"hook_exception_type": exc.__class__.__name__},
        )
    if preprocess.error is not None:
        return None, preprocess.error

    try:
        output = invoke_tool(dict(preprocess.method_args or {}))
    except Exception as exc:
        return None, build_tool_method_hook_error_result(
            phase="invoke",
            method_name=normalized_name,
            method_args=dict(preprocess.method_args or {}),
            error_type=exc.__class__.__name__ or "ToolInvokeError",
            error_message=str(exc) or "tool invocation raised",
        )

    try:
        postprocess = processor.postprocess(
            method_name=normalized_name,
            method_args=dict(preprocess.method_args or {}),
            output=output,
            context=context,
        )
    except Exception as exc:
        return None, build_tool_method_hook_error_result(
            phase="post",
            method_name=normalized_name,
            method_args=dict(preprocess.method_args or {}),
            error_type="ToolMethodPostprocessError",
            error_message=str(exc) or "tool method postprocess raised",
            base_metadata={"hook_exception_type": exc.__class__.__name__},
        )
    if postprocess.error is not None:
        return None, postprocess.error
    return postprocess.output, None


def build_method_hook_failure_observation(
    *,
    tool_result: ExecutionResult,
    round_index: int,
    fallback_tool_name: str,
) -> dict[str, Any] | None:
    """将 hook 失败结果转换为 observation（用于下一轮 LLM 决策）。"""
    if tool_result.success:
        return None
    feedback = tool_result.metadata.get("method_hook_feedback")
    if not isinstance(feedback, dict):
        return None
    method_name = str(feedback.get("method_name") or fallback_tool_name or "").strip()
    if not method_name:
        return None
    summary = str(tool_result.error_message or feedback.get("message") or "").strip()
    if not summary:
        summary = "tool method hook failed"
    return {
        "round_index": round_index,
        "tool_name": method_name,
        "summary": summary[:2000],
        "method_hook_feedback": dict(feedback),
    }
