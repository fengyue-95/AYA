"""Database configuration and session management."""
from __future__ import annotations

import os
from contextlib import contextmanager
from functools import lru_cache
from typing import Iterator
from urllib.parse import quote_plus

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """SQLAlchemy declarative base."""


def _build_mysql_dsn() -> str:
    user = os.getenv("MYSQL_USER", "root")
    password = os.getenv("MYSQL_PASSWORD", "19950617")
    host = os.getenv("MYSQL_HOST", "192.168.1.25")
    port = os.getenv("MYSQL_PORT", "3306")
    database = os.getenv("MYSQL_DB", "aya")
    charset = os.getenv("MYSQL_CHARSET", "utf8mb4")

    user_enc = quote_plus(user)
    password_enc = quote_plus(password) if password else ""
    auth = f"{user_enc}:{password_enc}" if password_enc else user_enc
    return f"mysql+pymysql://{auth}@{host}:{port}/{database}?charset={charset}"


@lru_cache(maxsize=1)
def get_engine():
    """Create (or reuse) the SQLAlchemy engine."""
    return create_engine(
        _build_mysql_dsn(),
        pool_pre_ping=True,
        future=True,
    )


SessionLocal = sessionmaker(bind=get_engine(), expire_on_commit=False, autoflush=False)


@contextmanager
def session_scope() -> Iterator[Session]:
    """Provide a transactional scope around a series of operations."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db() -> None:
    """Initialize tables using SQLAlchemy metadata."""
    # Import models so they are registered on the Base metadata.
    from dao import agent_domains_dao, chat_dao, prompt_templates_dao  # noqa: F401

    Base.metadata.create_all(get_engine())
