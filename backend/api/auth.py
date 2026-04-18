"""Authentication APIs."""
from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from backend.api.auth_deps import get_current_user_from_request
from backend.service.auth.service import (
    AuthError,
    DuplicateEmailError,
    DuplicateMobileError,
    DuplicateUsernameError,
    InvalidCredentialsError,
    authenticate_user,
    register_user,
)
from backend.service.auth.session_cookie import build_auth_cookie_value, get_auth_cookie_name

router = APIRouter()


class RegisterRequest(BaseModel):
    mobile: str = Field(min_length=1)
    email: str = Field(min_length=1)
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)
    invite_code: str = Field(min_length=1)


class LoginRequest(BaseModel):
    mobile: str = Field(min_length=1)
    password: str = Field(min_length=1)


class AuthUserResponse(BaseModel):
    id: int
    mobile: str
    email: str
    username: str


class RegisterResponse(BaseModel):
    success: bool = True
    message: str


class LogoutResponse(BaseModel):
    success: bool = True


def _cookie_secure() -> bool:
    return str(os.getenv("AUTH_COOKIE_SECURE", "0") or "0").lower() in {"1", "true", "yes"}


def _set_auth_cookie(response: Response, user_id: int) -> None:
    response.set_cookie(
        get_auth_cookie_name(),
        build_auth_cookie_value(user_id),
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(),
        path="/",
    )


def _clear_auth_cookie(response: Response) -> None:
    response.set_cookie(
        get_auth_cookie_name(),
        "",
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(),
        path="/",
        max_age=0,
    )


@router.post("/auth/register", response_model=RegisterResponse)
def post_register(payload: RegisterRequest) -> RegisterResponse:
    try:
        register_user(
            mobile=payload.mobile,
            email=payload.email,
            username=payload.username,
            password=payload.password,
            invite_code=payload.invite_code,
        )
    except (DuplicateMobileError, DuplicateEmailError, DuplicateUsernameError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except AuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return RegisterResponse(message="注册成功，请登录")


@router.post("/auth/login", response_model=AuthUserResponse)
def post_login(payload: LoginRequest, response: Response) -> AuthUserResponse:
    try:
        user = authenticate_user(mobile=payload.mobile, password=payload.password)
    except InvalidCredentialsError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    _set_auth_cookie(response, int(user.id))
    return AuthUserResponse(id=int(user.id), mobile=user.mobile, email=user.email, username=user.username)


@router.post("/auth/logout", response_model=LogoutResponse)
def post_logout(response: Response) -> LogoutResponse:
    _clear_auth_cookie(response)
    return LogoutResponse()


@router.get("/auth/me", response_model=AuthUserResponse)
def get_me(request: Request) -> AuthUserResponse:
    user = get_current_user_from_request(request)
    return AuthUserResponse(id=int(user.id), mobile=user.mobile, email=user.email, username=user.username)
