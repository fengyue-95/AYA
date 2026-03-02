from __future__ import annotations

import asyncio

import service.browser_hitl.session_manager as session_mod


def test_create_and_transition_session() -> None:
    async def _run() -> None:
        manager = session_mod.SessionManager()
        session = await manager.create("open website")
        assert session.status == "idle"
        await manager.transition(session, "running", "started")
        assert session.status == "running"
        assert session.logs

    asyncio.run(_run())


def test_run_agent_success(monkeypatch) -> None:
    class FakeHistory:
        @staticmethod
        def final_result() -> str:
            return "ok-result"

    class FakeAgent:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self):
            return FakeHistory()

    class FakeProfile:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    monkeypatch.setattr(session_mod, "Agent", FakeAgent)
    monkeypatch.setattr(session_mod, "BrowserProfile", FakeProfile)
    monkeypatch.setattr(session_mod.SessionManager, "_build_llm", lambda self: object())

    async def _run() -> None:
        manager = session_mod.SessionManager()
        session = await manager.create("task")
        await manager.run_agent(session)
        assert session.status == "done"
        assert session.result == "ok-result"
        assert session.error is None

    asyncio.run(_run())
