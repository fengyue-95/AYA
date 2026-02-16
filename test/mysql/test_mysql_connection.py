"""MySQL connectivity smoke test."""
from __future__ import annotations

from sqlalchemy import text

from test.mysql.mysql_test_base import MySQLDaoTestCase


class TestMySQLConnection(MySQLDaoTestCase):
    def test_connection(self) -> None:
        with self.engine.connect() as conn:
            value = conn.execute(text("SELECT 1")).scalar_one()
        self.assertEqual(value, 1)
