from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.service.storage.mysql_dao.auth_dao import InviteCodeUsagesDAO, InviteCodesDAO, UsersDAO
from test.mysql.mysql_test_base import MySQLDaoTestCase


class TestAuthDAO(MySQLDaoTestCase):
    def setUp(self) -> None:
        self.session = self.Session()

    def tearDown(self) -> None:
        self.session.rollback()
        self.session.close()

    def test_create_and_get_user(self) -> None:
        self.require_write()
        created = UsersDAO.create(
            self.session,
            mobile="13800138000",
            email="alice@example.com",
            username="alice",
            password_hash="hash",
            status=1,
        )
        self.session.commit()

        fetched = UsersDAO.get_by_mobile(self.session, "13800138000")
        self.assertIsNotNone(created.id)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.username, "alice")

    def test_increment_invite_code_usage(self) -> None:
        self.require_write()
        invite = InviteCodesDAO.create(
            self.session,
            code="AYA-001",
            max_uses=3,
            used_count=0,
            status=1,
        )
        user = UsersDAO.create(
            self.session,
            mobile="13800138000",
            email="alice@example.com",
            username="alice",
            password_hash="hash",
            status=1,
        )
        self.session.commit()

        InviteCodeUsagesDAO.create(
            self.session,
            invite_code_id=invite.id,
            invite_code=invite.code,
            user_id=user.id,
        )
        InviteCodesDAO.increment_used_count(self.session, invite.id)
        self.session.commit()

        fetched = InviteCodesDAO.get_by_code(self.session, "AYA-001")
        self.assertEqual(fetched.used_count, 1)
