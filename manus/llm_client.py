"""Adapters for using existing chat generation as manus step runner.

该模块用于桥接：
- manus 的 StepRunner 协议
- 现有 chat 生成函数 generate_answer_with_tools
"""
from __future__ import annotations

from typing import Any

from manus.contracts import Action, CycleState, ExecutionResult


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

    def _runner(action: Action, _: CycleState) -> ExecutionResult:
        """单步执行函数：把 Action 转成一次 LLM 调用。"""
        from service.chat.llm_generation import generate_answer_with_tools

        # 当 planner 指定了工具时，把建议工具信息显式喂给模型。
        tool_hint = (
            f"\n建议工具: {action.tool}\n建议入参: {action.tool_args}"
            if action.tool != "llm"
            else ""
        )
        step_prompt = (
            f"{user_prompt}\n\n"
            "### 当前步骤\n"
            f"{action.instruction}\n"
            f"{tool_hint}\n"
            "请只输出当前步骤所需结果。"
        )
        output = generate_answer_with_tools(
            system_prompt=system_prompt,
            user_prompt=step_prompt,
            tool_specs=tool_specs,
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
