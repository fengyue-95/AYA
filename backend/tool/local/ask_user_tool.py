"""`ask-user` 控制型本地工具。

该工具不做同步阻塞的人机交互，只返回结构化控制信号，
由编排层收敛到现有 `needs_user_input` 状态路径。
"""
from __future__ import annotations

from typing import Any

from backend.core.needs_user_input import ASK_USER_TOOL_NAME, normalize_needs_user_input_payload
from backend.service.common.tool_loader import ToolSpec


def ask_user(
    reason: str,
    missing_slots: list[str],
    questions: list[dict[str, Any]],
    resume_goal: str | None = None,
    context_note: str | None = None,
) -> dict[str, Any]:
    """返回 needs_user_input 控制信号，不做阻塞式用户输入。"""
    payload = normalize_needs_user_input_payload(
        {
            "reason": reason,
            "missing_slots": list(missing_slots or []),
            "questions": list(questions or []),
            "resume_goal": resume_goal or "",
            "context_note": context_note or "",
        }
    )
    if payload is None:
        return {
            "error": "ask-user 缺少有效的 missing_slots 或 questions",
            "control_signal": "invalid_ask_user_payload",
        }
    return {
        "control_signal": "needs_user_input",
        **payload,
    }


TOOL_SPECS = [
    ToolSpec(
        name=ASK_USER_TOOL_NAME,
        description=(
            "当无法安全继续执行且必须向用户追问时调用。"
            "不要在自然语言里直接追问，而是调用该工具进入 needs_user_input 状态。"
        ),
        input_schema={
            "type": "object",
            "properties": {
                "reason": {
                    "type": "string",
                    "description": "为什么当前执行必须向用户补充信息。",
                },
                "missing_slots": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "待补充槽位列表，例如 city/date。",
                },
                "questions": {
                    "type": "array",
                    "description": "结构化追问列表。",
                    "items": {
                        "type": "object",
                        "properties": {
                            "slot": {"type": "string"},
                            "question": {"type": "string"},
                            "required": {"type": "boolean"},
                        },
                        "required": ["question"],
                        "additionalProperties": False,
                    },
                },
                "resume_goal": {
                    "type": "string",
                    "description": "用户补充完成后应继续的目标，可选。",
                },
                "context_note": {
                    "type": "string",
                    "description": "对追问上下文的补充说明，可选。",
                },
            },
            "required": ["reason", "missing_slots", "questions"],
            "additionalProperties": False,
        },
        handler=ask_user,
    )
]
