"""Unified FastAPI application entrypoint."""
from __future__ import annotations

from fastapi import FastAPI

from backend.api.auth import router as auth_router
from backend.api.browser_hitl import router as browser_hitl_router
from backend.api.chat import router as chat_router
from backend.api.files import router as files_router
from backend.api.mcp import router as mcp_router
from backend.api.core_ws import router as core_ws_router
from backend.api.message import router as message_router
from backend.api.session import router as session_router

app = FastAPI(
    title="aya-api",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.include_router(auth_router, prefix="/api")
app.include_router(session_router, prefix="/api")
app.include_router(chat_router, prefix="/api")
app.include_router(message_router, prefix="/api")
app.include_router(core_ws_router, prefix="/api")
app.include_router(browser_hitl_router, prefix="/api")
app.include_router(files_router, prefix="/api")
app.include_router(mcp_router, prefix="/api")
