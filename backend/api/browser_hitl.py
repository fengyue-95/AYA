"""Browser HITL APIs."""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from backend.service.browser_hitl import manager

router = APIRouter(prefix="/browser-hitl", tags=["browser-hitl"])


class CreateSessionRequest(BaseModel):
    task: str = Field(min_length=1, description="Natural language task for browser HITL")


class SessionActionResponse(BaseModel):
    ok: bool
    session: dict[str, Any]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/config")
async def get_config() -> dict[str, str]:
    novnc_url = os.getenv(
        "BROWSER_HITL_NOVNC_URL",
        "http://localhost:6080/vnc.html?autoconnect=true&resize=scale&view_only=0",
    )
    return {"novnc_url": novnc_url}


@router.get("/sessions")
async def list_sessions() -> list[dict[str, Any]]:
    return await manager.list()


@router.post("/sessions", response_model=SessionActionResponse)
async def create_session(request: CreateSessionRequest) -> SessionActionResponse:
    session = await manager.create(request.task)
    session.worker = asyncio.create_task(manager.run_agent(session))
    return SessionActionResponse(ok=True, session=session.to_dict())


@router.get("/sessions/{session_id}")
async def get_session(session_id: str) -> dict[str, Any]:
    session = await manager.get(session_id)
    return session.to_dict()


@router.post("/sessions/{session_id}/pause_for_human", response_model=SessionActionResponse)
async def pause_for_human(session_id: str) -> SessionActionResponse:
    session = await manager.get(session_id)
    if session.status in {"done", "failed", "stopped"}:
        raise HTTPException(status_code=400, detail=f"Cannot pause a {session.status} session")
    session.human_mode = True
    session.updated_at = _utc_now_iso()
    await manager.transition(session, "waiting_human", "human verification requested")
    return SessionActionResponse(ok=True, session=session.to_dict())


@router.post("/sessions/{session_id}/resume", response_model=SessionActionResponse)
async def resume_session(session_id: str) -> SessionActionResponse:
    session = await manager.get(session_id)
    session.human_mode = False
    session.updated_at = _utc_now_iso()
    if session.worker and not session.worker.done():
        next_status = "running"
    elif session.error:
        next_status = "failed"
    elif session.result:
        next_status = "done"
    else:
        next_status = "idle"
    await manager.transition(session, next_status, "human verification completed")
    return SessionActionResponse(ok=True, session=session.to_dict())


@router.post("/sessions/{session_id}/stop", response_model=SessionActionResponse)
async def stop_session(session_id: str) -> SessionActionResponse:
    session = await manager.get(session_id)
    session.stop_requested = True
    if session.worker and not session.worker.done():
        session.worker.cancel()
    return SessionActionResponse(ok=True, session=session.to_dict())


@router.websocket("/sessions/{session_id}/events")
async def session_events(session_id: str, websocket: WebSocket) -> None:
    await websocket.accept()
    session, queue = await manager.subscribe(session_id)
    await websocket.send_json(
        {
            "type": "session.snapshot",
            "timestamp": _utc_now_iso(),
            "session_id": session_id,
            "payload": session.to_dict(),
        }
    )
    try:
        while True:
            event = await queue.get()
            await websocket.send_json(event)
    except WebSocketDisconnect:
        await manager.unsubscribe(session, queue)
