"""聊天逻辑处理（包装业务处理方法）。"""
from __future__ import annotations

from typing import Sequence, Tuple

from service.chat.handlers.chat_domain_router import MessageLike, resolve_domain_for_chat


def handle_chat(
    user_id: int,
    session_id: str,
    messages: Sequence[MessageLike],
    domain: str = "default",
) -> Tuple[str, int, int]:
    """处理聊天请求（封装到业务处理方法）。"""
    resolve_domain_for_chat(user_id, session_id, messages, domain=domain)

    return session_id, user_id, len(messages)
