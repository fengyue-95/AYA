"""聊天逻辑处理（包装业务处理方法）。"""
from __future__ import annotations

import logging
from typing import Sequence, Tuple

from dao.agent_domains_dao import AgentDomainsDAO
from dao.db import session_scope
from dao.prompt_templates_dao import PromptTemplatesDAO
from service.chat.handlers.chat_domain_router import MessageLike, resolve_domain_for_chat

logger = logging.getLogger(__name__)


def _resolve_prompt_template(domain_id: str):
    """根据 domain_id 获取可用的 Prompt 模板（含兜底）。"""
    with session_scope() as session:
        domain_meta = AgentDomainsDAO.get_by_domain_id(session, domain_id)
        version = domain_meta.default_prompt_version if domain_meta else None

        template = None
        if version:
            template = PromptTemplatesDAO.get_by_domain_version(session, domain_id, version)
        if template is None:
            template = PromptTemplatesDAO.get_default_by_domain(session, domain_id)

        if template is None and domain_id != "general":
            domain_meta = AgentDomainsDAO.get_by_domain_id(session, "general")
            version = domain_meta.default_prompt_version if domain_meta else None
            if version:
                template = PromptTemplatesDAO.get_by_domain_version(
                    session, "general", version
                )
            if template is None:
                template = PromptTemplatesDAO.get_default_by_domain(session, "general")

        return template


def _build_system_prompt(domain_id: str) -> tuple[str, list[str], list[str]]:
    """组装 system_prompt（从模板中读取，必要时兜底）。"""
    try:
        template = _resolve_prompt_template(domain_id)
    except Exception as exc:
        logger.warning("读取 prompt_templates 失败，使用兜底 system_prompt: %s", exc)
        return "You are a helpful assistant.", [], []

    if template and template.system_prompt:
        tools = template.tools or []
        mcp_servers = template.mcp_servers or []
        return template.system_prompt, tools, mcp_servers
    return "You are a helpful assistant.", [], []

def handle_chat(
    user_id: int,
    session_id: str,
    messages: Sequence[MessageLike],
    domain: str = "default",
) -> Tuple[str, int, int, str, str, list[str], list[str]]:
    """处理聊天请求（封装到业务处理方法）。"""
    #重点，语义拉力算法返回domain
    domain_id, _current_vector = resolve_domain_for_chat(
        user_id, session_id, messages, domain=domain
    )

    # 组装 system_prompt
    system_prompt, tools, mcp_servers = _build_system_prompt(domain_id)

    return session_id, user_id, len(messages), domain_id, system_prompt, tools, mcp_servers
