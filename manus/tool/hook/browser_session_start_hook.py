"""`browser-session-start` 方法的专用前后置处理。"""
from __future__ import annotations

from typing import Any

from manus.tool.hook.base import (
    PostprocessOutcome,
    PreprocessOutcome,
    ToolMethodHookContext,
    ToolMethodHookProcessor,
    build_tool_method_hook_error_result,
)


class BrowserSessionStartHookProcessor(ToolMethodHookProcessor):
    """浏览器会话启动方法的钩子实现。

    pre:
    - 校验并标准化 `task` 参数。

    post:
    - 阻塞等待浏览器会话到终态；
    - 将“未完成/失败/停止/超时”统一转换为结构化 hook 失败。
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
        task = str(args.get("task") or "").strip()
        if not task:
            return PreprocessOutcome(
                method_args=args,
                error=build_tool_method_hook_error_result(
                    phase="pre",
                    method_name=method_name,
                    method_args=args,
                    error_type="ToolMethodPreprocessError",
                    error_message="browser-session-start requires non-empty task",
                ),
            )
        args["task"] = task
        return PreprocessOutcome(method_args=args)

    def postprocess(
        self,
        *,
        method_name: str,
        method_args: dict[str, Any],
        output: Any,
        context: ToolMethodHookContext,
    ) -> PostprocessOutcome:
        snapshot = context.wait_browser_result_until_terminal(output, context.tool_specs)
        payload = context.coerce_mapping(snapshot)
        status = context.extract_browser_status(payload)
        session_id = context.extract_browser_session_id(payload)
        browser_check = context.build_browser_error_result(payload, status, session_id)
        if browser_check.success:
            return PostprocessOutcome(output=snapshot)
        return PostprocessOutcome(
            output=snapshot,
            error=build_tool_method_hook_error_result(
                phase="post",
                method_name=method_name,
                method_args=method_args,
                error_type=browser_check.error_type or "ToolMethodPostprocessError",
                error_message=browser_check.error_message or "tool method postprocess failed",
                base_metadata=browser_check.metadata,
            ),
        )

