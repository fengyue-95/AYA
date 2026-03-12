"""Adapters for whitebox manus step execution."""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from manus.contracts import Action, CycleState, ExecutionResult, StepDecision
from manus.needs_user_input import (
    ASK_USER_TOOL_NAME,
    is_ask_user_tool_name,
    normalize_needs_user_input_payload,
)
from manus.tool_method_hooks import (
    build_method_hook_failure_observation,
    execute_tool_with_method_hooks,
)
from manus.tool_output_summarizer import ToolOutputSummarizer
from service.common.langchain_factory import build_default_chat_llm
from service.common.langfuse_integration import build_langchain_invoke_config

_JSON_BLOCK_PATTERN = re.compile(r"\{[\s\S]*\}")


def _normalize_tool_name(name: str | None) -> str:
    """统一工具名格式，降低 '-' / '_' 差异带来的匹配失败。"""
    raw = str(name or "").strip().lower()
    if not raw:
        return ""
    return raw.replace("_", "-")


def _extract_json(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = text.strip("`")
        lines = [line for line in text.splitlines() if line.strip().lower() != "json"]
        text = "\n".join(lines).strip()
    try:
        payload = json.loads(text)
        if isinstance(payload, dict):
            return payload
    except Exception:
        pass
    match = _JSON_BLOCK_PATTERN.search(raw or "")
    if not match:
        return None
    try:
        payload = json.loads(match.group(0))
        return payload if isinstance(payload, dict) else None
    except Exception:
        return None


def _extract_message_content(message: Any) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        chunks: list[str] = []
        for part in content:
            if isinstance(part, dict) and "text" in part:
                chunks.append(str(part["text"]))
            elif isinstance(part, str):
                chunks.append(part)
        return "\n".join(chunks).strip()
    return str(content or "").strip()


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


def _artifact_prompt_view(artifact: Any) -> dict[str, Any]:
    payload = artifact if isinstance(artifact, dict) else {}
    if not payload:
        return {}
    out: dict[str, Any] = {}
    for key in (
        "tool_name",
        "clean_text",
        "screenshot_url",
        "raw_ref",
        "browser_session_id",
        "browser_session_status",
        "assumptions",
        "generated_files",
        "url",
        "step_completion_source",
    ):
        value = payload.get(key)
        if value is None:
            continue
        if isinstance(value, str):
            out[key] = value[:2000]
        elif isinstance(value, list):
            out[key] = value[:3]
        else:
            out[key] = value
    return out


def _collect_completed_step_context(state: CycleState, current_step_id: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for step in state.plan.steps:
        if step.step_id == current_step_id or step.status.value != "done":
            continue
        summary = (state.outputs.get(step.step_id) or step.result_summary or "").strip()
        artifact = _artifact_prompt_view(state.step_artifacts.get(step.step_id))
        if not summary and not artifact:
            continue
        row: dict[str, Any] = {
            "step_id": step.step_id,
            "objective": step.objective,
            "result_summary": summary[:2000],
        }
        if artifact:
            row["artifact"] = artifact
        rows.append(row)
    return rows[-8:]


def _describe_tool_catalog(tool_specs: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for tool in tool_specs or []:
        name = str(getattr(tool, "name", "") or "").strip()
        if not name:
            continue
        row: dict[str, Any] = {
            "name": name,
            "description": str(getattr(tool, "description", "") or "").strip(),
        }
        args_schema = getattr(tool, "args_schema", None)
        schema: dict[str, Any] | None = None
        if isinstance(args_schema, dict):
            schema = args_schema
        elif hasattr(args_schema, "model_json_schema"):
            try:
                candidate = args_schema.model_json_schema()
                if isinstance(candidate, dict):
                    schema = candidate
            except Exception:
                schema = None
        elif hasattr(args_schema, "schema"):
            try:
                candidate = args_schema.schema()
                if isinstance(candidate, dict):
                    schema = candidate
            except Exception:
                schema = None
        if isinstance(schema, dict):
            properties = schema.get("properties")
            if isinstance(properties, dict):
                row["args"] = sorted(str(key) for key in properties.keys())
        rows.append(row)
    return rows


def _build_decision_user_prompt(
    *,
    user_prompt: str,
    action: Action,
    state: CycleState,
    tool_specs: list[Any],
    observations: list[dict[str, Any]] | None = None,
) -> str:
    reusable = _collect_completed_step_context(state, action.step_id)
    prompt = (
        f"### Original User Request\n{user_prompt}\n\n"
        f"### Current Step\n"
        f"- step_id: {action.step_id}\n"
        f"- objective: {action.instruction}\n"
        f"- completion_criteria: {next((step.completion_criteria for step in state.plan.steps if step.step_id == action.step_id), '')}\n"
        f"- execution_mode: {action.execution_mode}\n"
        f"- max_internal_rounds: {action.max_internal_rounds}\n\n"
        "### Reusable Previous Results\n"
        f"{json.dumps(reusable, ensure_ascii=False)}\n\n"
        "### Available Tools\n"
        f"{json.dumps(_describe_tool_catalog(tool_specs), ensure_ascii=False)}\n\n"
    )
    if observations:
        prompt += "### Current Round Observations\n" + json.dumps(observations, ensure_ascii=False) + "\n\n"
    prompt += (
        "You are the local step decision engine.\n"
        "Rules:\n"
        "1. Decide only for the current step; do not plan future steps.\n"
        "2. Never ask the user directly in final_answer.\n"
        f"3. If user input is required, emit a tool_call to `{ASK_USER_TOOL_NAME}` instead.\n"
        "4. If the step can already be completed from prior results, return final_answer.\n"
        "5. Otherwise choose exactly one tool_call.\n"
        "6. If arguments are missing, make minimal conservative assumptions and record them.\n"
        "7. If an observation contains method_hook_feedback:\n"
        "   - when user_input_required=true and can_retry_with_other_tool is not true, prefer ask-user;\n"
        "   - when likely_cause=invalid_method_usage, repair the tool call instead of asking the user.\n"
        "8. Do not emit markdown.\n\n"
        "Return strict JSON using one of these shapes:\n"
        '{"kind":"final_answer","final_answer":"...", "assumptions":["..."]}\n'
        '{"kind":"tool_call","tool_name":"...", "tool_args":{}, "assumptions":["..."]}\n'
    )
    return prompt


def _build_decision_messages(
    *,
    system_prompt: str,
    user_prompt: str,
    action: Action,
    state: CycleState,
    tool_specs: list[Any],
    observations: list[dict[str, Any]] | None = None,
) -> list[Any]:
    """构造白盒决策消息，显式区分 system / user 角色。"""
    user_content = _build_decision_user_prompt(
        user_prompt=user_prompt,
        action=action,
        state=state,
        tool_specs=tool_specs,
        observations=observations,
    )
    system_content = (
        str(system_prompt or "").strip()
        or "You are the local step decision engine. Decide only for the current step."
    )
    return [
        SystemMessage(content=system_content),
        HumanMessage(content=user_content),
    ]


def _parse_step_decision(payload: dict[str, Any] | None) -> StepDecision | None:
    body = payload if isinstance(payload, dict) else {}
    if isinstance(body.get("decision"), dict):
        body = dict(body["decision"])
    kind = str(body.get("kind") or body.get("action") or "").strip().lower()
    assumptions_raw = body.get("assumptions")
    assumptions: list[str] = []
    if isinstance(assumptions_raw, list):
        assumptions = [str(item).strip() for item in assumptions_raw if str(item).strip()]
    elif isinstance(assumptions_raw, str) and assumptions_raw.strip():
        assumptions = [assumptions_raw.strip()]
    if kind == "final_answer":
        final_answer = str(body.get("final_answer") or body.get("result") or "").strip()
        if not final_answer:
            return None
        return StepDecision(kind="final_answer", final_answer=final_answer, assumptions=assumptions)
    if kind == "tool_call":
        tool_name = str(body.get("tool_name") or body.get("tool") or "").strip()
        tool_args = body.get("tool_args")
        if not tool_name or not isinstance(tool_args, dict):
            return None
        return StepDecision(
            kind="tool_call",
            tool_name=tool_name,
            tool_args=dict(tool_args),
            assumptions=assumptions,
        )
    return None


def _decide_step(
    *,
    system_prompt: str,
    user_prompt: str,
    action: Action,
    state: CycleState,
    tool_specs: list[Any],
    session_id: str | None,
    observations: list[dict[str, Any]] | None = None,
    round_index: int = 1,
) -> StepDecision | None:
    llm = build_default_chat_llm(session_id=session_id)
    if llm is None:
        return None
    # 这里是白盒执行的核心：模型只负责产出当前这一步的结构化决策，
    # 不再让它在通用工具循环里自行决定“还要不要继续跑下一轮”。
    messages = _build_decision_messages(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        action=action,
        state=state,
        tool_specs=tool_specs,
        observations=observations,
    )
    invoke_config = build_langchain_invoke_config(
        session_id=session_id,
        extra_metadata={
            "manus_step_id": action.step_id,
            "manus_execution_mode": action.execution_mode,
            "manus_internal_round_index": round_index,
        },
    )
    try:
        if invoke_config is None:
            message = llm.invoke(messages)
        else:
            try:
                message = llm.invoke(messages, config=invoke_config)
            except TypeError:
                message = llm.invoke(messages)
    except Exception:
        return None
    payload = _extract_json(_extract_message_content(message))
    return _parse_step_decision(payload)


def _build_browser_error_result(
    *,
    snapshot: dict[str, Any],
    status: str,
    browser_session_id: str,
) -> ExecutionResult:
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
    return ExecutionResult(success=True)


def _build_tool_artifact(
    *,
    tool_name: str,
    raw_output: Any,
    summarized_output: str,
    assumptions: list[str],
    completion_source: str,
    observations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    normalized_tool = _normalize_tool_name(tool_name)
    payload = _coerce_mapping(raw_output)
    artifact: dict[str, Any] = {
        "tool_name": normalized_tool or str(tool_name or "").strip(),
        "clean_text": summarized_output,
        "assumptions": list(assumptions or []),
        "step_completion_source": completion_source,
    }
    for key in ("url", "raw_ref", "screenshot_url"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            artifact[key] = value.strip()
    clean_text = payload.get("clean_text")
    if isinstance(clean_text, str) and clean_text.strip():
        artifact["clean_text"] = clean_text.strip()[:4000]
    if "browser" in normalized_tool:
        browser_session_id = _extract_browser_session_id(payload)
        browser_status = _extract_browser_status(payload)
        if browser_session_id:
            artifact["browser_session_id"] = browser_session_id
        if browser_status:
            artifact["browser_session_status"] = browser_status
    if observations:
        artifact["observations"] = observations[-3:]
    return artifact


def _build_final_artifact(
    *,
    text: str,
    assumptions: list[str],
    completion_source: str,
    observations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    artifact: dict[str, Any] = {
        "tool_name": "llm",
        "clean_text": str(text or "").strip(),
        "assumptions": list(assumptions or []),
        "step_completion_source": completion_source,
    }
    if observations:
        artifact["observations"] = observations[-3:]
    return artifact


def _build_needs_user_input_artifact(
    *,
    tool_name: str,
    payload: dict[str, Any],
    observations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    artifact: dict[str, Any] = {
        "tool_name": str(tool_name or ASK_USER_TOOL_NAME).strip() or ASK_USER_TOOL_NAME,
        "clean_text": str(payload.get("user_message") or payload.get("reason") or "").strip(),
        "control_signal": "needs_user_input",
        "reason": str(payload.get("reason") or "").strip(),
        "awaiting_slots": list(payload.get("missing_slots") or []),
        "clarification_questions": list(payload.get("questions") or []),
    }
    resume_goal = str(payload.get("resume_goal") or "").strip()
    context_note = str(payload.get("context_note") or "").strip()
    if resume_goal:
        artifact["resume_goal"] = resume_goal
    if context_note:
        artifact["context_note"] = context_note
    if observations:
        artifact["observations"] = observations[-3:]
    return artifact


def _build_needs_user_input_result(
    *,
    tool_name: str,
    payload: dict[str, Any],
    observations: list[dict[str, Any]] | None = None,
) -> ExecutionResult:
    user_message = str(payload.get("user_message") or payload.get("reason") or "").strip()
    return ExecutionResult(
        success=True,
        output=user_message,
        metadata={
            "control_signal": "needs_user_input",
            "needs_user_input_payload": dict(payload),
            "step_completion_source": "ask_user",
            "step_artifact": _build_needs_user_input_artifact(
                tool_name=tool_name,
                payload=payload,
                observations=observations,
            ),
        },
    )


def _execute_named_tool(
    *,
    tool_specs: list[Any],
    requested_tool_name: str,
    requested_tool_args: dict[str, Any],
    instruction: str,
    summarizer: ToolOutputSummarizer,
    completion_source: str,
    assumptions: list[str] | None = None,
    observations: list[dict[str, Any]] | None = None,
) -> ExecutionResult:
    """按工具名执行单次工具调用，并统一封装为 ExecutionResult。

    处理流程：
    - 先在 `tool_specs` 中解析并定位目标工具；
    - 执行工具调用（包含浏览器启动工具的轮询收敛特例）；
    - 将原始输出序列化为文本并做空结果校验；
    - 对长输出做摘要压缩，构建可回灌的 step_artifact；
    - 返回统一成功/失败结构，供上层 evaluator/corrector 使用。
    """
    # 1) 归一化工具名并查找可调用工具实例。
    normalized_name = _normalize_tool_name(requested_tool_name)
    selected_tool = _find_tool_by_normalized_name(tool_specs, normalized_name)
    if selected_tool is None:
        # 工具不存在：直接返回显式错误，避免后续调用空对象。
        return ExecutionResult(
            success=False,
            error_type="ToolNotFound",
            error_message=f"tool not found for requested tool={requested_tool_name}",
        )

    selected_name = _normalize_tool_name(getattr(selected_tool, "name", requested_tool_name))
    raw, hook_error = execute_tool_with_method_hooks(
        method_name=selected_name or requested_tool_name,
        tool_specs=tool_specs,
        requested_tool_args=dict(requested_tool_args or {}),
        normalize_tool_name=_normalize_tool_name,
        invoke_tool=lambda args: _invoke_tool_direct(selected_tool, args),
        wait_browser_result_until_terminal=lambda start_output, rows: _invoke_browser_result_until_terminal(
            start_output=start_output,
            tool_specs=rows,
        ),
        coerce_mapping=_coerce_mapping,
        extract_browser_status=_extract_browser_status,
        extract_browser_session_id=_extract_browser_session_id,
        build_browser_error_result=lambda snapshot, status, browser_session_id: _build_browser_error_result(
            snapshot=snapshot,
            status=status,
            browser_session_id=browser_session_id,
        ),
    )
    if hook_error is not None:
        return hook_error

    raw_payload = _coerce_mapping(raw)
    if is_ask_user_tool_name(selected_name) or str(raw_payload.get("control_signal") or "").strip() == "needs_user_input":
        needs_user_input_payload = normalize_needs_user_input_payload(raw_payload)
        if needs_user_input_payload is None:
            return ExecutionResult(
                success=False,
                error_type="InvalidAskUserPayload",
                error_message="ask-user 缺少有效的 missing_slots 或 questions。",
                metadata={
                    "method_hook_feedback": {
                        "phase": "post",
                        "method_name": selected_name or requested_tool_name,
                        "method_args": dict(requested_tool_args or {}),
                        "error_type": "InvalidAskUserPayload",
                        "message": "ask-user 缺少有效的 missing_slots 或 questions。",
                        "interrupt_type": "retry_tool_call",
                        "user_input_required": False,
                        "can_retry_with_other_tool": False,
                        "likely_cause": "invalid_method_usage",
                        "suggested_fix": (
                            "请补齐 ask-user 的 missing_slots 和 questions，"
                            "不要返回空的追问列表。"
                        ),
                    }
                },
            )
        return _build_needs_user_input_result(
            tool_name=str(getattr(selected_tool, "name", requested_tool_name) or requested_tool_name),
            payload=needs_user_input_payload,
            observations=observations,
        )

    # 4) 将工具原始输出序列化为文本，并做空输出拦截。
    content = _serialize_tool_output_raw(raw).strip()
    if not content:
        return ExecutionResult(
            success=False,
            error_type="EmptyToolOutput",
            error_message="tool returned empty content",
        )

    # 5) 对原始输出做按需摘要，控制上下文长度与后续回灌成本。
    summarized_output, summary_meta = summarizer.summarize_if_needed(
        tool_name=str(getattr(selected_tool, "name", requested_tool_name) or requested_tool_name),
        instruction=instruction,
        raw_output=content,
    )

    # 6) 构建结构化 artifact：
    # - raw_output 保留原始结构，便于后续深度诊断；
    # - clean_text/summary 用于 prompt 回灌与人类可读展示。
    artifact = _build_tool_artifact(
        tool_name=str(getattr(selected_tool, "name", requested_tool_name) or requested_tool_name),
        raw_output=raw,
        summarized_output=summarized_output,
        assumptions=list(assumptions or []),
        completion_source=completion_source,
        observations=observations,
    )

    # 7) 返回标准化成功结果，并携带原始工具名与摘要元数据。
    return ExecutionResult(
        success=True,
        output=summarized_output,
        metadata={
            "raw_tool_output": True,
            "raw_tool_name": getattr(selected_tool, "name", requested_tool_name),
            "step_completion_source": completion_source,
            "step_artifact": artifact,
            **summary_meta,
        },
    )


def _run_bounded_react(
    *,
    system_prompt: str,
    user_prompt: str,
    action: Action,
    state: CycleState,
    tool_specs: list[Any],
    session_id: str | None,
    summarizer: ToolOutputSummarizer,
) -> ExecutionResult:
    """在单个 step 内执行“有界 ReAct”流程。

    行为约束：
    - 最多执行 `action.max_internal_rounds` 轮内部决策；
    - 每轮由模型二选一：`final_answer` 或 `tool_call`；
    - 只把压缩后的 observation 回灌给下一轮，避免上下文无限膨胀；
    - 任一轮出现不可恢复错误（无效决策/工具失败）立即返回失败结果。

    返回语义：
    - 若任意轮拿到 `final_answer`，立即成功返回；
    - 若轮次耗尽仍无 final_answer，返回最后一次工具输出并标记 exhausted。
    """
    # observations: 供后续轮次决策参考的“轻量历史”。
    # 每项仅保留轮次、工具名、摘要和裁剪后的 artifact 视图。
    observations: list[dict[str, Any]] = []
    # last_output/last_artifact: 记录最近一次成功工具调用的结果，
    # 用于“轮次耗尽但未给 final_answer”时构造兜底输出。
    last_output = ""
    last_artifact: dict[str, Any] = {}

    # 内部循环：由代码显式推进，每轮最多一次模型决策 +（可选）一次工具执行。
    for round_index in range(1, action.max_internal_rounds + 1):
        # 第 1 步：让模型基于当前 action + 观测历史做本轮决策。
        # 注意这里只传 observation 摘要，不回灌工具原始长输出。
        decision = _decide_step(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            action=action,
            state=state,
            tool_specs=tool_specs,
            session_id=session_id,
            observations=observations,
            round_index=round_index,
        )

        # 决策解析失败：属于协议层错误，直接失败返回，交由上层 corrector 处理。
        if decision is None:
            return ExecutionResult(
                success=False,
                error_type="InvalidStepDecision",
                error_message="llm failed to emit a valid step decision",
            )

        # 第 2 步（分支 A）：模型已给出最终答案，当前 step 立即完成并返回。
        if decision.kind == "final_answer":
            final_text = decision.final_answer.strip()
            return ExecutionResult(
                success=True,
                output=final_text,
                metadata={
                    "step_completion_source": "bounded_react",
                    "step_artifact": _build_final_artifact(
                        text=final_text,
                        assumptions=decision.assumptions,
                        completion_source="bounded_react",
                        observations=observations,
                    ),
                    "bounded_react_rounds": round_index,
                },
            )

        # 第 2 步（分支 B）：模型要求调用工具，则执行指定工具。
        tool_result = _execute_named_tool(
            tool_specs=tool_specs,
            requested_tool_name=decision.tool_name,
            requested_tool_args=decision.tool_args,
            instruction=action.instruction,
            summarizer=summarizer,
            completion_source="tool_output",
            assumptions=decision.assumptions,
            observations=observations,
        )

        if not tool_result.success:
            hook_observation = build_method_hook_failure_observation(
                tool_result=tool_result,
                round_index=round_index,
                fallback_tool_name=decision.tool_name,
            )
            if hook_observation is not None:
                observations.append(hook_observation)
                continue
            return tool_result
        if str(tool_result.metadata.get("control_signal") or "").strip() == "needs_user_input":
            return tool_result

        # 记录最近一轮工具输出，供后续 observation 与兜底返回使用。
        last_output = str(tool_result.output or "").strip()
        artifact = tool_result.metadata.get("step_artifact")
        if isinstance(artifact, dict):
            last_artifact = dict(artifact)

        # 将本轮工具结果压缩为 observation，作为下一轮模型决策上下文：
        # - summary 截断到 2000 字符，避免 prompt 失控增长；
        # - artifact 通过 _artifact_prompt_view 再裁剪一层，隐藏大字段。
        observations.append(
            {
                "round_index": round_index,
                "tool_name": str(tool_result.metadata.get("raw_tool_name") or decision.tool_name),
                "summary": last_output[:2000],
                "artifact": _artifact_prompt_view(last_artifact),
            }
        )

    # 走到这里说明达到轮次上限，仍未得到 final_answer。
    # 这里返回“最后一次有效工具输出”，并在 metadata 标记 exhausted，便于上层识别。
    exhausted_artifact = dict(last_artifact)
    if last_output and "clean_text" not in exhausted_artifact:
        exhausted_artifact["clean_text"] = last_output
    if observations:
        # 仅保留最近 3 条 observation，避免 artifact 体积持续膨胀。
        exhausted_artifact["observations"] = observations[-3:]
    # 若工具未提供 tool_name，兜底设为 llm，保证 artifact 结构稳定。
    exhausted_artifact.setdefault("tool_name", "llm")
    return ExecutionResult(
        success=True,
        output=last_output or "bounded react exhausted without final answer",
        metadata={
            "bounded_react_exhausted": True,
            "bounded_react_rounds": action.max_internal_rounds,
            "step_artifact": exhausted_artifact,
        },
    )


def build_chat_step_runner(
    *,
    system_prompt: str,
    user_prompt: str,
    tool_specs: list[Any],
    session_id: str | None = None,
    max_rounds: int = 2,
):
    """构建可注入 Manus 编排器的 step runner。

    设计意图：
    - 统一承接 StepExecutor 传入的 Action/CycleState；
    - 在单步内根据 execution_mode 与 tool 配置选择具体执行路径；
    - 无论走哪条路径，最终都返回标准化 ExecutionResult。
    """
    # summarizer 在整个 runner 生命周期内复用，用于压缩工具输出。
    summarizer = ToolOutputSummarizer(session_id=session_id)

    def _runner(action: Action, state: CycleState) -> ExecutionResult:
        # 分支 1：bounded_react 模式，允许在单步内部进行有限轮“思考-调用工具”。
        if action.execution_mode == "bounded_react":
            return _run_bounded_react(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                action=action,
                state=state,
                tool_specs=tool_specs,
                session_id=session_id,
                summarizer=summarizer,
            )

        # 分支 2：direct_tool 或明确指定了非 llm 工具，直接执行工具，不做模型二次决策。
        if _normalize_tool_name(action.tool) not in {"", "llm"} or action.execution_mode == "direct_tool":
            # direct_tool 保留现有“代码直接调工具”的路径，不经过模型二次决定。
            return _execute_named_tool(
                tool_specs=tool_specs,
                requested_tool_name=action.tool,
                requested_tool_args=dict(action.tool_args or {}),
                instruction=action.instruction,
                summarizer=summarizer,
                completion_source="tool_output",
            )

        # 分支 3：默认 decide_once 模式。
        # 在该模式下，模型只做一次决策：要么直接产出 final_answer，要么返回一次 tool_call。
        single_round_action = Action(
            step_id=action.step_id,
            instruction=action.instruction,
            tool=action.tool,
            tool_args=dict(action.tool_args or {}),
            execution_mode=action.execution_mode,
            max_internal_rounds=max(1, min(action.max_internal_rounds, max_rounds)),
            metadata=dict(action.metadata or {}),
        )
        # decide_once 是默认白盒模式：模型只允许做一次二选一决策，
        # 要么直接给 final_answer，要么给出一个 tool_call。
        decision = _decide_step(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            action=single_round_action,
            state=state,
            tool_specs=tool_specs,
            session_id=session_id,
            observations=None,
            round_index=1,
        )
        if decision is None:
            return ExecutionResult(
                success=False,
                error_type="InvalidStepDecision",
                error_message="llm failed to emit a valid step decision",
            )
        if decision.kind == "final_answer":
            final_text = decision.final_answer.strip()
            return ExecutionResult(
                success=True,
                output=final_text,
                metadata={
                    "step_completion_source": "final_answer",
                    "step_artifact": _build_final_artifact(
                        text=final_text,
                        assumptions=decision.assumptions,
                        completion_source="final_answer",
                    ),
                },
            )
        # decide_once 的另一个分支：模型返回 tool_call，则执行该工具并回传结果。
        first_result = _execute_named_tool(
            tool_specs=tool_specs,
            requested_tool_name=decision.tool_name,
            requested_tool_args=decision.tool_args,
            instruction=action.instruction,
            summarizer=summarizer,
            completion_source="tool_output",
            assumptions=decision.assumptions,
        )
        if first_result.success:
            return first_result

        hook_observation = build_method_hook_failure_observation(
            tool_result=first_result,
            round_index=1,
            fallback_tool_name=decision.tool_name,
        )
        if hook_observation is None:
            return first_result

        repair_decision = _decide_step(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            action=single_round_action,
            state=state,
            tool_specs=tool_specs,
            session_id=session_id,
            observations=[hook_observation],
            round_index=2,
        )
        if repair_decision is None:
            return first_result
        if repair_decision.kind == "final_answer":
            repaired = repair_decision.final_answer.strip()
            return ExecutionResult(
                success=True,
                output=repaired,
                metadata={
                    "step_completion_source": "final_answer",
                    "step_artifact": _build_final_artifact(
                        text=repaired,
                        assumptions=repair_decision.assumptions,
                        completion_source="final_answer",
                        observations=[hook_observation],
                    ),
                },
            )
        return _execute_named_tool(
            tool_specs=tool_specs,
            requested_tool_name=repair_decision.tool_name,
            requested_tool_args=repair_decision.tool_args,
            instruction=action.instruction,
            summarizer=summarizer,
            completion_source="tool_output",
            assumptions=repair_decision.assumptions,
            observations=[hook_observation],
        )

    return _runner
