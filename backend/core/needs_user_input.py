"""复用现有 `needs_user_input` 流程的共享工具。

职责：
- 统一 `ask-user` / hook 返回的结构化追问 payload；
- 将内部槽位名渲染成稳定、面向用户的中文提示；
- 避免直接把 LLM 原始 `user_message` / `question` 暴露到前端。
"""
from __future__ import annotations

from typing import Any, Mapping

from backend.service.chat.store.slot_normalizer import canonicalize_slot_name


ASK_USER_TOOL_NAME = "ask-user"


def normalize_tool_name(name: str | None) -> str:
    """统一工具名，降低 `-` / `_` 差异带来的匹配问题。"""
    raw = str(name or "").strip().lower()
    if not raw:
        return ""
    return raw.replace("_", "-")


def is_ask_user_tool_name(name: str | None) -> bool:
    """判断是否为 ask-user 控制工具。"""
    return normalize_tool_name(name) == ASK_USER_TOOL_NAME


def _normalize_slot_token(value: str | None) -> str:
    """统一槽位 token，便于兼容 `city` / `origin_city` / `origin-city`。"""
    return (
        str(value or "")
        .strip()
        .lower()
        .replace("_", "")
        .replace("-", "")
        .replace(" ", "")
    )


def _dedupe_str_list(values: Any) -> list[str]:
    rows = values if isinstance(values, list) else []
    out: list[str] = []
    seen: set[str] = set()
    for item in rows:
        text = str(item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


def _normalize_question_rows(value: Any) -> list[dict[str, Any]]:
    rows = value if isinstance(value, list) else []
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in rows:
        if not isinstance(item, Mapping):
            continue
        slot = str(item.get("slot") or "").strip()
        question = str(item.get("question") or "").strip()
        if not question:
            continue
        signature = (slot, question)
        if signature in seen:
            continue
        seen.add(signature)
        out.append(
            {
                "slot": slot,
                "question": question,
                "required": bool(item.get("required", True)),
            }
        )
    return out


# 内部槽位名到用户展示名的稳定映射。
_SLOT_DISPLAY_NAME_BY_TOKEN: dict[str, str] = {
    "city": "城市",
    "date": "日期",
    "time": "时间",
    "datetime": "时间",
    "location": "地点",
    "adcode": "城市",
    "origincity": "出发城市",
    "destinationcity": "到达城市",
    "fromcity": "出发城市",
    "tocity": "到达城市",
    "fromstation": "出发站",
    "tostation": "到达站",
    "station": "车站",
    "budget": "预算",
    "people": "人数",
    "travellers": "人数",
    "passengers": "人数",
    "confirm": "确认信息",
    "confirmation": "确认信息",
}

# canonical 槽位名到展示名的映射，优先复用现有运行时槽位规范。
_SLOT_DISPLAY_NAME_BY_CANONICAL: dict[str, str] = {
    "出发日期": "出发日期",
    "出发时间": "出发时间",
    "出发城市": "出发城市",
    "到达城市": "到达城市",
    "所在城市": "所在城市",
    "出发站": "出发站",
    "到达站": "到达站",
    "预算": "预算",
    "人数": "人数",
    "确认信息": "确认信息",
}

_WEATHER_CONTEXT_KEYWORDS = ("天气", "气温", "温度", "预报", "降雨", "空气质量")
_TRAVEL_CONTEXT_KEYWORDS = ("行程", "车票", "机票", "路线", "出发", "到达", "目的地")


def _join_context_parts(*parts: Any) -> str:
    """拼接上下文片段，仅用于模板决策，不直接展示给用户。"""
    return " ".join(str(part or "").strip() for part in parts if str(part or "").strip())


def _looks_like_weather_context(text: str) -> bool:
    """根据上下文判断当前追问是否更像天气查询。"""
    return any(token in text for token in _WEATHER_CONTEXT_KEYWORDS)


def _build_prompt_intro(context_text: str) -> str:
    """为多槽位追问生成更自然的提示前缀。"""
    if _looks_like_weather_context(context_text):
        return "为了继续查询天气"
    if any(token in context_text for token in _TRAVEL_CONTEXT_KEYWORDS):
        return "为了继续处理行程"
    return "为了继续处理"


def _resolve_city_display_name(slot: str, context_text: str) -> str:
    """在 `city` 这类泛化槽位下，尽量结合上下文还原更准确的展示名。"""
    raw_text = str(slot or "").strip()
    if raw_text:
        if "出发" in raw_text:
            return "出发城市"
        if any(token in raw_text for token in ("到达", "目的", "终点")):
            return "到达城市"
        if any(token in raw_text for token in ("所在", "当前", "本地")):
            return "所在城市"
    if "出发" in context_text:
        return "出发城市"
    if any(token in context_text for token in ("到达", "目的", "终点")):
        return "到达城市"
    if any(token in context_text for token in ("所在", "当前", "本地")):
        return "所在城市"
    return "城市"


def build_display_slot_name(
    slot: str,
    *,
    reason: str = "",
    resume_goal: str = "",
    context_note: str = "",
) -> str:
    """把内部槽位名转换成用户可见的中文字段名。"""
    raw_slot = str(slot or "").strip()
    if not raw_slot:
        return ""
    context_text = _join_context_parts(reason, resume_goal, context_note, raw_slot)
    normalized = _normalize_slot_token(raw_slot)
    if normalized == "city":
        return _resolve_city_display_name(raw_slot, context_text)
    direct = _SLOT_DISPLAY_NAME_BY_TOKEN.get(normalized)
    if direct:
        return direct
    canonical = canonicalize_slot_name(raw_slot)
    if canonical:
        if _normalize_slot_token(canonical) == "city":
            return _resolve_city_display_name(canonical, context_text)
        mapped = _SLOT_DISPLAY_NAME_BY_CANONICAL.get(canonical)
        if mapped:
            return mapped
        return canonical
    return raw_slot


def build_needs_user_input_question(
    *,
    slot: str,
    reason: str = "",
    resume_goal: str = "",
    context_note: str = "",
) -> str:
    """为单个槽位生成稳定、面向用户的中文追问句。"""
    display_name = build_display_slot_name(
        slot,
        reason=reason,
        resume_goal=resume_goal,
        context_note=context_note,
    )
    context_text = _join_context_parts(reason, resume_goal, context_note, display_name, slot)
    normalized = _normalize_slot_token(slot)
    display_token = _normalize_slot_token(display_name)

    if normalized == "city":
        if _looks_like_weather_context(context_text):
            return "请告诉我要查询哪个城市的天气。"
        if display_name == "出发城市":
            return "请告诉我出发城市。"
        if display_name == "到达城市":
            return "请告诉我到达城市。"
        if display_name == "所在城市":
            return "请告诉我所在的城市。"
        return "请告诉我城市。"
    if display_name == "预算":
        return "请告诉我预算范围。"
    if display_name == "人数":
        return "请告诉我人数。"
    if display_name == "确认信息":
        return "请确认是否继续。"
    if display_token in {"日期", "出发日期"}:
        return f"请告诉我{display_name}。"
    if display_token in {"时间", "出发时间"}:
        return f"请告诉我{display_name}。"
    if display_name == "地点":
        return "请告诉我地点。"
    return f"请告诉我{display_name}。"


def build_needs_user_input_questions(
    *,
    missing_slots: list[str],
    questions: list[dict[str, Any]],
    reason: str = "",
    resume_goal: str = "",
    context_note: str = "",
) -> list[dict[str, Any]]:
    """统一规整追问列表，确保问题文案由后端模板生成。

    说明：
    - 保留原有 `required` 语义；
    - 不信任 LLM 原始 `question` 文案；
    - 所有最终展示问题都改由后端模板生成。
    """
    ordered_slots = _dedupe_str_list(missing_slots)
    required_by_slot: dict[str, bool] = {}
    for item in list(questions or []):
        if not isinstance(item, Mapping):
            continue
        slot = str(item.get("slot") or "").strip()
        if slot:
            required_by_slot[slot] = bool(item.get("required", True))

    normalized_questions: list[dict[str, Any]] = []
    for slot in ordered_slots:
        normalized_questions.append(
            {
                "slot": slot,
                "question": build_needs_user_input_question(
                    slot=slot,
                    reason=reason,
                    resume_goal=resume_goal,
                    context_note=context_note,
                ),
                "required": required_by_slot.get(slot, True),
            }
        )
    return normalized_questions


def build_needs_user_input_message(
    *,
    reason: str,
    missing_slots: list[str],
    questions: list[dict[str, Any]],
    resume_goal: str = "",
    context_note: str = "",
) -> str:
    """构造给用户展示的统一追问文案。"""
    normalized_questions = build_needs_user_input_questions(
        missing_slots=missing_slots,
        questions=questions,
        reason=reason,
        resume_goal=resume_goal,
        context_note=context_note,
    )
    if not normalized_questions:
        return str(reason or "").strip() or "缺少继续执行所需的信息。"
    if len(normalized_questions) == 1:
        return str(normalized_questions[0].get("question") or "").strip()

    display_slots = [
        build_display_slot_name(
            str(item.get("slot") or ""),
            reason=reason,
            resume_goal=resume_goal,
            context_note=context_note,
        )
        for item in normalized_questions
    ]
    display_slots = _dedupe_str_list(display_slots)
    intro = _build_prompt_intro(_join_context_parts(reason, resume_goal, context_note))
    if display_slots:
        return f"{intro}，我还需要你补充以下信息：{'、'.join(display_slots)}。"
    return f"{intro}，我还需要你补充一些信息。"


def normalize_needs_user_input_payload(
    payload: Mapping[str, Any] | None,
    *,
    fallback_reason: str = "",
) -> dict[str, Any] | None:
    """把 ask-user / clarification 数据规整成统一 payload。

    注意：
    - 最终 `user_message` 与 `questions[*].question` 统一由后端模板生成；
    - 原始 `user_message` 仅作为调试信息保留，不直接对用户展示。
    """
    body = dict(payload or {})
    reason = str(body.get("reason") or fallback_reason or "").strip()
    missing_slots = _dedupe_str_list(body.get("missing_slots"))
    questions = _normalize_question_rows(body.get("questions"))
    if not missing_slots:
        derived_slots = [
            str(item.get("slot") or "").strip()
            for item in questions
            if str(item.get("slot") or "").strip()
        ]
        missing_slots = _dedupe_str_list(derived_slots)
    if not missing_slots:
        return None
    resume_goal = str(body.get("resume_goal") or "").strip()
    context_note = str(body.get("context_note") or "").strip()
    raw_user_message = str(body.get("user_message") or "").strip()
    questions = build_needs_user_input_questions(
        missing_slots=missing_slots,
        questions=questions,
        reason=reason,
        resume_goal=resume_goal,
        context_note=context_note,
    )
    if not reason:
        reason = "缺少继续执行所需的信息"
    user_message = build_needs_user_input_message(
        reason=reason,
        missing_slots=missing_slots,
        questions=questions,
        resume_goal=resume_goal,
        context_note=context_note,
    )
    return {
        "reason": reason,
        "missing_slots": missing_slots,
        "questions": questions,
        "user_message": user_message,
        "resume_goal": resume_goal,
        "context_note": context_note,
        "raw_user_message": raw_user_message,
    }
