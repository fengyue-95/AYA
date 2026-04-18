"""DAO and ORM models for users and invite codes."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Integer, String, func, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from backend.service.storage.mysql_dao.db import Base


class User(Base):
    """ORM model for users."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    mobile: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class InviteCode(Base):
    """ORM model for invite_codes."""

    __tablename__ = "invite_codes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False)
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class InviteCodeUsage(Base):
    """ORM model for invite_code_usages."""

    __tablename__ = "invite_code_usages"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    invite_code_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    invite_code: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    used_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class UsersDAO:
    """DAO for users."""

    @staticmethod
    def create(
        session: Session,
        *,
        mobile: str,
        email: str,
        username: str,
        password_hash: str,
        status: int = 1,
    ) -> User:
        entity = User(
            mobile=str(mobile or "").strip(),
            email=str(email or "").strip(),
            username=str(username or "").strip(),
            password_hash=str(password_hash or ""),
            status=int(status),
        )
        session.add(entity)
        session.flush()
        return entity

    @staticmethod
    def get_by_id(session: Session, user_id: int) -> User | None:
        return session.get(User, int(user_id))

    @staticmethod
    def get_by_mobile(session: Session, mobile: str) -> User | None:
        stmt = select(User).where(User.mobile == str(mobile or "").strip())
        return session.execute(stmt).scalar_one_or_none()

    @staticmethod
    def get_by_email(session: Session, email: str) -> User | None:
        stmt = select(User).where(User.email == str(email or "").strip())
        return session.execute(stmt).scalar_one_or_none()

    @staticmethod
    def get_by_username(session: Session, username: str) -> User | None:
        stmt = select(User).where(User.username == str(username or "").strip())
        return session.execute(stmt).scalar_one_or_none()


class InviteCodesDAO:
    """DAO for invite_codes."""

    @staticmethod
    def create(
        session: Session,
        *,
        code: str,
        max_uses: int,
        used_count: int = 0,
        status: int = 1,
    ) -> InviteCode:
        entity = InviteCode(
            code=str(code or "").strip(),
            max_uses=int(max_uses),
            used_count=int(used_count),
            status=int(status),
        )
        session.add(entity)
        session.flush()
        return entity

    @staticmethod
    def get_by_code(session: Session, code: str) -> InviteCode | None:
        stmt = select(InviteCode).where(InviteCode.code == str(code or "").strip())
        return session.execute(stmt).scalar_one_or_none()

    @staticmethod
    def get_by_code_for_update(session: Session, code: str) -> InviteCode | None:
        stmt = (
            select(InviteCode)
            .where(InviteCode.code == str(code or "").strip())
            .with_for_update()
        )
        return session.execute(stmt).scalar_one_or_none()

    @staticmethod
    def increment_used_count(session: Session, invite_code_id: int) -> int:
        result = session.execute(
            update(InviteCode)
            .where(InviteCode.id == int(invite_code_id))
            .values(used_count=InviteCode.used_count + 1, updated_at=func.now())
        )
        return int(result.rowcount or 0)


class InviteCodeUsagesDAO:
    """DAO for invite_code_usages."""

    @staticmethod
    def create(
        session: Session,
        *,
        invite_code_id: int,
        invite_code: str,
        user_id: int,
    ) -> InviteCodeUsage:
        entity = InviteCodeUsage(
            invite_code_id=int(invite_code_id),
            invite_code=str(invite_code or "").strip(),
            user_id=int(user_id),
        )
        session.add(entity)
        session.flush()
        return entity

