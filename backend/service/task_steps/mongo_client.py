"""MongoDB client bootstrap for task-step persistence."""
from __future__ import annotations

import logging
from functools import lru_cache
from urllib.parse import quote_plus

from backend.service.task_steps.settings import TaskStepMongoSettings, load_task_step_mongo_settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_task_step_mongo_client():
    """Return a lazy MongoClient or None when disabled/unavailable."""
    settings = load_task_step_mongo_settings()
    if not settings.enabled:
        return None
    try:
        from pymongo import MongoClient  # type: ignore
    except Exception as exc:
        logger.warning("task_steps mongo disabled: pymongo import failed: %s", exc)
        return None

    dsn = _build_dsn(settings)
    try:
        return MongoClient(
            dsn,
            connectTimeoutMS=settings.connect_timeout_ms,
            serverSelectionTimeoutMS=settings.server_selection_timeout_ms,
            retryWrites=True,
        )
    except Exception as exc:
        logger.warning("task_steps mongo client init failed: %s", exc)
        return None


def _build_dsn(settings: TaskStepMongoSettings) -> str:
    if settings.uri:
        return settings.uri
    auth = ""
    if settings.user:
        user = quote_plus(settings.user)
        if settings.password:
            pwd = quote_plus(settings.password)
            auth = f"{user}:{pwd}@"
        else:
            auth = f"{user}@"
    return (
        f"mongodb://{auth}{settings.host}:{settings.port}/"
        f"?authSource={quote_plus(settings.auth_source)}"
    )
