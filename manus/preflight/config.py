"""Pre-flight runtime config."""
from __future__ import annotations

import os
from dataclasses import dataclass

from manus.preflight.contracts import NodeMode


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class PreflightConfig:
    """预检引擎配置。"""

    enabled: bool = True
    node_order: tuple[str, ...] = ("time_sync", "date_arg_guard")
    default_mode: NodeMode = NodeMode.WARN
    node_modes: dict[str, NodeMode] | None = None
    timezone: str = "Asia/Shanghai"
    include_policy: bool = True
    fail_fast: bool = False
    past_date_strategy: str = "today"


def _parse_mode(raw: str | None, default: NodeMode) -> NodeMode:
    text = str(raw or "").strip().lower()
    if text == NodeMode.MONITOR.value:
        return NodeMode.MONITOR
    if text == NodeMode.ENFORCE.value:
        return NodeMode.ENFORCE
    if text == NodeMode.WARN.value:
        return NodeMode.WARN
    return default


def _parse_node_modes(raw: str, default_mode: NodeMode) -> dict[str, NodeMode]:
    out: dict[str, NodeMode] = {}
    text = (raw or "").strip()
    if not text:
        return out
    for item in text.split(","):
        pair = item.strip()
        if not pair or "=" not in pair:
            continue
        name, mode = pair.split("=", 1)
        node = name.strip()
        if not node:
            continue
        out[node] = _parse_mode(mode, default_mode)
    return out


def load_preflight_config_from_env() -> PreflightConfig:
    enabled = _bool_env("MANUS_PREFLIGHT_ENABLED", True)
    order_raw = os.getenv("MANUS_PREFLIGHT_NODE_ORDER", "time_sync,date_arg_guard")
    node_order = tuple(node.strip() for node in order_raw.split(",") if node.strip()) or (
        "time_sync",
        "date_arg_guard",
    )
    default_mode = _parse_mode(
        os.getenv("MANUS_PREFLIGHT_DEFAULT_MODE", NodeMode.WARN.value),
        NodeMode.WARN,
    )
    node_modes = _parse_node_modes(
        os.getenv("MANUS_PREFLIGHT_NODE_MODES", ""),
        default_mode,
    )
    timezone = os.getenv("MANUS_PREFLIGHT_TIMEZONE", "Asia/Shanghai").strip() or "Asia/Shanghai"
    include_policy = _bool_env("MANUS_PREFLIGHT_INCLUDE_POLICY", True)
    fail_fast = _bool_env("MANUS_PREFLIGHT_FAIL_FAST", False)
    past_date_strategy = os.getenv(
        "MANUS_TICKET_PAST_DATE_STRATEGY",
        os.getenv("MANUS_PREFLIGHT_PAST_DATE_STRATEGY", "today"),
    ).strip().lower()
    if past_date_strategy not in {"today", "tomorrow"}:
        past_date_strategy = "today"

    return PreflightConfig(
        enabled=enabled,
        node_order=node_order,
        default_mode=default_mode,
        node_modes=node_modes,
        timezone=timezone,
        include_policy=include_policy,
        fail_fast=fail_fast,
        past_date_strategy=past_date_strategy,
    )
