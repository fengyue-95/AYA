from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.service.storage import redis_run_event_service as run_store
from backend.service.storage import redis_run_event_service as run_store_impl


class _FakeRedis:
    """用于单测的最小 Redis Stub。"""

    def __init__(self) -> None:
        self.hashes: dict[str, dict[str, str]] = {}
        self.zsets: dict[str, dict[str, float]] = {}

    def hset(self, key: str, mapping: dict[str, str]) -> None:
        bucket = self.hashes.setdefault(key, {})
        bucket.update({str(k): str(v) for k, v in mapping.items()})

    def hgetall(self, key: str) -> dict[str, str]:
        return dict(self.hashes.get(key, {}))

    def expire(self, _key: str, _seconds: int) -> bool:
        return True

    def zadd(self, key: str, mapping: dict[str, float]) -> int:
        bucket = self.zsets.setdefault(key, {})
        for member, score in mapping.items():
            bucket[str(member)] = float(score)
        return len(mapping)

    def zremrangebyrank(self, key: str, start: int, stop: int) -> int:
        bucket = self.zsets.setdefault(key, {})
        items = sorted(bucket.items(), key=lambda kv: (kv[1], kv[0]))
        size = len(items)
        if size == 0:
            return 0

        def _normalize_index(index: int) -> int:
            if index < 0:
                index += size
            return index

        start_i = _normalize_index(start)
        stop_i = _normalize_index(stop)
        start_i = max(0, min(size - 1, start_i))
        stop_i = max(0, min(size - 1, stop_i))
        if start_i > stop_i:
            return 0
        removed = items[start_i : stop_i + 1]
        for member, _score in removed:
            bucket.pop(member, None)
        return len(removed)

    def zcard(self, key: str) -> int:
        return len(self.zsets.get(key, {}))

    def zrangebyscore(
        self,
        key: str,
        min_score,
        max_score,
        *,
        start: int = 0,
        num: int | None = None,
    ) -> list[str]:
        bucket = self.zsets.get(key, {})
        items = sorted(bucket.items(), key=lambda kv: (kv[1], kv[0]))
        min_exclusive = False
        if isinstance(min_score, str) and min_score.startswith("("):
            min_exclusive = True
            min_value = float(min_score[1:])
        else:
            min_value = float(min_score)
        max_value = float("inf") if str(max_score) == "+inf" else float(max_score)
        out: list[str] = []
        for member, score in items:
            if min_exclusive:
                if score <= min_value:
                    continue
            elif score < min_value:
                continue
            if score > max_value:
                continue
            out.append(member)
        if start > 0:
            out = out[start:]
        if num is not None:
            out = out[:num]
        return out


def test_persist_and_load_events_after_seq(monkeypatch) -> None:
    fake = _FakeRedis()
    monkeypatch.setattr(run_store_impl, "_get_redis_text_client", lambda: fake)
    monkeypatch.setattr(run_store_impl, "_EVENT_HISTORY_LIMIT", 100)
    monkeypatch.setattr(run_store_impl, "_EVENT_REPLAY_LIMIT", 100)

    run_store.persist_run_init("r-1", "s-1", 19950617)
    run_store.persist_run_event(
        {
            "type": "run.accepted",
            "run_id": "r-1",
            "session_id": "s-1",
            "seq": 1,
            "payload": {"message": "accepted"},
        },
        status="running",
        terminal_emitted=False,
    )
    run_store.persist_run_event(
        {
            "type": "run.completed",
            "run_id": "r-1",
            "session_id": "s-1",
            "seq": 2,
            "payload": {"status": "completed"},
        },
        status="completed",
        terminal_emitted=True,
    )

    meta = run_store.load_run_meta("r-1")
    assert meta is not None
    assert meta.run_id == "r-1"
    assert meta.session_id == "s-1"
    assert meta.seq == 2
    assert meta.status == "completed"
    assert meta.terminal_emitted is True

    replay = run_store.load_run_events_after("r-1", after_seq=1)
    assert len(replay) == 1
    assert replay[0]["type"] == "run.completed"
    assert replay[0]["seq"] == 2


def test_persist_history_trim_keeps_latest(monkeypatch) -> None:
    fake = _FakeRedis()
    monkeypatch.setattr(run_store_impl, "_get_redis_text_client", lambda: fake)
    monkeypatch.setattr(run_store_impl, "_EVENT_HISTORY_LIMIT", 2)
    monkeypatch.setattr(run_store_impl, "_EVENT_REPLAY_LIMIT", 10)

    run_store.persist_run_init("r-2", "s-2", 1)
    for seq in (1, 2, 3):
        run_store.persist_run_event(
            {
                "type": "step.updated",
                "run_id": "r-2",
                "session_id": "s-2",
                "seq": seq,
                "payload": {"idx": seq},
            },
            status="running",
            terminal_emitted=False,
        )

    replay = run_store.load_run_events_after("r-2", after_seq=0)
    assert [item["seq"] for item in replay] == [2, 3]
