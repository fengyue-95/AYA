"""DAO and ORM model for prompt_templates."""
from __future__ import annotations

from typing import Any, Iterable

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    JSON,
    String,
    Text,
    UniqueConstraint,
    delete,
    func,
    select,
    update,
)
from sqlalchemy.orm import Mapped, Session, mapped_column

from backend.service.storage.mysql_dao.db import Base


class PromptTemplate(Base):
    """ORM model for prompt_templates."""

    __tablename__ = "prompt_templates"
    __table_args__ = (
        UniqueConstraint("domain_id", "version", name="uq_prompt_templates_domain_version"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    domain_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("agent_domains.domain_id"), nullable=False, index=True
    )
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    template_name: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    user_template: Mapped[str] = mapped_column(Text, nullable=False)
    tools: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    mcp_servers: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    config_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[DateTime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class PromptTemplatesDAO:
    """DAO for CRUD and batch operations on prompt_templates."""

    @staticmethod
    def create(
        session: Session,
        domain_id: str,
        version: str,
        system_prompt: str,
        user_template: str,
        template_name: str = "default",
        status: str = "active",
        is_default: bool = False,
        tools: list[str] | None = None,
        mcp_servers: list[str] | None = None,
        config_json: dict[str, Any] | None = None,
    ) -> PromptTemplate:
        template = PromptTemplate(
            domain_id=domain_id,
            version=version,
            template_name=template_name,
            status=status,
            is_default=is_default,
            system_prompt=system_prompt,
            user_template=user_template,
            tools=tools,
            mcp_servers=mcp_servers,
            config_json=config_json,
        )
        session.add(template)
        session.flush()
        return template

    @staticmethod
    def get_by_id(session: Session, template_pk: int) -> PromptTemplate | None:
        return session.execute(
            select(PromptTemplate).where(PromptTemplate.id == template_pk)
        ).scalar_one_or_none()

    @staticmethod
    def get_by_domain_version(
        session: Session, domain_id: str, version: str
    ) -> PromptTemplate | None:
        return session.execute(
            select(PromptTemplate)
            .where(PromptTemplate.domain_id == domain_id)
            .where(PromptTemplate.version == version)
        ).scalar_one_or_none()

    @staticmethod
    def get_default_by_domain(
        session: Session, domain_id: str
    ) -> PromptTemplate | None:
        return session.execute(
            select(PromptTemplate)
            .where(PromptTemplate.domain_id == domain_id)
            .where(PromptTemplate.is_default.is_(True))
            .where(PromptTemplate.status == "active")
            .order_by(PromptTemplate.updated_at.desc())
            .limit(1)
        ).scalar_one_or_none()

    @staticmethod
    def list_by_domain_ids(
        session: Session, domain_ids: Iterable[str]
    ) -> list[PromptTemplate]:
        domain_ids = list(domain_ids)
        if not domain_ids:
            return []
        result = session.execute(
            select(PromptTemplate).where(PromptTemplate.domain_id.in_(domain_ids))
        )
        return list(result.scalars().all())

    @staticmethod
    def update_by_domain_version(
        session: Session, domain_id: str, version: str, **fields
    ) -> int:
        if not fields:
            return 0
        result = session.execute(
            update(PromptTemplate)
            .where(PromptTemplate.domain_id == domain_id)
            .where(PromptTemplate.version == version)
            .values(**fields)
        )
        return result.rowcount or 0

    @staticmethod
    def delete_by_domain_version(
        session: Session, domain_id: str, version: str
    ) -> int:
        result = session.execute(
            delete(PromptTemplate)
            .where(PromptTemplate.domain_id == domain_id)
            .where(PromptTemplate.version == version)
        )
        return result.rowcount or 0
