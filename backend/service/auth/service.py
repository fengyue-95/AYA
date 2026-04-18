"""Business logic helpers for authentication."""
from __future__ import annotations

from dataclasses import dataclass

from backend.service.auth.passwords import hash_password, verify_password
from backend.service.storage.mysql_auth_service import (
    get_invite_code_by_code,
    get_user_by_email,
    get_user_by_id,
    get_user_by_mobile,
    get_user_by_username,
    register_user_with_invite,
)


class AuthError(ValueError):
    """Base auth-domain error."""


class DuplicateMobileError(AuthError):
    """Raised when mobile already exists."""


class DuplicateEmailError(AuthError):
    """Raised when email already exists."""


class DuplicateUsernameError(AuthError):
    """Raised when username already exists."""


class InviteCodeNotFoundError(AuthError):
    """Raised when invite code does not exist."""


class InviteCodeDisabledError(AuthError):
    """Raised when invite code is disabled."""


class InviteCodeExhaustedError(AuthError):
    """Raised when invite code reaches its max usage."""


class InvalidCredentialsError(AuthError):
    """Raised when mobile/password is invalid."""


@dataclass(slots=True)
class AuthenticatedUser:
    id: int
    mobile: str
    email: str
    username: str
    status: int = 1


def _normalize_text(value: str) -> str:
    return str(value or "").strip()


def register_user(
    *,
    mobile: str,
    email: str,
    username: str,
    password: str,
    invite_code: str,
):
    mobile_text = _normalize_text(mobile)
    email_text = _normalize_text(email)
    username_text = _normalize_text(username)
    invite_code_text = _normalize_text(invite_code)

    if get_user_by_mobile(mobile_text) is not None:
        raise DuplicateMobileError("mobile already exists")
    if get_user_by_email(email_text) is not None:
        raise DuplicateEmailError("email already exists")
    if get_user_by_username(username_text) is not None:
        raise DuplicateUsernameError("username already exists")

    invite = get_invite_code_by_code(invite_code_text)
    if invite is None:
        raise InviteCodeNotFoundError("invite code not found")
    if int(invite.status) != 1:
        raise InviteCodeDisabledError("invite code disabled")
    if int(invite.used_count) >= int(invite.max_uses):
        raise InviteCodeExhaustedError("invite code exhausted")

    password_hash = hash_password(password)
    return register_user_with_invite(
        mobile=mobile_text,
        email=email_text,
        username=username_text,
        password_hash=password_hash,
        invite_code=invite_code_text,
    )


def authenticate_user(*, mobile: str, password: str):
    user = get_user_by_mobile(_normalize_text(mobile))
    if user is None or int(getattr(user, "status", 0) or 0) != 1:
        raise InvalidCredentialsError("invalid mobile or password")
    if not verify_password(password, str(getattr(user, "password_hash", "") or "")):
        raise InvalidCredentialsError("invalid mobile or password")
    return user


def get_authenticated_user(user_id: int):
    user = get_user_by_id(int(user_id))
    if user is None or int(getattr(user, "status", 0) or 0) != 1:
        return None
    return user

