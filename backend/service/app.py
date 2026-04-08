"""Unified FastAPI application entrypoint."""
from __future__ import annotations

from fastapi import FastAPI

from api.auth import router as auth_router
from api.browser_hitl import router as browser_hitl_router
from api.chat import router as chat_router
from api.files import router as files_router
from api.mcp import router as mcp_router
from api.manus_ws import router as manus_ws_router
from api.message import router as message_router
from api.session import router as session_router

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
app.include_router(manus_ws_router, prefix="/api")
app.include_router(browser_hitl_router, prefix="/api")
app.include_router(files_router, prefix="/api")
app.include_router(mcp_router, prefix="/api")
