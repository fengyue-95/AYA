"""Real integration test for 12306 query-tickets MCP tool.

Usage:
  RUN_REAL_12306_TEST=1 PYTHONPATH=. pytest -q test/tool/query_tickets_real_test.py

Optional env:
  REAL_12306_FROM=南京南
  REAL_12306_TO=杭州东
  REAL_12306_DATE=2026-02-26
"""
from __future__ import annotations

import json
import os
from datetime import date, timedelta

import pytest

from backend.service.common.tool_loader import build_toolset, reset_tool_caches


def _extract_mcp_text_json(result: dict) -> dict:
    content = result.get("content")
    if not isinstance(content, list) or not content:
        return {}
    first = content[0] if isinstance(content[0], dict) else {}
    text = first.get("text")
    if not isinstance(text, str) or not text.strip():
        return {}
    try:
        payload = json.loads(text)
        return payload if isinstance(payload, dict) else {}
    except json.JSONDecodeError:
        return {}


@pytest.mark.skipif(
    os.getenv("RUN_REAL_12306_TEST", "0").strip() not in {"1", "true", "yes", "on"},
    reason="real 12306 integration test is disabled by default",
)
def test_query_tickets_real_call_returns_payload() -> None:
    reset_tool_caches()
    tools = build_toolset([], ["12306"])
    query_ticket_tool = next((tool for tool in tools if tool.name == "query-tickets"), None)
    assert query_ticket_tool is not None, "query-tickets tool not found from 12306 MCP"

    from_station = os.getenv("REAL_12306_FROM", "南京南").strip() or "南京南"
    to_station = os.getenv("REAL_12306_TO", "杭州东").strip() or "杭州东"
    train_date = os.getenv("REAL_12306_DATE", "").strip()
    if not train_date:
        train_date = (date.today() + timedelta(days=1)).isoformat()

    result = query_ticket_tool.handler(
        from_station=from_station,
        to_station=to_station,
        train_date=train_date,
    )

    payload = _extract_mcp_text_json(result)
    assert payload, f"empty payload, raw result={result}"
    assert payload.get("success") is True, f"query failed: payload={payload}"
    assert isinstance(payload.get("trains"), list), f"missing trains list: payload={payload}"
    assert "count" in payload, f"missing count field: payload={payload}"
