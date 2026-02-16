"""聊天逻辑处理。"""
from __future__ import annotations

from typing import Protocol, Sequence, Tuple

from tool.InputNormalizer import SmartInputNormalizer


class MessageLike(Protocol):
    role: str
    content: str


def _normalize_latest_user_message(
    messages: Sequence[MessageLike],
    domain: str = "default",
) -> str:
    if not messages:
        return ""

    latest_user = next(
        (msg for msg in reversed(messages) if msg.role == "user"),
        messages[-1],
    )
    normalizer = SmartInputNormalizer()
    return normalizer.normalize(latest_user.content, domain=domain)


def handle_chat(
    user_id: int,
    session_id: str,
    messages: Sequence[MessageLike],
    domain: str = "default",
) -> Tuple[str, int, int]:
    """处理聊天请求。

    目前仅做基础回显统计，后续可在这里接入模型或存储。
    """
    _normalize_latest_user_message(messages, domain=domain)
    return session_id, user_id, len(messages)
