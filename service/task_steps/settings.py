"""Mongo settings for task-step persistence."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _clean(value: str | None) -> str:
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        return text[1:-1].strip()
    return text


def _truthy(value: str | None, default: bool = False) -> bool:
    text = _clean(value).lower()
    if not text:
        return default
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


@dataclass(frozen=True)
class TaskStepMongoSettings:
    enabled: bool
    uri: str
    host: str
    port: int
    user: str
    password: str
    database: str
    auth_source: str
    collection: str
    connect_timeout_ms: int
    server_selection_timeout_ms: int


def load_task_step_mongo_settings() -> TaskStepMongoSettings:
    mongo_enabled = _truthy(os.getenv("MONGO_ENABLED"), default=False)
    task_steps_enabled = _truthy(os.getenv("MONGO_TASK_STEPS_ENABLED"), default=mongo_enabled)
    host = _clean(os.getenv("MONGO_HOST")) or "127.0.0.1"
    port_text = _clean(os.getenv("MONGO_PORT")) or "27017"
    try:
        port = int(port_text)
    except Exception:
        port = 27017

    uri = _clean(os.getenv("MONGO_URI"))
    user = _clean(os.getenv("MONGO_USER"))
    password = _clean(os.getenv("MONGO_PASSWORD"))
    database = _clean(os.getenv("MONGO_DB")) or "aya"
    auth_source = _clean(os.getenv("MONGO_AUTH_SOURCE")) or "admin"
    collection = _clean(os.getenv("MONGO_TASK_STEPS_COLLECTION")) or "task_steps"

    try:
        connect_timeout_ms = int(_clean(os.getenv("MONGO_CONNECT_TIMEOUT_MS")) or "10000")
    except Exception:
        connect_timeout_ms = 10000
    try:
        server_selection_timeout_ms = int(
            _clean(os.getenv("MONGO_SERVER_SELECTION_TIMEOUT_MS")) or "10000"
        )
    except Exception:
        server_selection_timeout_ms = 10000

    return TaskStepMongoSettings(
        enabled=task_steps_enabled,
        uri=uri,
        host=host,
        port=port,
        user=user,
        password=password,
        database=database,
        auth_source=auth_source,
        collection=collection,
        connect_timeout_ms=max(1000, connect_timeout_ms),
        server_selection_timeout_ms=max(1000, server_selection_timeout_ms),
    )
