"""Slot canonicalization and supplement matching helpers.

职责：
- 统一槽位名称（同义词归一）
- 槽位列表去重（按 canonical）
- 根据用户补充文本匹配命中的待补槽位
"""
from __future__ import annotations

import re
from typing import Iterable

_DATE_PATTERN = re.compile(r"\b\d{4}[-/年]\d{1,2}([-/月]\d{1,2}(日)?)?\b")
_TIME_PATTERN = re.compile(r"(上午|下午|晚上|中午|凌晨|\d{1,2}\s*点|:\d{2})")
_BUDGET_PATTERN = re.compile(r"\d+(\.\d+)?\s*(元|块|人民币|rmb|¥|w|万)")
_PEOPLE_PATTERN = re.compile(r"\d+\s*(人|位)")
_STATION_PATTERN = re.compile(r"(站|机场|地铁站)")
_CHINESE_WORD_PATTERN = re.compile(r"^[\u4e00-\u9fff]{2,8}$")


def _normalize_token(value: str) -> str:
    return (
        str(value or "")
        .strip()
        .lower()
        .replace("_", "")
        .replace("-", "")
        .replace(" ", "")
    )


_SLOT_ALIASES: dict[str, tuple[str, ...]] = {
    "出发日期": ("出发日期", "日期", "乘车日期", "出行日期", "发车日期"),
    "出发时间": ("出发时间", "时间", "发车时间", "出发时段", "具体时间"),
    "出发城市": ("出发城市", "起点城市", "始发城市", "起始城市", "origin_city"),
    "到达城市": ("到达城市", "目的城市", "终点城市", "destination_city"),
    "所在城市": ("所在城市", "用户城市", "当前城市", "城市信息"),
    "出发站": ("出发站", "始发站", "起点站", "from_station", "fromstation"),
    "到达站": ("到达站", "终点站", "目的站", "to_station", "tostation"),
    "预算": ("预算", "费用", "花费", "价格区间", "开销"),
    "人数": ("人数", "出行人数", "同行人数", "乘客人数"),
    "确认信息": ("确认", "确认信息", "二次确认", "是否确认"),
}

_ALIAS_TO_CANONICAL: dict[str, str] = {}
for _canonical, _aliases in _SLOT_ALIASES.items():
    for _alias in _aliases:
        _ALIAS_TO_CANONICAL[_normalize_token(_alias)] = _canonical


def canonicalize_slot_name(slot: str) -> str:
    """将槽位名归一为 canonical 名称。"""
    text = str(slot or "").strip()
    if not text:
        return ""
    normalized = _normalize_token(text)
    direct = _ALIAS_TO_CANONICAL.get(normalized)
    if direct:
        return direct

    # 轻量规则兜底：常见复合槽位语义归一。
    if "确认" in text:
        return "确认信息"
    if "日期" in text:
        return "出发日期"
    if "时间" in text or "时段" in text:
        return "出发时间"
    if "出发" in text and ("城市" in text or "地点" in text):
        return "出发城市"
    if ("到达" in text or "目的" in text or "终点" in text) and ("城市" in text or "地点" in text):
        return "到达城市"
    if "所在城市" in text or ("用户" in text and "城市" in text):
        return "所在城市"
    if "出发" in text and "站" in text:
        return "出发站"
    if ("到达" in text or "目的" in text or "终点" in text) and "站" in text:
        return "到达站"
    if "预算" in text or "费用" in text or "花费" in text:
        return "预算"
    if "人数" in text:
        return "人数"
    return text


def dedupe_slot_names(slots: Iterable[str]) -> list[str]:
    """按 canonical 名去重并保序。"""
    out: list[str] = []
    seen: set[str] = set()
    for slot in slots:
        canonical = canonicalize_slot_name(str(slot or ""))
        if not canonical or canonical in seen:
            continue
        seen.add(canonical)
        out.append(canonical)
    return out


def _looks_like_city_text(text: str) -> bool:
    raw = str(text or "").strip()
    if not raw:
        return False
    if any(token in raw for token in ("今天", "明天", "后天", "本周", "下周", "周末")):
        return False
    if _DATE_PATTERN.search(raw) or _TIME_PATTERN.search(raw):
        return False
    if any(token in raw for token in ("元", "预算", "人民币", "¥")):
        return False
    if _CHINESE_WORD_PATTERN.match(raw):
        return True
    return bool(raw.endswith(("市", "区", "县", "州")))


def _is_confirmation_text(text: str) -> bool:
    normalized = str(text or "").strip().lower()
    if not normalized:
        return False
    return normalized in {"确认", "是", "是的", "对", "没错", "可以", "行", "好的", "ok", "yes"}


def _slot_matches_text(slot: str, text: str) -> bool:
    canonical = canonicalize_slot_name(slot)
    raw_text = str(text or "").strip()
    if not canonical or not raw_text:
        return False

    # 明确提及槽位名时，直接命中。
    if canonical in raw_text:
        return True

    if canonical == "确认信息":
        return _is_confirmation_text(raw_text)
    if canonical == "出发日期":
        return bool(_DATE_PATTERN.search(raw_text) or any(k in raw_text for k in ("今天", "明天", "后天", "本周", "下周")))
    if canonical == "出发时间":
        return bool(_TIME_PATTERN.search(raw_text))
    if canonical in {"出发城市", "到达城市", "所在城市"}:
        return _looks_like_city_text(raw_text)
    if canonical in {"出发站", "到达站"}:
        return bool(_STATION_PATTERN.search(raw_text))
    if canonical == "预算":
        return bool(_BUDGET_PATTERN.search(raw_text))
    if canonical == "人数":
        return bool(_PEOPLE_PATTERN.search(raw_text))
    return False


def match_slots_for_supplement(awaiting_slots: Iterable[str], user_text: str) -> list[str]:
    """根据补充文本匹配本轮应回填的槽位。

    策略：
    - 先按槽位语义匹配
    - 若仅剩一个待补槽位，则将补充视为该槽位值
    - 匹配不到时返回空，不做盲填
    """
    slots = dedupe_slot_names(awaiting_slots)
    text = str(user_text or "").strip()
    if not text or not slots:
        return []

    matched = [slot for slot in slots if _slot_matches_text(slot, text)]
    if matched:
        return matched

    if len(slots) == 1:
        return [slots[0]]
    return []
