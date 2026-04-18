"""会话运行态存储（多轮任务状态机）。

职责边界：
- 维护会话级“运行态单一事实源”
- 不参与模型推理，不做业务编排
- 仅负责 Redis 的读写与最小字段合并
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from backend.service.chat.store.slot_normalizer import (
    canonicalize_slot_name,
    dedupe_slot_names,
    match_slots_for_supplement,
)


@dataclass
class SessionRuntimeState:
    """会话运行态。

    字段约定：
    - conversation_mode: idle/running/needs_user_input/failed/completed/aborted
    - last_run_status: 最近一次 run 的状态（与 conversation_mode 对齐）
    - base_goal: 当前任务主目标（补充消息会基于它拼接）
    - awaiting_slots: 当前仍待补充的槽位
    - asked_slots: 历史已追问槽位（用于防重复）
    - resolved_slots: 已补齐槽位值
    - version: 乐观并发版本号
    """

    conversation_mode: str = "idle"
    last_run_status: str = "idle"
    base_goal: str = ""
    awaiting_slots: list[str] = field(default_factory=list)
    asked_slots: list[str] = field(default_factory=list)
    resolved_slots: dict[str, str] = field(default_factory=dict)
    last_failure_reason: str = ""
    version: int = 0
    updated_at: int = 0

    def normalize(self) -> "SessionRuntimeState":
        """规范化字段，消除脏值。"""
        self.conversation_mode = str(self.conversation_mode or "idle").strip().lower() or "idle"
        self.last_run_status = str(self.last_run_status or "idle").strip().lower() or "idle"
        self.base_goal = str(self.base_goal or "").strip()
        self.awaiting_slots = dedupe_slot_names(self.awaiting_slots)
        self.asked_slots = dedupe_slot_names(self.asked_slots)
        self.resolved_slots = _normalize_resolved_slots(self.resolved_slots)
        self.last_failure_reason = str(self.last_failure_reason or "").strip()
        self.version = max(0, int(self.version or 0))
        self.updated_at = max(0, int(self.updated_at or 0))
        return self


def runtime_state_key(session_id: str) -> str:
    """运行态 Redis Key。"""
    return f"agent:session:{session_id}:runtime"


def _dedupe_str_list(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in values:
        text = str(item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


def _normalize_resolved_slots(values: Any) -> dict[str, str]:
    if not isinstance(values, dict):
        return {}
    out: dict[str, str] = {}
    for key, value in values.items():
        slot = canonicalize_slot_name(str(key or "").strip())
        if not slot:
            continue
        text = str(value or "").strip()
        if not text:
            continue
        out[slot] = text
    return out


def load_runtime_state(client, session_id: str) -> SessionRuntimeState:
    """读取会话运行态。"""
    key = runtime_state_key(session_id)
    raw = client.get(key)
    if not raw:
        return SessionRuntimeState()
    try:
        payload = json.loads(raw)
    except Exception:
        return SessionRuntimeState()
    if not isinstance(payload, dict):
        return SessionRuntimeState()
    return SessionRuntimeState(
        conversation_mode=payload.get("conversation_mode", "idle"),
        last_run_status=payload.get("last_run_status", "idle"),
        base_goal=payload.get("base_goal", ""),
        awaiting_slots=payload.get("awaiting_slots", []),
        asked_slots=payload.get("asked_slots", []),
        resolved_slots=payload.get("resolved_slots", {}),
        last_failure_reason=payload.get("last_failure_reason", ""),
        version=payload.get("version", 0),
        updated_at=payload.get("updated_at", 0),
    ).normalize()


def save_runtime_state(
    client,
    session_id: str,
    state: SessionRuntimeState,
    ttl_seconds: int | None = None,
) -> None:
    """保存会话运行态。"""
    key = runtime_state_key(session_id)
    state.normalize()
    state.version += 1
    state.updated_at = int(time.time())
    payload = {
        "conversation_mode": state.conversation_mode,
        "last_run_status": state.last_run_status,
        "base_goal": state.base_goal,
        "awaiting_slots": list(state.awaiting_slots),
        "asked_slots": list(state.asked_slots),
        "resolved_slots": dict(state.resolved_slots),
        "last_failure_reason": state.last_failure_reason,
        "version": state.version,
        "updated_at": state.updated_at,
    }
    client.set(key, json.dumps(payload, ensure_ascii=False))
    if ttl_seconds and ttl_seconds > 0:
        client.expire(key, ttl_seconds)


def apply_user_supplement_to_awaiting_slots(
    state: SessionRuntimeState,
    user_text: str,
) -> SessionRuntimeState:
    """将用户补充文本回填到当前待补槽位。

    说明：
    - 最小实现：用户进入 supplement 分支后，默认将本次补充写入所有 awaiting_slots
    - 目的：优先解决“同一槽位重复追问”的体验问题
    """
    text = str(user_text or "").strip()
    if not text or not state.awaiting_slots:
        return state
    canonical_awaiting = dedupe_slot_names(state.awaiting_slots)
    matched_slots = match_slots_for_supplement(canonical_awaiting, text)
    if not matched_slots:
        return state

    for slot in matched_slots:
        state.resolved_slots[canonicalize_slot_name(slot)] = text
    state.awaiting_slots = [slot for slot in canonical_awaiting if slot not in set(matched_slots)]
    state.normalize()
    return state
