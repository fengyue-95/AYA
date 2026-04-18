"""Storage service wrappers for auth data."""
from __future__ import annotations

from backend.service.storage.mysql_dao.auth_dao import InviteCode, InviteCodeUsagesDAO, InviteCodesDAO, User, UsersDAO
from backend.service.storage.mysql_dao.db import session_scope


def get_user_by_id(user_id: int) -> User | None:
    with session_scope() as session:
        return UsersDAO.get_by_id(session, user_id)


def get_user_by_mobile(mobile: str) -> User | None:
    with session_scope() as session:
        return UsersDAO.get_by_mobile(session, mobile)


def get_user_by_email(email: str) -> User | None:
    with session_scope() as session:
        return UsersDAO.get_by_email(session, email)


def get_user_by_username(username: str) -> User | None:
    with session_scope() as session:
        return UsersDAO.get_by_username(session, username)


def get_invite_code_by_code(code: str) -> InviteCode | None:
    with session_scope() as session:
        return InviteCodesDAO.get_by_code(session, code)


def register_user_with_invite(
    *,
    mobile: str,
    email: str,
    username: str,
    password_hash: str,
    invite_code: str,
) -> User:
    with session_scope() as session:
        invite = InviteCodesDAO.get_by_code_for_update(session, invite_code)
        if invite is None:
            raise ValueError("invite code not found")
        if int(invite.status) != 1:
            raise ValueError("invite code disabled")
        if int(invite.used_count) >= int(invite.max_uses):
            raise ValueError("invite code exhausted")

        user = UsersDAO.create(
            session,
            mobile=mobile,
            email=email,
            username=username,
            password_hash=password_hash,
            status=1,
        )
        InviteCodeUsagesDAO.create(
            session,
            invite_code_id=invite.id,
            invite_code=invite.code,
            user_id=user.id,
        )
        InviteCodesDAO.increment_used_count(session, invite.id)
        return user

