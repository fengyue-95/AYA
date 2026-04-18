"""MySQL 存储服务（会话/消息/任务映射/域配置/模板配置）。

设计目标：
- 对业务层屏蔽 DAO + session_scope 细节；
- 统一在 storage 层说明“谁调用了我、我改了哪些表和字段”；
- 便于后续接入统一 MemoryService 时做二次封装。

主要调用入口：
1) service/chat/chat.py
   - _ensure_chat_session -> ensure_chat_session
   - _append_chat_run_task -> insert_chat_run_task
   - _persist_user_message_on_start/_persist_assistant_reply -> create_chat_message
   - _resolve_prompt_template/_build_domain_hint -> get_domain_by_id / get_prompt_*
2) api/message.py
   - get_user_sessions -> list_user_sessions / count_user_sessions
   - delete_session -> soft_delete_session
   - get_session_messages -> get_session_by_id / list_chat_messages_by_session
3) service/chat/handlers/chat_domain_router.py
   - _list_active_domains -> list_active_domains

涉及 MySQL 表与关键字段：
- chat_sessions: session_id, user_id, title, last_domain, status, app_id, created_at, updated_at
- chat_messages: message_id, session_id, task_id, role, content, domain_id, parent_id, tokens, extra_info, created_at
- chat_run_tasks: session_id, task_id, user_id, status, app_id, created_at, updated_at
- agent_domains: domain_id, domain_name, description, routing_config, default_prompt_version, is_active, priority
- prompt_templates: domain_id, version, status, is_default, system_prompt, user_template, tools, mcp_servers
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select

from backend.service.storage.mysql_dao.agent_domains_dao import AgentDomain, AgentDomainsDAO
from backend.service.storage.mysql_dao.chat_dao import (
    ChatMessage,
    ChatMessagesDAO,
    ChatRunTasksDAO,
    ChatSession,
    ChatSessionsDAO,
)
from backend.service.storage.mysql_dao.db import session_scope
from backend.service.storage.mysql_dao.prompt_templates_dao import PromptTemplate, PromptTemplatesDAO


def ensure_chat_session(
    *,
    session_id: str,
    user_id: int | str,
    title: str,
    last_domain: str,
    app_id: str = "default",
) -> ChatSession:
    """确保会话存在并补齐必要字段。

    调用入口：
    - service/chat/chat.py::_ensure_chat_session

    操作表/字段：
    - chat_sessions
      - 可能写入: session_id, user_id, title, last_domain, app_id
      - 若会话已存在，按 DAO 逻辑更新 title/last_domain/updated_at
    """
    with session_scope() as session:
        return ChatSessionsDAO.ensure_session(
            session=session,
            session_id=session_id,
            user_id=str(user_id),
            title=title,
            last_domain=last_domain,
            app_id=app_id,
        )


def insert_chat_run_task(
    *,
    session_id: str,
    task_id: str,
    user_id: int | str,
    status: int = 1,
    app_id: str = "default",
) -> None:
    """写入会话与运行任务(run_id/task_id)映射。

    调用入口：
    - service/chat/chat.py::_append_chat_run_task

    操作表/字段：
    - chat_run_tasks
      - 写入/更新: session_id, task_id, user_id, status, app_id, updated_at
      - 主键: (session_id, task_id)，重复写入走 upsert（刷新 updated_at）
    """
    with session_scope() as session:
        ChatRunTasksDAO.insert_run(
            session=session,
            session_id=session_id,
            task_id=task_id,
            user_id=str(user_id),
            status=status,
            app_id=app_id,
        )


def create_chat_message(
    *,
    session_id: str,
    role: str,
    content: str,
    domain_id: str | None = None,
    parent_id: int | None = None,
    tokens: int = 0,
    extra_info: dict[str, Any] | None = None,
    task_id: str | None = None,
) -> ChatMessage:
    """写入一条对话消息。

    调用入口：
    - service/chat/chat.py::_persist_user_message_on_start
    - service/chat/chat.py::_persist_assistant_reply

    操作表/字段：
    - chat_messages
      - 写入: session_id, task_id, role, content, domain_id, parent_id, tokens, extra_info
      - extra_info 常见内容:
        - run_id
        - decision_meta
        - generated_files
    """
    with session_scope() as session:
        return ChatMessagesDAO.create(
            session=session,
            session_id=session_id,
            role=role,
            content=content,
            domain_id=domain_id,
            parent_id=parent_id,
            tokens=tokens,
            extra_info=extra_info,
            task_id=task_id,
        )


def list_user_sessions(*, user_id: int | str, limit: int = 50, status: int = 1) -> list[ChatSession]:
    """按用户查询会话列表（通常用于左侧任务列表）。

    调用入口：
    - api/message.py::get_user_sessions

    操作表/字段：
    - chat_sessions
      - 读取过滤: user_id, status
      - 返回字段: session_id, title, last_domain, created_at, updated_at
    """
    with session_scope() as session:
        return ChatSessionsDAO.list_by_user(
            session=session,
            user_id=str(user_id),
            status=status,
            limit=limit,
        )


def count_user_sessions(*, user_id: int | str, status: int = 1) -> int:
    """统计用户会话数。

    调用入口：
    - api/message.py::get_user_sessions

    操作表/字段：
    - chat_sessions
      - 读取过滤: user_id, status
    """
    with session_scope() as session:
        return ChatSessionsDAO.count_by_user(
            session=session,
            user_id=str(user_id),
            status=status,
        )


def get_session_by_id(*, session_id: str) -> ChatSession | None:
    """按 session_id 查询会话（含权限判断所需用户信息）。"""
    with session_scope() as session:
        return ChatSessionsDAO.get_by_session_id(session=session, session_id=session_id)


def soft_delete_session(*, session_id: str, user_id: int | str) -> bool:
    """软删除会话，并清理该会话消息。

    调用入口：
    - api/message.py::delete_session

    操作表/字段：
    - chat_sessions
      - 更新: status=0
      - 过滤: session_id, user_id, status=1
    - chat_messages
      - 删除: session_id 对应的消息行
    """
    with session_scope() as session:
        return ChatSessionsDAO.soft_delete_by_session_id(
            session=session,
            session_id=session_id,
            user_id=str(user_id),
        )


def list_chat_messages_by_session(*, session_id: str, limit: int = 200) -> list[ChatMessage]:
    """查询会话消息历史（时间正序）。

    调用入口：
    - api/message.py::get_session_messages

    操作表/字段：
    - chat_messages
      - 读取过滤: session_id
      - 排序: created_at asc, message_id asc
      - 常用返回字段: role, content, task_id, extra_info, created_at
    """
    with session_scope() as session:
        return ChatMessagesDAO.list_by_session_id(
            session=session,
            session_id=session_id,
            limit=limit,
        )


def get_domain_by_id(domain_id: str) -> AgentDomain | None:
    """查询领域配置。

    调用入口：
    - service/chat/chat.py::_resolve_prompt_template / _build_domain_hint
    - service/chat/handlers/chat_domain_router.py::resolve_domain_for_chat

    操作表/字段：
    - agent_domains
      - 读取: domain_id, domain_name, routing_config, default_prompt_version, is_active
    """
    with session_scope() as session:
        return AgentDomainsDAO.get_by_domain_id(session, domain_id)


def list_active_domains() -> list[tuple[str, str, str | None]]:
    """查询当前可用领域列表（按优先级降序）。

    调用入口：
    - service/chat/handlers/chat_domain_router.py::_list_active_domains

    操作表/字段：
    - agent_domains
      - 读取过滤: is_active=True
      - 排序: priority desc, id asc
      - 返回: (domain_id, domain_name, description)
    """
    with session_scope() as session:
        result = session.execute(
            select(AgentDomain)
            .where(AgentDomain.is_active.is_(True))
            .order_by(AgentDomain.priority.desc(), AgentDomain.id.asc())
        )
        rows = list(result.scalars().all())
    return [(item.domain_id, item.domain_name, item.description) for item in rows]


def get_prompt_template_by_domain_version(domain_id: str, version: str) -> PromptTemplate | None:
    """按领域+版本查询 prompt 模板。

    调用入口：
    - service/chat/chat.py::_resolve_prompt_template

    操作表/字段：
    - prompt_templates
      - 读取过滤: domain_id, version
      - 返回字段常用: system_prompt, user_template, tools, mcp_servers
    """
    with session_scope() as session:
        return PromptTemplatesDAO.get_by_domain_version(session, domain_id, version)


def get_prompt_default_by_domain(domain_id: str) -> PromptTemplate | None:
    """查询某领域默认激活模板。

    调用入口：
    - service/chat/chat.py::_resolve_prompt_template

    操作表/字段：
    - prompt_templates
      - 读取过滤: domain_id, is_default=True, status='active'
      - 排序: updated_at desc
    """
    with session_scope() as session:
        return PromptTemplatesDAO.get_default_by_domain(session, domain_id)
