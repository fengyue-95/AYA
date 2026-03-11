"""工具方法钩子的基础契约与通用错误构造。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable

from manus.contracts import ExecutionResult


@dataclass(frozen=True)
class ToolMethodHookContext:
    """方法钩子上下文（通过依赖注入传入能力函数）。"""

    tool_specs: list[Any]
    normalize_tool_name: Callable[[str | None], str]
    wait_browser_result_until_terminal: Callable[[Any, list[Any]], Any]
    coerce_mapping: Callable[[Any], dict[str, Any]]
    extract_browser_status: Callable[[dict[str, Any]], str]
    extract_browser_session_id: Callable[[dict[str, Any]], str]
    build_browser_error_result: Callable[[dict[str, Any], str, str], ExecutionResult]


@dataclass(frozen=True)
class PreprocessOutcome:
    """前置处理输出。error 为空表示可继续调用工具。"""

    method_args: dict[str, Any]
    error: ExecutionResult | None = None


@dataclass(frozen=True)
class PostprocessOutcome:
    """后置处理输出。error 为空表示方法执行成功。"""

    output: Any
    error: ExecutionResult | None = None


class ToolMethodHookProcessor(ABC):
    """方法级钩子抽象基类：定义 pre/post 两个扩展点。"""

    @abstractmethod
    def preprocess(
        self,
        *,
        method_name: str,
        method_args: dict[str, Any],
        context: ToolMethodHookContext,
    ) -> PreprocessOutcome:
        """工具调用前处理：参数校验、默认值填充、参数归一化。"""

    @abstractmethod
    def postprocess(
        self,
        *,
        method_name: str,
        method_args: dict[str, Any],
        output: Any,
        context: ToolMethodHookContext,
    ) -> PostprocessOutcome:
        """工具调用后处理：结果校验、状态收敛、业务失败映射。"""


def build_tool_method_hook_error_result(
    *,
    phase: str,
    method_name: str,
    method_args: dict[str, Any],
    error_type: str,
    error_message: str,
    base_metadata: dict[str, Any] | None = None,
) -> ExecutionResult:
    """构造统一的 hook 失败结果，并附带可回灌 LLM 的反馈字段。"""
    metadata = dict(base_metadata or {})
    metadata["method_hook_feedback"] = {
        "phase": str(phase or "").strip().lower() or "unknown",
        "method_name": str(method_name or "").strip(),
        "method_args": dict(method_args or {}),
        "error_type": str(error_type or "").strip(),
        "message": str(error_message or "").strip(),
    }
    return ExecutionResult(
        success=False,
        error_type=str(error_type or "ToolMethodHookError").strip(),
        error_message=str(error_message or "tool method hook failed").strip(),
        metadata=metadata,
    )

