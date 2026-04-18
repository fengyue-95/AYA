"""Database configuration and session management."""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Iterator
from urllib.parse import quote_plus

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# 尽早加载仓库根目录 .env，避免在模块导入时就创建引擎却读到默认值。
REPO_ROOT = Path(__file__).resolve().parents[4]
load_dotenv(REPO_ROOT / ".env", override=False)


class Base(DeclarativeBase):
    """SQLAlchemy declarative base."""


logger = logging.getLogger(__name__)


def _is_running_in_container() -> bool:
    """判断当前进程是否运行在容器内。"""
    if Path("/.dockerenv").exists():
        return True
    cgroup_path = Path("/proc/1/cgroup")
    if cgroup_path.exists():
        try:
            text = cgroup_path.read_text(encoding="utf-8", errors="ignore")
            return "docker" in text or "kubepods" in text
        except OSError:
            return False
    return False


def _resolve_mysql_host(raw_host: str) -> str:
    """归一化 MySQL 主机。

    说明：
    - `host.docker.internal` 主要用于“容器访问宿主机”；
    - 本机（非容器）直接调试时该地址在部分环境会出现能连端口但查询断连（2013）；
    - 因此在非容器场景自动回退到 `127.0.0.1`，降低 PyCharm 本地调试踩坑概率。
    """
    host = str(raw_host or "").strip() or "127.0.0.1"
    if host == "host.docker.internal" and not _is_running_in_container():
        logger.warning(
            "MYSQL_HOST=host.docker.internal detected outside container; fallback to 127.0.0.1 for local debug stability"
        )
        return "127.0.0.1"
    return host


def _build_mysql_dsn() -> str:
    user = os.getenv("MYSQL_USER", "root")
    password = os.getenv("MYSQL_PASSWORD", "19950617")
    host = _resolve_mysql_host(os.getenv("MYSQL_HOST", "127.0.0.1"))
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
    # 默认 300s 回收连接，降低拿到被服务端回收连接（2006/2013）的概率。
    pool_recycle = int(os.getenv("MYSQL_POOL_RECYCLE", "300"))
    pool_timeout = int(os.getenv("MYSQL_POOL_TIMEOUT", "30"))
    pool_size = int(os.getenv("MYSQL_POOL_SIZE", "5"))
    max_overflow = int(os.getenv("MYSQL_MAX_OVERFLOW", "10"))
    connect_timeout = int(os.getenv("MYSQL_CONNECT_TIMEOUT", "10"))
    read_timeout = int(os.getenv("MYSQL_READ_TIMEOUT", "30"))
    write_timeout = int(os.getenv("MYSQL_WRITE_TIMEOUT", "30"))
    return create_engine(
        _build_mysql_dsn(),
        pool_pre_ping=True,
        pool_recycle=pool_recycle,
        pool_timeout=pool_timeout,
        pool_size=pool_size,
        max_overflow=max_overflow,
        connect_args={
            "connect_timeout": connect_timeout,
            "read_timeout": read_timeout,
            "write_timeout": write_timeout,
        },
        future=True,
    )


SessionLocal = sessionmaker(bind=get_engine(), expire_on_commit=False, autoflush=False)


def dispose_engine() -> None:
    """主动释放连接池中的底层连接。

    用于出现 2006/2013 等断连错误时的自愈：
    - 丢弃已有失效连接
    - 下次 checkout 会重新建连
    """
    get_engine().dispose()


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
    from backend.service.storage.mysql_dao import (  # noqa: F401
        agent_domains_dao,
        auth_dao,
        chat_dao,
        prompt_templates_dao,
    )

    Base.metadata.create_all(get_engine())
