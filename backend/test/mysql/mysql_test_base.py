"""Shared MySQL DAO test setup."""
from __future__ import annotations

import os
import unittest
from urllib.parse import quote_plus

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.service.storage.mysql_dao.db import Base
from backend.service.storage.mysql_dao import agent_domains_dao, auth_dao, prompt_templates_dao  # noqa: F401

load_dotenv()

def _get_env(name: str, fallback: str | None = None, default: str | None = None) -> str:
    value = os.getenv(name)
    if value:
        return value
    if fallback:
        return os.getenv(fallback, default or "")
    return default or ""


def _build_test_dsn() -> str:
    direct = _get_env("MYSQL_TEST_DSN", "MYSQL_DSN")
    if direct:
        return direct

    user = _get_env("MYSQL_TEST_USER", "MYSQL_USER")
    password = _get_env("MYSQL_TEST_PASSWORD", "MYSQL_PASSWORD", "")
    host = _get_env("MYSQL_TEST_HOST", "MYSQL_HOST", "127.0.0.1")
    port = _get_env("MYSQL_TEST_PORT", "MYSQL_PORT", "3306")
    database = _get_env("MYSQL_TEST_DB", "MYSQL_DB")
    charset = _get_env("MYSQL_TEST_CHARSET", "MYSQL_CHARSET", "utf8mb4")

    if not user or not database:
        return ""

    user_enc = quote_plus(user)
    password_enc = quote_plus(password) if password else ""
    auth = f"{user_enc}:{password_enc}" if password_enc else user_enc
    return f"mysql+pymysql://{auth}@{host}:{port}/{database}?charset={charset}"


class MySQLDaoTestCase(unittest.TestCase):
    """Base class for MySQL DAO tests."""

    engine = None
    Session = None
    allow_write = False
    allow_destructive = False

    @classmethod
    def setUpClass(cls) -> None:
        dsn = _build_test_dsn()
        if not dsn:
            raise unittest.SkipTest(
                "Set MYSQL_TEST_DSN or MYSQL_TEST_USER/MYSQL_TEST_DB to run MySQL tests."
            )
        cls.allow_write = os.getenv("MYSQL_TEST_ALLOW_WRITE", "0").lower() in {
            "1",
            "true",
            "yes",
        }
        cls.allow_destructive = os.getenv("MYSQL_TEST_ALLOW_DESTRUCTIVE", "0").lower() in {
            "1",
            "true",
            "yes",
        }
        cls.engine = create_engine(dsn, pool_pre_ping=True, future=True)
        if cls.allow_destructive:
            Base.metadata.drop_all(cls.engine)
            Base.metadata.create_all(cls.engine)
        cls.Session = sessionmaker(bind=cls.engine, expire_on_commit=False, autoflush=False)

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.engine is None:
            return
        if cls.allow_destructive:
            Base.metadata.drop_all(cls.engine)
        cls.engine.dispose()

    def require_write(self) -> None:
        if not self.allow_write:
            raise unittest.SkipTest(
                "Write tests disabled. Set MYSQL_TEST_ALLOW_WRITE=1 to enable."
            )
