"""Preflight public API."""
from __future__ import annotations

from functools import lru_cache

from manus.preflight.config import PreflightConfig, load_preflight_config_from_env
from manus.preflight.contracts import (
    NodeMode,
    NodeRunResult,
    NodeTrace,
    PreflightContext,
    PreflightInput,
    PreflightIssue,
    PreflightPatch,
    PreflightResult,
    Severity,
)
from manus.preflight.engine import PreflightEngine
from manus.preflight.registry import build_default_registry


@lru_cache(maxsize=1)
def get_preflight_engine_from_env() -> PreflightEngine:
    config = load_preflight_config_from_env()
    return PreflightEngine(config=config, registry=build_default_registry())


def build_preflight_engine(config: PreflightConfig | None = None) -> PreflightEngine:
    cfg = config or load_preflight_config_from_env()
    return PreflightEngine(config=cfg, registry=build_default_registry())


__all__ = [
    "NodeMode",
    "NodeRunResult",
    "NodeTrace",
    "PreflightConfig",
    "PreflightContext",
    "PreflightEngine",
    "PreflightInput",
    "PreflightIssue",
    "PreflightPatch",
    "PreflightResult",
    "Severity",
    "build_preflight_engine",
    "get_preflight_engine_from_env",
    "load_preflight_config_from_env",
]
