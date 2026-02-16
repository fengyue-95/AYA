"""DAO and ORM model for agent_domains."""
from __future__ import annotations

from typing import Iterable

from sqlalchemy import BigInteger, Boolean, Integer, String, delete, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from dao.db import Base


class AgentDomain(Base):
    """ORM model for agent_domains."""

    __tablename__ = "agent_domains"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    domain_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    domain_name: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class AgentDomainsDAO:
    """DAO for CRUD and batch operations on agent_domains."""

    @staticmethod
    def create(
        session: Session,
        domain_id: str,
        domain_name: str,
        is_active: bool = True,
        priority: int = 0,
    ) -> AgentDomain:
        domain = AgentDomain(
            domain_id=domain_id,
            domain_name=domain_name,
            is_active=is_active,
            priority=priority,
        )
        session.add(domain)
        session.flush()
        return domain

    @staticmethod
    def get_by_id(session: Session, domain_pk: int) -> AgentDomain | None:
        return session.execute(
            select(AgentDomain).where(AgentDomain.id == domain_pk)
        ).scalar_one_or_none()

    @staticmethod
    def get_by_domain_id(session: Session, domain_id: str) -> AgentDomain | None:
        return session.execute(
            select(AgentDomain).where(AgentDomain.domain_id == domain_id)
        ).scalar_one_or_none()

    @staticmethod
    def list_by_domain_ids(
        session: Session, domain_ids: Iterable[str]
    ) -> list[AgentDomain]:
        domain_ids = list(domain_ids)
        if not domain_ids:
            return []
        result = session.execute(
            select(AgentDomain).where(AgentDomain.domain_id.in_(domain_ids))
        )
        return list(result.scalars().all())

    @staticmethod
    def update_by_domain_id(
        session: Session, domain_id: str, **fields
    ) -> int:
        if not fields:
            return 0
        result = session.execute(
            update(AgentDomain)
            .where(AgentDomain.domain_id == domain_id)
            .values(**fields)
        )
        return result.rowcount or 0

    @staticmethod
    def delete_by_domain_id(session: Session, domain_id: str) -> int:
        result = session.execute(
            delete(AgentDomain).where(AgentDomain.domain_id == domain_id)
        )
        return result.rowcount or 0
