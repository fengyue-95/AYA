"""LLM-based missing information detection for plan execution."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Sequence

from manus.contracts import PlanStep
from service.chat.store.slot_normalizer import canonicalize_slot_name, dedupe_slot_names

_JSON_BLOCK_PATTERN = re.compile(r"\{[\s\S]*\}")


@dataclass(frozen=True)
class ClarificationQuestion:
    """用户补充问题。"""

    slot: str
    question: str
    required: bool = True


@dataclass(frozen=True)
class ClarificationResult:
    """缺失信息识别结果。"""

    needs_input: bool
    reason: str
    missing_slots: list[str] = field(default_factory=list)
    questions: list[ClarificationQuestion] = field(default_factory=list)

    def to_payload(self) -> dict[str, Any]:
        return {
            "needs_input": self.needs_input,
            "reason": self.reason,
            "missing_slots": list(self.missing_slots),
            "questions": [
                {
                    "slot": item.slot,
                    "question": item.question,
                    "required": item.required,
                }
                for item in self.questions
            ],
        }


def format_clarification_message(result: ClarificationResult) -> str:
    """将识别结果渲染为可直接展示给用户的提问文本。"""
    lines: list[str] = []
    if result.reason.strip():
        lines.append(result.reason.strip())
    if result.questions:
        lines.append("为继续执行，请补充以下信息：")
        for idx, item in enumerate(result.questions, start=1):
            lines.append(f"{idx}. {item.question}")
    elif result.missing_slots:
        lines.append("为继续执行，请补充关键信息：" + "、".join(result.missing_slots))
    return "\n".join(lines).strip()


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


def _is_llm_strategy_enabled() -> bool:
    """是否启用 LLM 缺信息识别策略。"""
    strategy = os.getenv("MANUS_CLARIFICATION_STRATEGY", "llm").strip().lower()
    return strategy == "llm"


def _safe_int_env(name: str, default: int, minimum: int = 1) -> int:
    """读取整型环境变量并做下限保护。"""
    try:
        value = int(os.getenv(name, str(default)))
    except Exception:
        value = default
    return max(minimum, value)


def _normalize_tools(available_tools: Sequence[object] | None, max_items: int = 20) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for tool in list(available_tools or [])[:max_items]:
        name = str(getattr(tool, "name", "") or "").strip()
        if not name:
            continue
        description = str(getattr(tool, "description", "") or "").strip()
        items.append({"name": name, "description": description[:300]})
    return items


def _normalize_steps(steps: Sequence[PlanStep], max_items: int = 12) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for step in list(steps)[:max_items]:
        out.append(
            {
                "step_id": step.step_id,
                "objective": step.objective,
                "completion_criteria": step.completion_criteria,
                "tool_name": step.tool_name,
                "tool_args": dict(step.tool_args or {}),
            }
        )
    return out


def detect_missing_info_by_llm(
    *,
    goal: str,
    plan_steps: Sequence[PlanStep],
    available_tools: Sequence[object] | None,
    confirmed_slots: Sequence[str] | None = None,
    session_id: str | None = None,
) -> ClarificationResult | None:
    """使用 LLM 判断是否缺少关键输入信息。"""
    if not _is_llm_strategy_enabled():
        return None

    enabled = os.getenv("MANUS_CLARIFICATION_ENABLED", "1").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if not enabled:
        return None

    max_questions = _safe_int_env("MANUS_CLARIFICATION_MAX_QUESTIONS", default=3, minimum=1)
    confirmed = dedupe_slot_names(str(item).strip() for item in (confirmed_slots or []) if str(item).strip())
    confirmed_set = set(confirmed)
    tools_json = json.dumps(_normalize_tools(available_tools), ensure_ascii=False)
    steps_json = json.dumps(_normalize_steps(plan_steps), ensure_ascii=False)
    prompt = (
        "你是任务执行前的缺失信息审查器。\n"
        "任务：在不增加多余追问的前提下，判断是否存在阻塞执行的关键缺失信息。\n"
        "要求：\n"
        "1) 若信息足够可继续执行，则 needs_input=false。\n"
        "2) 仅在缺失会明显影响执行正确性时，needs_input=true。\n"
        f"3) 最多输出 {max_questions} 个问题，问题应简洁直接，可由用户一句话回答。\n"
        "4) 输出严格 JSON，不要 markdown，不要解释。\n"
        "JSON 格式：\n"
        "{\n"
        '  "needs_input": true,\n'
        '  "reason": "缺失原因",\n'
        '  "missing_slots": ["字段1", "字段2"],\n'
        '  "questions": [\n'
        "    {\"slot\": \"字段1\", \"question\": \"请补充...\", \"required\": true}\n"
        "  ]\n"
        "}\n"
        f"用户目标: {goal}\n"
        f"当前计划步骤: {steps_json}\n"
        f"已确认槽位（不要重复追问）: {json.dumps(confirmed, ensure_ascii=False)}\n"
        f"可用工具: {tools_json}"
    )

    try:
        from service.chat.llm_generation import generate_answer_with_tools

        content = generate_answer_with_tools(
            system_prompt="你是任务执行前的缺失信息审查器。可调用可用工具了解能力边界，但最终只输出严格 JSON。",
            user_prompt=prompt,
            tool_specs=list(available_tools or []),
            session_id=session_id,
            max_rounds=max(1, _safe_int_env("MANUS_CLARIFIER_TOOL_MAX_ROUNDS", default=2, minimum=1)),
        )
    except Exception:
        return None

    payload = _extract_json(content)
    if not payload:
        return None

    needs_input = bool(payload.get("needs_input"))
    if not needs_input:
        return None

    reason = str(payload.get("reason") or "需要补充必要信息才能继续执行").strip()
    raw_slots = payload.get("missing_slots")
    missing_slots = (
        dedupe_slot_names(str(item).strip() for item in raw_slots if str(item).strip())
        if isinstance(raw_slots, list)
        else []
    )
    if confirmed_set:
        missing_slots = [slot for slot in missing_slots if canonicalize_slot_name(slot) not in confirmed_set]

    questions: list[ClarificationQuestion] = []
    raw_questions = payload.get("questions")
    if isinstance(raw_questions, list):
        for row in raw_questions[:max_questions]:
            if not isinstance(row, dict):
                continue
            slot = canonicalize_slot_name(str(row.get("slot") or "").strip())
            question = str(row.get("question") or "").strip()
            if not question:
                continue
            required = bool(row.get("required", True))
            if slot and canonicalize_slot_name(slot) in confirmed_set:
                continue
            questions.append(
                ClarificationQuestion(
                    slot=slot,
                    question=question,
                    required=required,
                )
            )

    if not questions and not missing_slots:
        return None

    if not questions:
        # LLM 标记了 needs_input，但未给问题时，用 reason 生成一个通用追问。
        # 该兜底不做规则映射，仍保持 LLM-only 策略。
        fallback_question = f"请补充以下信息：{reason}"
        questions = [
            ClarificationQuestion(
                slot=missing_slots[0] if missing_slots else "",
                question=fallback_question,
                required=True,
            )
        ]

    if not questions:
        return None

    return ClarificationResult(
        needs_input=True,
        reason=reason,
        missing_slots=missing_slots,
        questions=questions,
    )
