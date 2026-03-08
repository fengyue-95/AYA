from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from manus.runtime import OrchestrationConfig


def _set_required_env(monkeypatch, *, rounds: str = "10") -> None:
    monkeypatch.setenv("MANUS_MAX_ROUNDS", rounds)
    monkeypatch.setenv("MANUS_MAX_STEP_RETRIES", "1")
    monkeypatch.setenv("MANUS_MAX_FALLBACKS_PER_STEP", "1")
    monkeypatch.setenv("MANUS_MAX_REPLANS", "2")
    monkeypatch.setenv("MANUS_LOOP_WINDOW", "3")
    monkeypatch.setenv("MANUS_DRIFT_REVIEW_INTERVAL", "4")


def test_from_env_requires_all_manus_fields(monkeypatch) -> None:
    monkeypatch.delenv("MANUS_MAX_ROUNDS", raising=False)
    monkeypatch.delenv("MANUS_MAX_STEP_RETRIES", raising=False)
    monkeypatch.delenv("MANUS_MAX_FALLBACKS_PER_STEP", raising=False)
    monkeypatch.delenv("MANUS_MAX_REPLANS", raising=False)
    monkeypatch.delenv("MANUS_LOOP_WINDOW", raising=False)
    monkeypatch.delenv("MANUS_DRIFT_REVIEW_INTERVAL", raising=False)
    with pytest.raises(RuntimeError):
        OrchestrationConfig.from_env()


def test_from_env_rejects_invalid_integer(monkeypatch) -> None:
    _set_required_env(monkeypatch, rounds="abc")
    with pytest.raises(RuntimeError):
        OrchestrationConfig.from_env()


def test_from_env_loads_strict_values(monkeypatch) -> None:
    _set_required_env(monkeypatch, rounds="12")
    monkeypatch.setenv("MANUS_PARALLEL_EXECUTION_ENABLED", "0")
    monkeypatch.setenv("MANUS_PARALLEL_MAX_WORKERS", "6")
    config = OrchestrationConfig.from_env()
    assert config.max_rounds == 12
    assert config.max_step_retries == 1
    assert config.max_fallbacks_per_step == 1
    assert config.max_replans == 2
    assert config.loop_window == 3
    assert config.drift_review_interval == 4
    assert config.parallel_execution_enabled is False
    assert config.parallel_max_workers == 6


def test_from_env_parallel_fields_are_optional(monkeypatch) -> None:
    _set_required_env(monkeypatch, rounds="8")
    monkeypatch.delenv("MANUS_PARALLEL_EXECUTION_ENABLED", raising=False)
    monkeypatch.delenv("MANUS_PARALLEL_MAX_WORKERS", raising=False)
    config = OrchestrationConfig.from_env()
    assert config.parallel_execution_enabled is True
    assert config.parallel_max_workers == 4
