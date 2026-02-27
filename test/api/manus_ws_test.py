from __future__ import annotations

import asyncio
import pathlib
import sys
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api import manus_ws


def test_load_resume_events_from_store_prefers_meta_session(monkeypatch) -> None:
    monkeypatch.setattr(
        manus_ws,
        "load_run_meta",
        lambda _run_id: SimpleNamespace(session_id="s-meta"),
    )
    monkeypatch.setattr(
        manus_ws,
        "load_run_events_after",
        lambda _run_id, _last_seq: [
            {"type": "run.accepted", "run_id": "r-1", "session_id": "s-event", "seq": 1}
        ],
    )

    replay, session_id = asyncio.run(manus_ws._load_resume_events_from_store("r-1", 0))
    assert len(replay) == 1
    assert session_id == "s-meta"


def test_load_resume_events_from_store_uses_event_session_when_meta_missing(monkeypatch) -> None:
    monkeypatch.setattr(manus_ws, "load_run_meta", lambda _run_id: None)
    monkeypatch.setattr(
        manus_ws,
        "load_run_events_after",
        lambda _run_id, _last_seq: [
            {"type": "step.updated", "run_id": "r-2", "session_id": "s-event", "seq": 4}
        ],
    )

    replay, session_id = asyncio.run(manus_ws._load_resume_events_from_store("r-2", 3))
    assert len(replay) == 1
    assert session_id == "s-event"

