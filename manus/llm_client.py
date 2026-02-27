"""Adapters for using existing chat generation as manus step runner.

该模块用于桥接：
- manus 的 StepRunner 协议
- 现有 chat 生成函数 generate_answer_with_tools
"""
from __future__ import annotations

import json
from typing import Any

from manus.contracts import Action, CycleState, ExecutionResult
from manus.tool_output_summarizer import ToolOutputSummarizer


def _normalize_tool_name(name: str | None) -> str:
    """统一工具名格式，降低 '-' / '_' 差异带来的匹配失败。"""
    raw = str(name or "").strip().lower()
    if not raw:
        return ""
    return raw.replace("_", "-")


def _select_tools_for_action(action: Action, tool_specs: list[Any]) -> list[Any]:
    """按 action.tool 选择本步可见工具。

    规则：
    - action.tool 为 llm/空：保持原工具集
    - action.tool 指定具体工具：仅保留匹配名称（大小写不敏感，'-'/'_' 视为等价）
    - 若未匹配到工具：返回空列表，避免模型误用其他工具
    """
    target = _normalize_tool_name(action.tool)
    if not target or target == "llm":
        return list(tool_specs)

    selected: list[Any] = []
    for tool in tool_specs or []:
        tool_name = _normalize_tool_name(getattr(tool, "name", ""))
        if tool_name == target:
            selected.append(tool)
    return selected


def _serialize_tool_output_raw(value: Any) -> str:
    """将工具返回值序列化为原始文本（优先 JSON）。"""
    if value is None:
        return "null"
    if hasattr(value, "model_dump"):
        try:
            value = value.model_dump(exclude_none=True)
        except Exception:
            pass
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)
    except Exception:
        return str(value)


def _invoke_tool_direct(tool: Any, tool_args: dict[str, Any]) -> Any:
    """直接调用单个工具，返回原始结果。"""
    args = dict(tool_args or {})
    if hasattr(tool, "invoke"):
        return tool.invoke(args)
    if callable(tool):
        return tool(**args)
    raise RuntimeError(f"tool is not invokable: {getattr(tool, 'name', 'unknown')}")


def build_chat_step_runner(
    *,
    system_prompt: str,
    user_prompt: str,
    tool_specs: list[Any],
    session_id: str | None = None,
    max_rounds: int = 2,
):
    """构建可注入 manus 的 step runner。

    说明：
    - 复用现有 `generate_answer_with_tools`，避免在 MVP 阶段重复实现工具调用链路
    - 每个 step 会在原始 user_prompt 基础上追加“当前步骤指令”
    """

    summarizer = ToolOutputSummarizer(session_id=session_id)

    def _runner(action: Action, state: CycleState) -> ExecutionResult:
        """单步执行函数：把 Action 转成一次 LLM 调用。"""
        from service.chat.llm_generation import generate_answer_with_tools

        # 当 planner 指定了工具时，把建议工具信息显式喂给模型。
        tool_hint = (
            f"\n建议工具: {action.tool}\n建议入参: {action.tool_args}"
            if action.tool != "llm"
            else ""
        )
        previous_results: list[str] = []
        for step in state.plan.steps:
            if step.step_id == action.step_id:
                continue
            if step.status.value != "done":
                continue
            summary = (state.outputs.get(step.step_id) or step.result_summary or "").strip()
            if not summary:
                continue
            previous_results.append(f"- {step.step_id} | {step.objective}: {summary}")
        history_context = (
            "### 已完成步骤结果（可复用）\n"
            + "\n".join(previous_results[-8:])
            + "\n\n"
            if previous_results
            else ""
        )
        step_prompt = (
            f"{user_prompt}\n\n"
            f"{history_context}"
            "### 当前步骤\n"
            f"{action.instruction}\n"
            f"{tool_hint}\n"
            "如当前步骤需要参数，请优先使用上面“已完成步骤结果”中的具体值，"
            "禁止继续使用占位词（例如“某字段待补充/上一步结果”）。\n"
            "请只输出当前步骤所需结果。"
        )
        selected_tools = _select_tools_for_action(action, tool_specs)
        if _normalize_tool_name(action.tool) not in {"", "llm"}:
            if not selected_tools:
                return ExecutionResult(
                    success=False,
                    error_type="ToolNotFound",
                    error_message=f"tool not found for action.tool={action.tool}",
                )
            try:
                raw = _invoke_tool_direct(selected_tools[0], dict(action.tool_args or {}))
            except Exception as exc:
                return ExecutionResult(
                    success=False,
                    error_type=exc.__class__.__name__,
                    error_message=str(exc),
                )
            content = _serialize_tool_output_raw(raw).strip()
            if not content:
                return ExecutionResult(
                    success=False,
                    error_type="EmptyToolOutput",
                    error_message="tool returned empty content",
                )
            summarized_output, summary_meta = summarizer.summarize_if_needed(
                tool_name=str(getattr(selected_tools[0], "name", action.tool) or action.tool),
                instruction=action.instruction,
                raw_output=content,
            )
            return ExecutionResult(
                success=True,
                output=summarized_output,
                metadata={
                    "raw_tool_output": True,
                    "raw_tool_name": getattr(selected_tools[0], "name", action.tool),
                    **summary_meta,
                },
            )

        output = generate_answer_with_tools(
            system_prompt=system_prompt,
            user_prompt=step_prompt,
            tool_specs=selected_tools,
            session_id=session_id,
            max_rounds=max_rounds,
        )
        content = (output or "").strip()
        if not content:
            # 空输出视为失败，让 evaluator/corrector 接管后续策略。
            return ExecutionResult(
                success=False,
                error_type="EmptyLLMOutput",
                error_message="llm returned empty content",
            )
        return ExecutionResult(success=True, output=content)

    return _runner
