"""任务相关 API。"""
from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError

from dao.chat_dao import ChatSessionsDAO
from dao.db import dispose_engine, session_scope

router = APIRouter()
logger = logging.getLogger(__name__)


def _is_lost_connection(exc: OperationalError) -> bool:
    text = str(exc).lower()
    return (
        "lost connection" in text
        or "(2013" in text
        or "(2006" in text
        or "server has gone away" in text
    )


class CreateSessionRequest(BaseModel):
    """新建会话请求。"""

    user_id: int = Field(
        default=19950617,
        description="用户 ID，后端默认 19950617（long）。",
    )


class CreateSessionResponse(BaseModel):
    """新建会话响应。"""

    session_id: str = Field(description="会话 ID（UUID 字符串）")
    user_id: int = Field(description="用户 ID（long）")


@router.post("/sessions", response_model=CreateSessionResponse)
def create_session(payload: CreateSessionRequest) -> CreateSessionResponse:
    """创建一个新的会话，返回 UUID。"""
    session_id = str(uuid.uuid4())
    for attempt in range(2):
        try:
            with session_scope() as session:
                ChatSessionsDAO.create(
                    session=session,
                    session_id=session_id,
                    user_id=str(payload.user_id),
                    title="新任务",
                    app_id="default",
                )
            break
        except OperationalError as exc:
            if attempt == 0 and _is_lost_connection(exc):
                try:
                    dispose_engine()
                except Exception:
                    pass
                logger.warning(
                    "create chat session db lost connection, retry once: session_id=%s user_id=%s err=%s",
                    session_id,
                    payload.user_id,
                    exc,
                )
                continue
            # 兜底：即使 DB 写入失败也先返回 session_id，不阻塞前端会话创建
            logger.warning("create chat session persisted failed: %s", exc)
            break
        except Exception as exc:
            logger.warning("create chat session persisted failed: %s", exc)
            break
    return CreateSessionResponse(session_id=session_id, user_id=payload.user_id)
