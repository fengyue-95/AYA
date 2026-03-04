"""Browser HITL session manager.

Provides in-memory session lifecycle management for browser-use tasks
with human handoff controls.
"""
from __future__ import annotations

import asyncio
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

try:
    from browser_use import Agent, BrowserProfile
except Exception as exc:  # pragma: no cover - import guard
    Agent = None
    BrowserProfile = None
    _BROWSER_USE_IMPORT_ERROR = exc
else:
    _BROWSER_USE_IMPORT_ERROR = None

try:
    from browser_use.llm import ChatDeepSeek
except Exception:  # pragma: no cover - optional provider
    ChatDeepSeek = None

try:
    from browser_use.llm.models import ChatOpenAI as BrowserChatOpenAI
except Exception:  # pragma: no cover - optional provider
    BrowserChatOpenAI = None


DEFAULT_SYSTEM_MESSAGE = """
You are running in a semi-automatic mode.
If the page requires CAPTCHA, MFA, login, or other human verification:
1) Stop making risky actions.
2) Wait for the user to complete verification in the interactive browser.
3) Then continue from the current page state.
""".strip()


TERMINAL_STATUSES = {"done", "failed", "stopped"}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    if not value:
        return default
    try:
        return float(value)
    except ValueError:
        return default


@dataclass
class SessionRuntime:
    session_id: str
    task: str
    status: str = "idle"
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    result: str | None = None
    error: str | None = None
    stop_requested: bool = False
    human_mode: bool = False
    worker: asyncio.Task | None = None
    logs: list[str] = field(default_factory=list)
    subscribers: set[asyncio.Queue] = field(default_factory=set)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "task": self.task,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "result": self.result,
            "error": self.error,
            "human_mode": self.human_mode,
            "logs": self.logs[-200:],
        }


class SessionManager:
    def __init__(self) -> None:
        self._sessions: dict[str, SessionRuntime] = {}
        self._lock = asyncio.Lock()

    async def create(self, task: str) -> SessionRuntime:
        session = SessionRuntime(session_id=str(uuid.uuid4()), task=task)
        async with self._lock:
            self._sessions[session.session_id] = session
        await self.publish(
            session,
            "session.created",
            {"task": task, "status": session.status},
        )
        return session

    async def list(self) -> list[dict[str, Any]]:
        async with self._lock:
            sessions = list(self._sessions.values())
        sessions.sort(key=lambda item: item.created_at, reverse=True)
        return [session.to_dict() for session in sessions]

    async def get(self, session_id: str) -> SessionRuntime:
        async with self._lock:
            session = self._sessions.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found")
        return session

    async def transition(self, session: SessionRuntime, status: str, note: str) -> None:
        session.status = status
        session.updated_at = utc_now_iso()
        session.logs.append(f"{session.updated_at} {note}")
        await self.publish(
            session,
            "session.status",
            {
                "status": status,
                "note": note,
                "result": session.result,
                "error": session.error,
            },
        )

    async def publish(self, session: SessionRuntime, event_type: str, payload: dict[str, Any]) -> None:
        event = {
            "type": event_type,
            "timestamp": utc_now_iso(),
            "session_id": session.session_id,
            "payload": payload,
        }
        stale_queues: list[asyncio.Queue] = []
        for queue in list(session.subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                stale_queues.append(queue)
        for queue in stale_queues:
            session.subscribers.discard(queue)

    async def subscribe(self, session_id: str) -> tuple[SessionRuntime, asyncio.Queue]:
        session = await self.get(session_id)
        queue: asyncio.Queue = asyncio.Queue(maxsize=200)
        session.subscribers.add(queue)
        return session, queue

    async def unsubscribe(self, session: SessionRuntime, queue: asyncio.Queue) -> None:
        session.subscribers.discard(queue)

    def _build_llm(self) -> Any:
        provider = os.getenv("BROWSER_HITL_LLM_PROVIDER", "deepseek").strip().lower()

        if provider == "deepseek":
            if ChatDeepSeek is None:
                raise RuntimeError("browser-use ChatDeepSeek is unavailable")
            deepseek_api_key = os.getenv("DEEPSEEK_API_KEY")
            if not deepseek_api_key:
                raise RuntimeError("DEEPSEEK_API_KEY is not set")
            return ChatDeepSeek(
                base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
                model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
                api_key=deepseek_api_key,
            )

        if BrowserChatOpenAI is None:
            raise RuntimeError("browser-use ChatOpenAI is unavailable")

        api_key = os.getenv("BROWSER_HITL_API_KEY") or os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("BROWSER_HITL_API_KEY or OPENAI_API_KEY is not set")

        return BrowserChatOpenAI(
            base_url=os.getenv("BROWSER_HITL_BASE_URL") or os.getenv("OPENAI_BASE_URL", ""),
            model=os.getenv("BROWSER_HITL_MODEL", "gpt-4o-mini"),
            api_key=api_key,
        )

    async def run_agent(self, session: SessionRuntime) -> None:
        if Agent is None or BrowserProfile is None:
            await self.transition(
                session,
                "failed",
                f"browser-use unavailable: {_BROWSER_USE_IMPORT_ERROR}",
            )
            return

        try:
            await self.transition(session, "running", "agent started")

            llm = self._build_llm()

            browser_window_width = env_int("BROWSER_HITL_WINDOW_WIDTH", 1920)
            browser_window_height = env_int("BROWSER_HITL_WINDOW_HEIGHT", 1080)
            fast_mode = env_bool("BROWSER_HITL_FAST_MODE", True)

            wait_between_actions = env_float(
                "BROWSER_HITL_WAIT_BETWEEN_ACTIONS",
                0.03 if fast_mode else 0.1,
            )
            wait_for_network_idle = env_float(
                "BROWSER_HITL_WAIT_FOR_NETWORK_IDLE",
                0.2 if fast_mode else 0.5,
            )
            minimum_wait_page_load = env_float(
                "BROWSER_HITL_MIN_PAGE_LOAD_WAIT",
                0.1 if fast_mode else 0.25,
            )

            profile_kwargs: dict[str, Any] = {
                "headless": False,
                "window_size": {"width": browser_window_width, "height": browser_window_height},
                "args": ["--start-maximized"],
                "user_data_dir": f"/tmp/browser-hitl-{session.session_id}",
                "minimum_wait_page_load_time": minimum_wait_page_load,
                "wait_for_network_idle_page_load_time": wait_for_network_idle,
                "wait_between_actions": wait_between_actions,
                "highlight_elements": not fast_mode,
                "enable_default_extensions": not fast_mode,
            }
            chrome_path = os.getenv("CHROME_PATH")
            if chrome_path and os.path.exists(chrome_path):
                profile_kwargs["executable_path"] = chrome_path

            max_actions_per_step = env_int(
                "BROWSER_HITL_MAX_ACTIONS_PER_STEP",
                8 if fast_mode else 5,
            )
            max_steps = env_int("BROWSER_HITL_MAX_STEPS", 80)
            use_thinking = env_bool(
                "BROWSER_HITL_USE_THINKING",
                False if fast_mode else True,
            )
            enable_planning = env_bool(
                "BROWSER_HITL_ENABLE_PLANNING",
                False if fast_mode else True,
            )
            use_judge = env_bool(
                "BROWSER_HITL_USE_JUDGE",
                False if fast_mode else True,
            )

            agent = Agent(
                task=session.task,
                llm=llm,
                use_vision=False,
                extend_system_message=DEFAULT_SYSTEM_MESSAGE,
                browser_profile=BrowserProfile(**profile_kwargs),
                max_actions_per_step=max_actions_per_step,
                use_thinking=use_thinking,
                enable_planning=enable_planning,
                use_judge=use_judge,
            )

            await self.publish(
                session,
                "agent.info",
                {
                    "message": (
                        "If blocked by CAPTCHA/MFA, switch to human mode, "
                        "operate in noVNC, then resume auto mode."
                    )
                },
            )

            history = await agent.run(max_steps=max_steps)
            final_result = history.final_result()
            session.result = final_result if final_result else str(history)
            session.updated_at = utc_now_iso()
            await self.transition(session, "done", "agent finished")
        except asyncio.CancelledError:
            session.updated_at = utc_now_iso()
            await self.transition(session, "stopped", "agent cancelled")
        except Exception as exc:  # noqa: BLE001
            session.error = str(exc)
            session.updated_at = utc_now_iso()
            await self.transition(session, "failed", f"agent failed: {exc}")


manager = SessionManager()
