"""DAO and ORM models for chat_sessions / chat_messages."""
from __future__ import annotations

import random
import time
from typing import Any, Iterable

from sqlalchemy import BigInteger, DateTime, Index, Integer, JSON, String, Text, delete, func, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from backend.service.storage.mysql_dao.db import Base


class ChatSession(Base):
    """ORM model for chat_sessions."""

    __tablename__ = "chat_sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_domain: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    app_id: Mapped[str] = mapped_column(String(32), nullable=False, default="default")
    created_at: Mapped[DateTime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ChatMessage(Base):
    """ORM model for chat_messages."""

    __tablename__ = "chat_messages"

    message_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    domain_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    parent_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    extra_info: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[DateTime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class ChatRunTask(Base):
    """ORM model for chat_run_tasks."""

    __tablename__ = "chat_run_tasks"
    __table_args__ = (
        Index("idx_chat_run_tasks_session_updated", "session_id", "updated_at"),
        Index("idx_chat_run_tasks_user_created", "user_id", "created_at"),
    )

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    app_id: Mapped[str] = mapped_column(String(32), nullable=False, default="default")
    created_at: Mapped[DateTime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


def _generate_message_id() -> int:
    """生成 message_id（雪花风格：毫秒时间 + 12bit 随机尾缀）。"""
    # 说明：不依赖外部雪花服务，保证在单机/多线程下大概率唯一
    millis = int(time.time() * 1000)
    suffix = random.randint(0, 4095)
    return (millis << 12) | suffix


class ChatSessionsDAO:
    """DAO for chat_sessions."""

    @staticmethod
    def get_by_session_id(session: Session, session_id: str) -> ChatSession | None:
        return session.execute(
            select(ChatSession).where(ChatSession.session_id == session_id)
        ).scalar_one_or_none()

    @staticmethod
    def count_by_user(
        session: Session,
        user_id: str,
        status: int = 1,
    ) -> int:
        return int(
            session.execute(
                select(func.count(ChatSession.session_id)).where(
                    ChatSession.user_id == user_id,
                    ChatSession.status == status,
                )
            ).scalar_one()
            or 0
        )

    @staticmethod
    def list_by_user(
        session: Session,
        user_id: str,
        status: int = 1,
        limit: int = 50,
    ) -> list[ChatSession]:
        stmt = (
            select(ChatSession)
            .where(ChatSession.user_id == user_id, ChatSession.status == status)
            .order_by(ChatSession.created_at.desc())
            .limit(limit)
        )
        return list(session.execute(stmt).scalars().all())

    @staticmethod
    def create(
        session: Session,
        session_id: str,
        user_id: str,
        title: str | None = None,
        last_domain: str | None = None,
        status: int = 1,
        app_id: str = "default",
    ) -> ChatSession:
        entity = ChatSession(
            session_id=session_id,
            user_id=user_id,
            title=title,
            last_domain=last_domain,
            status=status,
            app_id=app_id,
        )
        session.add(entity)
        session.flush()
        return entity

    @staticmethod
    def ensure_session(
        session: Session,
        session_id: str,
        user_id: str,
        title: str | None = None,
        last_domain: str | None = None,
        app_id: str = "default",
    ) -> ChatSession:
        """确保会话存在，若不存在则创建；若存在则必要时更新。"""
        # 1) 不存在：创建
        existing = ChatSessionsDAO.get_by_session_id(session, session_id)
        if existing is None:
            return ChatSessionsDAO.create(
                session=session,
                session_id=session_id,
                user_id=user_id,
                title=title,
                last_domain=last_domain,
                app_id=app_id,
            )

        # 2) 已存在会话：仅在 title 为空时补齐；last_domain 有值就更新
        updates: dict[str, Any] = {}
        if title and not existing.title:
            updates["title"] = title
        if last_domain:
            updates["last_domain"] = last_domain
        if updates:
            session.execute(
                update(ChatSession)
                .where(ChatSession.session_id == session_id)
                .values(**updates)
            )
        return existing

    @staticmethod
    def soft_delete_by_session_id(
        session: Session,
        session_id: str,
        user_id: str,
    ) -> bool:
        """软删除会话，并清理消息记录。"""
        result = session.execute(
            update(ChatSession)
            .where(
                ChatSession.session_id == session_id,
                ChatSession.user_id == user_id,
                ChatSession.status == 1,
            )
            .values(status=0)
        )
        deleted = (result.rowcount or 0) > 0
        if deleted:
            session.execute(
                delete(ChatMessage).where(ChatMessage.session_id == session_id)
            )
        return deleted


class ChatMessagesDAO:
    """DAO for chat_messages."""

    @staticmethod
    def create(
        session: Session,
        session_id: str,
        role: str,
        content: str,
        domain_id: str | None = None,
        parent_id: int | None = None,
        tokens: int = 0,
        extra_info: dict[str, Any] | None = None,
        task_id: str | None = None,
    ) -> ChatMessage:
        entity = ChatMessage(
            message_id=_generate_message_id(),
            session_id=session_id,
            task_id=(str(task_id).strip() if task_id is not None else None),
            role=role,
            content=content,
            domain_id=domain_id,
            parent_id=parent_id,
            tokens=tokens,
            extra_info=extra_info,
        )
        session.add(entity)
        return entity

    @staticmethod
    def create_many(session: Session, items: Iterable[ChatMessage]) -> None:
        session.add_all(list(items))

    @staticmethod
    def list_by_session_id(
        session: Session,
        session_id: str,
        limit: int = 200,
    ) -> list[ChatMessage]:
        """按会话查询消息列表（时间正序）。"""
        stmt = (
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.asc(), ChatMessage.message_id.asc())
            .limit(limit)
        )
        return list(session.execute(stmt).scalars().all())


class ChatRunTasksDAO:
    """DAO for chat_run_tasks."""

    @staticmethod
    def insert_run(
        session: Session,
        *,
        session_id: str,
        task_id: str,
        user_id: str,
        status: int = 1,
        app_id: str = "default",
    ) -> None:
        """Append one run-task mapping row.

        约束：
        - 表主键应为 (session_id, task_id)，从而支持同一 session 多 run 历史。
        - 若重复写入同一 (session_id, task_id)，仅刷新 updated_at，保持幂等。
        """
        stmt = mysql_insert(ChatRunTask).values(
            session_id=str(session_id or "").strip(),
            task_id=str(task_id or "").strip(),
            user_id=str(user_id or "").strip(),
            status=int(status),
            app_id=str(app_id or "default").strip() or "default",
        )
        stmt = stmt.on_duplicate_key_update(
            user_id=stmt.inserted.user_id,
            status=stmt.inserted.status,
            app_id=stmt.inserted.app_id,
            updated_at=func.now(),
        )
        session.execute(stmt)
