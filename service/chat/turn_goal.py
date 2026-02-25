"""会话回合目标合并（新意图 / 补充信息）。"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Sequence

from service.common.langchain_factory import build_default_chat_llm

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
    _ = session_id
    return build_default_chat_llm()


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
        goal = f"{base_goal}\n补充信息：{latest_user}".strip()
        return TurnGoalResult(
            turn_type="supplement",
            orchestration_goal=goal,
            base_goal=base_goal,
            supplement=latest_user,
            reason="fallback_short_input",
        )
    goal = (standalone_query or latest_user or base_goal).strip()
    return TurnGoalResult(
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
    force_new_intent: bool = False,
) -> TurnGoalResult:
    """判定回合类型，并生成给编排层使用的稳定目标。"""
    if force_new_intent:
        latest_user = _extract_latest_user(messages)
        base = (standalone_query or latest_user).strip()
        return TurnGoalResult(
            turn_type="new_intent",
            orchestration_goal=base,
            base_goal=base,
            supplement="",
            reason="forced_new_intent_after_failure",
        )

    enabled = os.getenv("CHAT_TURN_MERGE_ENABLED", "1").strip().lower() in {"1", "true", "yes", "on"}
    if not enabled:
        base = (standalone_query or _extract_latest_user(messages)).strip()
        return TurnGoalResult(
            turn_type="new_intent",
            orchestration_goal=base,
            base_goal=base,
            supplement="",
            reason="disabled",
        )

    llm = _build_llm(session_id)
    if llm is None:
        return _merge_with_fallback(messages, standalone_query)

    rows = _normalize_message_rows(
        messages,
        max_items=max(4, _safe_int_env("CHAT_TURN_MERGE_HISTORY", default=10, minimum=4)),
    )
    latest_user = _extract_latest_user(messages)
    prompt = (
        "你是多轮对话任务编排器。请判断最新一轮用户输入是【新意图】还是【补充信息】。\n"
        "输出严格 JSON，不要 markdown，不要解释。\n"
        "规则：\n"
        "1) supplement: 最新用户输入是对既有任务的参数补充（如日期、城市、预算、人数等）。\n"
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
        response = llm.invoke(prompt)
    except Exception:
        return _merge_with_fallback(messages, standalone_query)

    payload = _extract_json(str(getattr(response, "content", "") or ""))
    if not payload:
        return _merge_with_fallback(messages, standalone_query)

    turn_type = str(payload.get("turn_type") or "unclear").strip().lower()
    if turn_type not in {"supplement", "new_intent", "unclear"}:
        turn_type = "unclear"
    base_goal = str(payload.get("base_goal") or "").strip()
    supplement = str(payload.get("supplement") or "").strip()
    orchestration_goal = str(payload.get("orchestration_goal") or "").strip()
    reason = str(payload.get("reason") or "").strip()

    if not orchestration_goal:
        return _merge_with_fallback(messages, standalone_query)

    if turn_type == "unclear":
        # unclear 按补充策略兜底，尽量不丢失主任务。
        fallback = _merge_with_fallback(messages, standalone_query)
        return TurnGoalResult(
            turn_type=fallback.turn_type,
            orchestration_goal=fallback.orchestration_goal,
            base_goal=fallback.base_goal,
            supplement=fallback.supplement,
            reason=reason or "unclear_fallback",
        )

    # 保护：若 LLM 把补充内容误识别为 base_goal，则回退到最近非补充型任务目标。
    if turn_type == "supplement":
        latest_user = _extract_latest_user(messages)
        if not base_goal or _looks_like_supplement(base_goal):
            base_goal = _extract_base_goal_fallback(messages, latest_user)
        sup = supplement or latest_user
        if base_goal and sup:
            orchestration_goal = f"{base_goal}\n补充信息：{sup}".strip()

    return TurnGoalResult(
        turn_type=turn_type,
        orchestration_goal=orchestration_goal,
        base_goal=base_goal or orchestration_goal,
        supplement=supplement,
        reason=reason or "llm",
    )
