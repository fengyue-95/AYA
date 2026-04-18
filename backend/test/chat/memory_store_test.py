from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.service.chat.store import memory_store


class _FakeRedis:
    def __init__(self) -> None:
        self._lists: dict[str, list[str]] = {}
        self._ttl: dict[str, int] = {}

    def lindex(self, key: str, index: int):
        rows = self._lists.get(key, [])
        if not rows:
            return None
        if index < 0 or index >= len(rows):
            return None
        return rows[index]

    def lpush(self, key: str, payload: str) -> None:
        rows = self._lists.setdefault(key, [])
        rows.insert(0, payload)

    def ltrim(self, key: str, start: int, end: int) -> None:
        rows = self._lists.get(key, [])
        if not rows:
            return
        self._lists[key] = rows[start : end + 1]

    def expire(self, key: str, ttl: int) -> None:
        self._ttl[key] = int(ttl)


def test_append_message_dedupes_consecutive_when_enabled() -> None:
    redis = _FakeRedis()
    sid = "session-1"

    memory_store.append_message(
        redis,
        session_id=sid,
        role="user",
        content="用html写一个计算器",
        dedupe_consecutive=True,
        ttl_seconds=100,
    )
    memory_store.append_message(
        redis,
        session_id=sid,
        role="user",
        content="用html写一个计算器",
        dedupe_consecutive=True,
        ttl_seconds=100,
    )

    key = memory_store.history_key(sid)
    rows = redis._lists.get(key, [])
    assert len(rows) == 1
    assert json.loads(rows[0]) == {"role": "user", "content": "用html写一个计算器"}
    assert redis._ttl.get(key) == 100


def test_append_message_keeps_duplicates_when_dedupe_disabled() -> None:
    redis = _FakeRedis()
    sid = "session-2"

    memory_store.append_message(redis, session_id=sid, role="user", content="你好")
    memory_store.append_message(redis, session_id=sid, role="user", content="你好")

    key = memory_store.history_key(sid)
    rows = redis._lists.get(key, [])
    assert len(rows) == 2
