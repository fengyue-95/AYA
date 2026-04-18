"""会话回合目标合并（新意图 / 补充信息）。"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Sequence

from backend.service.common.langchain_factory import build_default_chat_llm
from backend.service.common.langfuse_integration import build_langchain_invoke_config

_JSON_BLOCK_PATTERN = re.compile(r"\{[\s\S]*\}")
_DATE_PATTERN = re.compile(r"\b\d{4}[-/]\d{1,2}[-/]\d{1,2}\b")
_TIME_PATTERN = re.compile(r"(上午|下午|晚上|中午|\d{1,2}\s*点|:\d{2})")


@dataclass(frozen=True)
class TurnGoalResult:
    """回合目标合并结果。"""

    turn_type: str
    orchestration_goal: str
    base_goal: str
    supplement: str
    reason: str
    supplement_mode: str = "none"
    effective_goal: str = ""
    mode_reason: str = ""


@dataclass(frozen=True)
class TurnRuntimeContext:
    """回合判定所需的会话运行态上下文。"""

    last_run_status: str = ""
    base_goal: str = ""
    awaiting_slots: list[str] | None = None


def _normalize_message_rows(messages: Sequence[Any], max_items: int = 10) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for msg in list(messages or [])[-max_items:]:
        role = str(getattr(msg, "role", "") or "").strip().lower()
        content = str(getattr(msg, "content", "") or "").strip()
        if not role or not content:
            continue
        rows.append({"role": role, "content": content[:600]})
    return rows


def _extract_latest_user(messages: Sequence[Any]) -> str:
    for msg in reversed(list(messages or [])):
        role = str(getattr(msg, "role", "") or "").strip().lower()
        if role == "user":
            return str(getattr(msg, "content", "") or "").strip()
    return ""


def _extract_base_goal_fallback(messages: Sequence[Any], latest_user: str) -> str:
    # 从倒序用户消息里找“最近一条非补充型任务句”作为基座目标。
    user_rows: list[str] = []
    for msg in messages:
        role = str(getattr(msg, "role", "") or "").strip().lower()
        content = str(getattr(msg, "content", "") or "").strip()
        if role != "user" or not content:
            continue
        user_rows.append(content)
    if not user_rows:
        return latest_user
    if len(user_rows) == 1:
        return user_rows[0]
    for text in reversed(user_rows[:-1]):
        if len(text) >= 8 and not _looks_like_supplement(text):
            return text
    for text in user_rows[:-1]:
        if len(text) >= 8:
            return text
    return user_rows[0]


def _looks_like_supplement(latest_user: str) -> bool:
    text = (latest_user or "").strip()
    if not text:
        return False
    yes_no_tokens = {"确认", "是", "是的", "对", "没错", "可以", "行", "好的", "ok", "yes"}
    if text.lower() in yes_no_tokens:
        return True
    if len(text) <= 8:
        return True
    # 简单特征：日期/城市/数值类补充短句。
    lowered = text.lower()
    supplement_tokens = ("今天", "明天", "后天", "本周", "下周", "号", "月", "市", "省", "人", "预算")
    if any(token in text for token in supplement_tokens) or lowered.isdigit():
        return True
    if _DATE_PATTERN.search(text) is not None:
        return True
    if _TIME_PATTERN.search(text) is not None and len(text) <= 40:
        return True
    return False


def _looks_like_append_requirement(text: str) -> bool:
    """判断是否是“对已完成任务追加要求”的表达。"""
    normalized = str(text or "").strip()
    if not normalized:
        return False
    tokens = (
        "另外",
        "再",
        "补充",
        "追加",
        "顺便",
        "并且",
        "同时",
        "再加",
        "加上",
        "把结果",
        "发送到",
        "邮箱",
        "邮件",
    )
    return any(token in normalized for token in tokens)


def _looks_like_full_replan(text: str) -> bool:
    """判断是否包含“整体重排/重做”语义。"""
    normalized = str(text or "").strip()
    if not normalized:
        return False
    tokens = (
        "重新规划",
        "重新安排",
        "重排",
        "重做",
        "按新的",
        "全量",
        "整体",
        "全部重来",
        "推翻",
        "改成",
        "重算",
        "重来",
    )
    return any(token in normalized for token in tokens)


def _heuristic_supplement_mode(latest_user: str) -> tuple[str, str]:
    """规则兜底的补充模式判定。"""
    text = str(latest_user or "").strip()
    if not text:
        return "unclear", "empty_input"
    if _looks_like_full_replan(text):
        return "full_replan", "heuristic_full_replan_token"
    if _looks_like_append_requirement(text):
        return "incremental", "heuristic_append_requirement_token"
    if _looks_like_supplement(text):
        return "incremental", "heuristic_short_or_slot_fill"
    return "unclear", "heuristic_unclear"


def _decide_supplement_mode_with_llm(
    *,
    latest_user: str,
    base_goal: str,
    session_id: str | None,
    user_id: str | int | None = None,
) -> tuple[str, str]:
    """使用 LLM 判定 supplement 的二级模式。"""
    use_llm = os.getenv("CHAT_SUPPLEMENT_MODE_USE_LLM", "1").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if not use_llm:
        return _heuristic_supplement_mode(latest_user)

    llm = _build_llm(session_id)
    if llm is None:
        return _heuristic_supplement_mode(latest_user)

    prompt = (
        "你是多轮对话补充模式判定器。请判断用户输入是“增量指令”还是“全量重排”。\n"
        "输出严格 JSON，不要 markdown，不要解释。\n"
        "定义：\n"
        "1) incremental: 只在原任务基础上追加操作，不重做全套规划。\n"
        "2) full_replan: 需要按新约束重做整套规划。\n"
        "JSON格式：\n"
        "{\n"
        '  "supplement_mode":"incremental|full_replan|unclear",\n'
        '  "reason":"简短原因"\n'
        "}\n"
        f"原任务目标: {base_goal}\n"
        f"用户本轮输入: {latest_user}"
    )
    try:
        response = _invoke_llm_with_session_config(llm, prompt, session_id, user_id=user_id)
        payload = _extract_json(str(getattr(response, "content", "") or ""))
    except Exception:
        payload = None

    if not isinstance(payload, dict):
        return _heuristic_supplement_mode(latest_user)

    mode = str(payload.get("supplement_mode") or "").strip().lower()
    reason = str(payload.get("reason") or "").strip()
    if mode not in {"incremental", "full_replan", "unclear"}:
        return _heuristic_supplement_mode(latest_user)
    return mode, (reason or "llm")


def _build_effective_goal(
    *,
    turn_type: str,
    orchestration_goal: str,
    base_goal: str,
    supplement: str,
    supplement_mode: str,
) -> str:
    """构建真正送入编排器的目标文本。"""
    if turn_type != "supplement":
        return (orchestration_goal or "").strip()

    base = str(base_goal or "").strip()
    sup = str(supplement or "").strip()
    merged = str(orchestration_goal or "").strip()
    if supplement_mode == "full_replan":
        if base and sup:
            return (
                f"{base}\n"
                f"新增约束：{sup}\n"
                "请基于新增约束重新规划完整方案并输出最终结果。"
            ).strip()
        return (merged or base or sup).strip()
    if supplement_mode == "incremental":
        if base and sup:
            return (
                f"{base}\n"
                f"追加操作：{sup}\n"
                "请在不重排整体方案的前提下，仅完成该追加操作并输出结果。"
            ).strip()
        return (merged or base or sup).strip()
    return (merged or base or sup).strip()


def _build_turn_goal_result(
    *,
    turn_type: str,
    orchestration_goal: str,
    base_goal: str,
    supplement: str,
    reason: str,
    supplement_mode: str = "none",
    mode_reason: str = "",
) -> TurnGoalResult:
    """统一构造 TurnGoalResult，确保 effective_goal 一致。"""
    normalized_mode = supplement_mode if turn_type == "supplement" else "none"
    effective_goal = _build_effective_goal(
        turn_type=turn_type,
        orchestration_goal=orchestration_goal,
        base_goal=base_goal,
        supplement=supplement,
        supplement_mode=normalized_mode,
    )
    return TurnGoalResult(
        turn_type=turn_type,
        orchestration_goal=orchestration_goal,
        base_goal=base_goal,
        supplement=supplement,
        reason=reason,
        supplement_mode=normalized_mode,
        effective_goal=effective_goal,
        mode_reason=mode_reason,
    )


def _extract_json(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = text.strip("`")
        lines = [line for line in text.splitlines() if line.strip().lower() != "json"]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass

    match = _JSON_BLOCK_PATTERN.search(raw or "")
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _build_llm(session_id: str | None) -> Any | None:
    return build_default_chat_llm(session_id=session_id)


def _invoke_llm_with_session_config(
    llm: Any,
    prompt: str,
    session_id: str | None,
    user_id: str | int | None = None,
) -> Any:
    """调用 llm.invoke，并注入统一 session metadata。"""
    invoke_kwargs: dict[str, Any] = {"session_id": session_id}
    if user_id is not None:
        invoke_kwargs["user_id"] = user_id
    invoke_config = build_langchain_invoke_config(**invoke_kwargs)
    if invoke_config is None:
        return llm.invoke(prompt)
    try:
        return llm.invoke(prompt, config=invoke_config)
    except TypeError:
        # 兼容不支持 config 形参的测试桩/旧对象
        return llm.invoke(prompt)


def _safe_int_env(name: str, default: int, minimum: int = 1) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except Exception:
        value = default
    return max(minimum, value)


def _merge_with_fallback(messages: Sequence[Any], standalone_query: str) -> TurnGoalResult:
    latest_user = _extract_latest_user(messages)
    base_goal = _extract_base_goal_fallback(messages, latest_user) or (standalone_query or "").strip()
    is_supplement = _looks_like_supplement(latest_user) and bool(base_goal)
    if is_supplement:
        supplement_mode, mode_reason = _heuristic_supplement_mode(latest_user)
        if supplement_mode == "unclear":
            supplement_mode = "incremental"
            mode_reason = mode_reason or "fallback_unclear_default_incremental"
        goal = f"{base_goal}\n补充信息：{latest_user}".strip()
        return _build_turn_goal_result(
            turn_type="supplement",
            orchestration_goal=goal,
            base_goal=base_goal,
            supplement=latest_user,
            reason="fallback_supplement",
            supplement_mode=supplement_mode,
            mode_reason=mode_reason or "fallback_supplement",
        )
    goal = (standalone_query or latest_user or base_goal).strip()
    return _build_turn_goal_result(
        turn_type="new_intent",
        orchestration_goal=goal,
        base_goal=goal,
        supplement="",
        reason="fallback_default",
    )


def merge_orchestration_goal(
    *,
    messages: Sequence[Any],
    standalone_query: str,
    session_id: str | None = None,
    user_id: str | int | None = None,
    force_new_intent: bool = False,
    runtime_context: TurnRuntimeContext | None = None,
) -> TurnGoalResult:
    """判定回合类型，并生成给编排层使用的稳定目标。"""
    def _pick_new_intent_goal(current_latest_user: str, current_standalone: str) -> str:
        """选择 new_intent 的编排目标来源。

        设计：
        - 优先保留用户最新原话，避免被 standalone_query 的重写噪声带偏；
        - 但对于“继续/确认/明天”这类补充短句，仍优先 standalone_query。
        """
        latest = str(current_latest_user or "").strip()
        standalone = str(current_standalone or "").strip()
        if latest and not _looks_like_supplement(latest):
            return latest
        return standalone or latest

    def _as_new_intent(block_reason: str) -> TurnGoalResult:
        base = _pick_new_intent_goal(latest_user, standalone_query)
        return _build_turn_goal_result(
            turn_type="new_intent",
            orchestration_goal=base,
            base_goal=base,
            supplement="",
            reason=block_reason,
        )

    latest_user = _extract_latest_user(messages)
    runtime = runtime_context or TurnRuntimeContext()
    runtime_status = str(runtime.last_run_status or "").strip().lower()
    runtime_base_goal = str(runtime.base_goal or "").strip()
    runtime_awaiting_slots = [str(item).strip() for item in (runtime.awaiting_slots or []) if str(item).strip()]
    supplement_allowed = runtime_status == "needs_user_input" and bool(runtime_awaiting_slots)
    supplement_allowed_after_completed = (
        runtime_status == "completed"
        and bool(runtime_base_goal)
        and (_looks_like_append_requirement(latest_user) or _looks_like_full_replan(latest_user))
    )
    supplement_decision_allowed = supplement_allowed or supplement_allowed_after_completed

    if force_new_intent:
        base = _pick_new_intent_goal(latest_user, standalone_query)
        return _build_turn_goal_result(
            turn_type="new_intent",
            orchestration_goal=base,
            base_goal=base,
            supplement="",
            reason="forced_new_intent_after_failure",
        )

    if runtime_status in {"failed", "aborted"}:
        base = _pick_new_intent_goal(latest_user, standalone_query)
        return _build_turn_goal_result(
            turn_type="new_intent",
            orchestration_goal=base,
            base_goal=base,
            supplement="",
            reason="runtime_failed_or_aborted",
        )

    if supplement_allowed and latest_user:
        base = runtime_base_goal or _extract_base_goal_fallback(messages, latest_user) or latest_user
        orchestration_goal = f"{base}\n补充信息：{latest_user}".strip()
        return _build_turn_goal_result(
            turn_type="supplement",
            orchestration_goal=orchestration_goal,
            base_goal=base,
            supplement=latest_user,
            reason="runtime_awaiting_slots",
            supplement_mode="incremental",
            mode_reason="runtime_awaiting_slots",
        )

    enabled = os.getenv("CHAT_TURN_MERGE_ENABLED", "1").strip().lower() in {"1", "true", "yes", "on"}
    if not enabled:
        base = _pick_new_intent_goal(_extract_latest_user(messages), standalone_query)
        return _build_turn_goal_result(
            turn_type="new_intent",
            orchestration_goal=base,
            base_goal=base,
            supplement="",
            reason="disabled",
        )

    llm = _build_llm(session_id)
    if llm is None:
        fallback = _merge_with_fallback(messages, standalone_query)
        if fallback.turn_type == "supplement" and not supplement_decision_allowed:
            return _as_new_intent("supplement_blocked_by_runtime_status")
        return fallback

    rows = _normalize_message_rows(
        messages,
        max_items=max(4, _safe_int_env("CHAT_TURN_MERGE_HISTORY", default=10, minimum=4)),
    )
    prompt = (
        "你是多轮对话任务编排器。请判断最新一轮用户输入是【新意图】还是【补充信息】。\n"
        "输出严格 JSON，不要 markdown，不要解释。\n"
        "规则：\n"
        "1) supplement: 最新用户输入是对既有任务的参数补充。\n"
        "2) new_intent: 用户开启了新的任务目标。\n"
        "3) orchestration_goal 必须是可直接执行的完整任务描述。\n"
        "JSON格式：\n"
        "{\n"
        '  "turn_type": "supplement|new_intent|unclear",\n'
        '  "base_goal": "既有任务目标（若无可为空）",\n'
        '  "supplement": "本轮补充内容（若无可为空）",\n'
        '  "orchestration_goal": "完整执行目标",\n'
        '  "reason": "判定原因"\n'
        "}\n"
        f"最近对话: {json.dumps(rows, ensure_ascii=False)}\n"
        f"本轮 standalone_query: {standalone_query}\n"
        f"最新用户输入: {latest_user}"
    )

    try:
        response = _invoke_llm_with_session_config(llm, prompt, session_id, user_id=user_id)
    except Exception:
        fallback = _merge_with_fallback(messages, standalone_query)
        if fallback.turn_type == "supplement" and not supplement_decision_allowed:
            return _as_new_intent("supplement_blocked_by_runtime_status")
        return fallback

    payload = _extract_json(str(getattr(response, "content", "") or ""))
    if not payload:
        fallback = _merge_with_fallback(messages, standalone_query)
        if fallback.turn_type == "supplement" and not supplement_decision_allowed:
            return _as_new_intent("supplement_blocked_by_runtime_status")
        return fallback

    turn_type = str(payload.get("turn_type") or "unclear").strip().lower()
    if turn_type not in {"supplement", "new_intent", "unclear"}:
        turn_type = "unclear"
    base_goal = str(payload.get("base_goal") or "").strip()
    supplement = str(payload.get("supplement") or "").strip()
    orchestration_goal = str(payload.get("orchestration_goal") or "").strip()
    reason = str(payload.get("reason") or "").strip()

    if not orchestration_goal:
        fallback = _merge_with_fallback(messages, standalone_query)
        if fallback.turn_type == "supplement" and not supplement_decision_allowed:
            return _as_new_intent("supplement_blocked_by_runtime_status")
        return fallback

    if turn_type == "unclear":
        # unclear 按补充策略兜底，尽量不丢失主任务。
        fallback = _merge_with_fallback(messages, standalone_query)
        return _build_turn_goal_result(
            turn_type=fallback.turn_type,
            orchestration_goal=fallback.orchestration_goal,
            base_goal=fallback.base_goal,
            supplement=fallback.supplement,
            reason=reason or "unclear_fallback",
            supplement_mode=fallback.supplement_mode,
            mode_reason=fallback.mode_reason or "unclear_fallback",
        )

    # 保护：若 LLM 把补充内容误识别为 base_goal，则回退到最近非补充型任务目标。
    supplement_mode = "none"
    mode_reason = ""
    if turn_type == "supplement":
        if not supplement_decision_allowed:
            return _as_new_intent("supplement_blocked_by_runtime_status")
        latest_user = _extract_latest_user(messages)
        if not base_goal or _looks_like_supplement(base_goal):
            base_goal = runtime_base_goal or _extract_base_goal_fallback(messages, latest_user)
        sup = supplement or latest_user
        if runtime_status == "completed":
            mode_enabled = os.getenv("CHAT_SUPPLEMENT_MODE_ENABLED", "1").strip().lower() in {
                "1",
                "true",
                "yes",
                "on",
            }
            if mode_enabled:
                supplement_mode, mode_reason = _decide_supplement_mode_with_llm(
                    latest_user=sup,
                    base_goal=base_goal,
                    session_id=session_id,
                    user_id=user_id,
                )
            else:
                supplement_mode, mode_reason = _heuristic_supplement_mode(sup)
            if supplement_mode == "unclear":
                supplement_mode = "incremental"
                mode_reason = mode_reason or "unclear_default_incremental"
        else:
            supplement_mode = "incremental"
            mode_reason = "runtime_awaiting_slots"
        if base_goal and sup:
            orchestration_goal = f"{base_goal}\n补充信息：{sup}".strip()
        supplement = sup

    return _build_turn_goal_result(
        turn_type=turn_type,
        orchestration_goal=orchestration_goal,
        base_goal=base_goal or orchestration_goal,
        supplement=supplement,
        reason=reason or "llm",
        supplement_mode=supplement_mode,
        mode_reason=mode_reason,
    )
