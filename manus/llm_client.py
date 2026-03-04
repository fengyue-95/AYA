"""Adapters for using existing chat generation as manus step runner.

该模块用于桥接：
- manus 的 StepRunner 协议
- 现有 chat 生成函数 generate_answer_with_tools
"""
from __future__ import annotations

import json
import os
import time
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


def _coerce_mapping(value: Any) -> dict[str, Any]:
    """尽力把工具输出归一化为 dict，便于读取关键字段。"""
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        try:
            dumped = value.model_dump(exclude_none=True)
            if isinstance(dumped, dict):
                return dumped
        except Exception:
            pass
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except Exception:
            return {}
        if isinstance(parsed, dict):
            return parsed
    return {}


def _extract_browser_session_id(payload: dict[str, Any]) -> str:
    """从 browser HITL 输出中提取 session_id。"""
    direct = str(payload.get("session_id") or "").strip()
    if direct:
        return direct
    session = payload.get("session")
    if isinstance(session, dict):
        nested = str(session.get("session_id") or "").strip()
        if nested:
            return nested
    return ""


def _extract_browser_status(payload: dict[str, Any]) -> str:
    """从 browser HITL 输出中提取 status。"""
    direct = str(payload.get("status") or "").strip().lower()
    if direct:
        return direct
    session = payload.get("session")
    if isinstance(session, dict):
        nested = str(session.get("status") or "").strip().lower()
        if nested:
            return nested
    return ""


def _find_tool_by_normalized_name(tool_specs: list[Any], normalized_name: str) -> Any | None:
    for tool in tool_specs or []:
        if _normalize_tool_name(getattr(tool, "name", "")) == normalized_name:
            return tool
    return None


def _env_float(name: str, default: float) -> float:
    raw = str(os.getenv(name, "") or "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _invoke_browser_result_until_terminal(
    *,
    start_output: Any,
    tool_specs: list[Any],
) -> Any:
    """针对 browser_session_start，阻塞等待会话终态再返回。"""
    wait_on_start = os.getenv("BROWSER_HITL_WAIT_RESULT_ON_START", "1").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if not wait_on_start:
        return start_output

    start_payload = _coerce_mapping(start_output)
    session_id = _extract_browser_session_id(start_payload)
    if not session_id:
        return start_output

    terminal_statuses = {"done", "failed", "stopped"}
    initial_status = _extract_browser_status(start_payload)
    if initial_status in terminal_statuses:
        return start_output

    result_tool = _find_tool_by_normalized_name(tool_specs, "browser-session-result")
    status_tool = _find_tool_by_normalized_name(tool_specs, "browser-session-status")
    poll_tool = result_tool or status_tool
    if poll_tool is None:
        return start_output

    # timeout<=0 表示无限等待，直到会话进入终态。
    timeout_s = _env_float("BROWSER_HITL_RESULT_TIMEOUT_SECONDS", 60.0)
    interval_s = max(0.2, _env_float("BROWSER_HITL_RESULT_POLL_INTERVAL_SECONDS", 0.5))
    start_ts = time.monotonic()
    deadline = None if timeout_s <= 0 else start_ts + max(5.0, timeout_s)

    latest_output: Any = start_output
    while True:
        if deadline is not None and time.monotonic() >= deadline:
            break
        time.sleep(interval_s)
        latest_output = _invoke_tool_direct(poll_tool, {"session_id": session_id})
        latest_payload = _coerce_mapping(latest_output)
        latest_status = _extract_browser_status(latest_payload)
        if latest_status in terminal_statuses:
            return latest_output

    # 超时后返回最近一次快照，并附带等待信息供上层生成明确错误提示。
    waited_s = max(0.0, time.monotonic() - start_ts)
    latest_payload = _coerce_mapping(latest_output)
    if latest_payload:
        payload = dict(latest_payload)
        payload["_browser_wait_timeout"] = True
        payload["_browser_waited_seconds"] = round(waited_s, 2)
        payload["_browser_timeout_seconds"] = timeout_s
        return payload
    return latest_output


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
            "关于未来的操作，严禁使用已有知识回答，必须使用工具"
            "如当前步骤需要参数，请优先使用上面“已完成步骤结果”中的具体值，"
            "禁止继续使用占位词（例如“某字段待补充/上一步结果”）。\n"
            "严禁向用户反问、索要补充信息或输出问卷式内容。\n"
            "若参数缺失，请基于上下文做最小保守假设并继续执行，并在结果中标注“假设条件”。\n"
            "输出中不要包含“请告诉我/请提供/请补充/请确认/请问”等表述。\n"
            "若需要启动常驻服务（例如 python -m http.server / npm run dev），"
            "请使用 bash_background；bash_exec 仅用于短命令。\n"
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
                selected_tool = selected_tools[0]
                raw = _invoke_tool_direct(selected_tool, dict(action.tool_args or {}))
                selected_name = _normalize_tool_name(getattr(selected_tool, "name", action.tool))
                if selected_name == "browser-session-start":
                    raw = _invoke_browser_result_until_terminal(
                        start_output=raw,
                        tool_specs=tool_specs,
                    )
            except Exception as exc:
                return ExecutionResult(
                    success=False,
                    error_type=exc.__class__.__name__,
                    error_message=str(exc),
                )
            if selected_name == "browser-session-start":
                snapshot = _coerce_mapping(raw)
                status = _extract_browser_status(snapshot)
                browser_session_id = _extract_browser_session_id(snapshot)
                if status not in {"done", "failed", "stopped"}:
                    wait_timed_out = bool(snapshot.get("_browser_wait_timeout"))
                    waited_s = snapshot.get("_browser_waited_seconds")
                    timeout_s = snapshot.get("_browser_timeout_seconds")
                    timeout_hint = (
                        f", waited={waited_s}s, timeout={timeout_s}s"
                        if wait_timed_out
                        else ""
                    )
                    return ExecutionResult(
                        success=False,
                        error_type="BrowserSessionTimeout" if wait_timed_out else "BrowserSessionNotCompleted",
                        error_message=(
                            f"browser session is not completed yet: status={status or 'unknown'}"
                            + (f", session_id={browser_session_id}" if browser_session_id else "")
                            + timeout_hint
                        ),
                        metadata={
                            "browser_session_id": browser_session_id,
                            "browser_session_status": status or "unknown",
                            "browser_wait_timed_out": wait_timed_out,
                            "browser_waited_seconds": waited_s,
                            "browser_timeout_seconds": timeout_s,
                        },
                    )
                if status in {"failed", "stopped"}:
                    error_detail = str(snapshot.get("error") or "").strip()
                    return ExecutionResult(
                        success=False,
                        error_type="BrowserSessionFailed" if status == "failed" else "BrowserSessionStopped",
                        error_message=(
                            error_detail
                            or f"browser session ended with status={status}"
                            + (f", session_id={browser_session_id}" if browser_session_id else "")
                        ),
                        metadata={
                            "browser_session_id": browser_session_id,
                            "browser_session_status": status,
                        },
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
