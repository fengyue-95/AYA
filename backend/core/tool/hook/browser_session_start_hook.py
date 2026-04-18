"""`browser-session-start` 方法的专用前后置处理。"""
from __future__ import annotations

import html
import re
from typing import Any

from backend.core.tool.hook.base import (
    PostprocessOutcome,
    PreprocessOutcome,
    ToolMethodHookContext,
    ToolMethodHookProcessor,
    build_tool_method_hook_error_result,
)

_HTML_COMMENT_PATTERN = re.compile(r"<!--[\s\S]*?-->", re.IGNORECASE)
_HTML_SCRIPT_STYLE_PATTERN = re.compile(r"<(script|style|noscript)\b[^>]*>[\s\S]*?</\1>", re.IGNORECASE)
_HTML_BLOCK_TAG_PATTERN = re.compile(
    r"</?(?:article|aside|blockquote|br|dd|div|dl|dt|fieldset|figcaption|figure|footer|form|h[1-6]|header|hr|li|main|nav|ol|p|pre|section|table|tbody|td|th|thead|tr|ul)\b[^>]*>",
    re.IGNORECASE,
)
_HTML_TAG_PATTERN = re.compile(r"<[^>]+>")
_MULTI_BLANK_LINES_PATTERN = re.compile(r"\n{3,}")
_MULTI_SPACE_PATTERN = re.compile(r"[ \t]{2,}")


class BrowserSessionStartHookProcessor(ToolMethodHookProcessor):
    """浏览器会话启动方法的钩子实现。

    pre:
    - 校验并标准化 `task` 参数。

    post:
    - 阻塞等待浏览器会话到终态；
    - 将“未完成/失败/停止/超时”统一转换为结构化 hook 失败。
    - 对浏览器返回文本做降噪，尽量去掉 HTML 标签和页面源码噪声后再回灌给 LLM。
    """

    @staticmethod
    def _denoise_browser_text(text: str) -> str:
        """对浏览器结果文本做轻量降噪，避免把 HTML 噪声直接回灌给 LLM。

        降噪策略：
        1. 去掉 HTML 注释、script/style/noscript 内容；
        2. 将常见块级标签替换为换行，保留基本段落结构；
        3. 移除剩余 HTML 标签并做实体解码；
        4. 压缩多余空白行与连续空格，输出更适合 LLM 消化的纯文本。
        """
        normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
        normalized = _HTML_COMMENT_PATTERN.sub(" ", normalized)
        normalized = _HTML_SCRIPT_STYLE_PATTERN.sub(" ", normalized)
        normalized = _HTML_BLOCK_TAG_PATTERN.sub("\n", normalized)
        normalized = _HTML_TAG_PATTERN.sub(" ", normalized)
        normalized = html.unescape(normalized)
        lines = [
            _MULTI_SPACE_PATTERN.sub(" ", line).strip()
            for line in normalized.split("\n")
        ]
        compact = "\n".join(line for line in lines if line)
        return _MULTI_BLANK_LINES_PATTERN.sub("\n\n", compact).strip()

    def _build_denoised_snapshot(self, snapshot: Any, context: ToolMethodHookContext) -> Any:
        """为浏览器终态结果补充干净文本字段，供后续 artifact/LLM 优先使用。"""
        payload = context.coerce_mapping(snapshot)
        if not payload:
            return snapshot

        denoised = dict(payload)
        raw_result = payload.get("result")
        if isinstance(raw_result, str) and raw_result.strip():
            clean_text = self._denoise_browser_text(raw_result)
            if clean_text:
                # 直接覆盖 result，避免后续 JSON 序列化时仍把 HTML 原文带给 LLM。
                denoised["result"] = clean_text
                # 同时显式提供 clean_text，供 artifact 构建优先消费。
                denoised["clean_text"] = clean_text
        return denoised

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
        denoised_snapshot = self._build_denoised_snapshot(snapshot, context)
        payload = context.coerce_mapping(denoised_snapshot)
        status = context.extract_browser_status(payload)
        session_id = context.extract_browser_session_id(payload)
        browser_check = context.build_browser_error_result(payload, status, session_id)
        if browser_check.success:
            return PostprocessOutcome(output=denoised_snapshot)
        return PostprocessOutcome(
            output=denoised_snapshot,
            error=build_tool_method_hook_error_result(
                phase="post",
                method_name=method_name,
                method_args=method_args,
                error_type=browser_check.error_type or "ToolMethodPostprocessError",
                error_message=browser_check.error_message or "tool method postprocess failed",
                base_metadata=browser_check.metadata,
            ),
        )
