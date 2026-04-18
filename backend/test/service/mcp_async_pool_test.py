"""Tests for MCP async tool pool."""
from __future__ import annotations

import unittest
from unittest.mock import patch

import anyio
from langchain_core.tools import StructuredTool

from backend.service.common.mcp_async_pool import MCPToolPool
from backend.service.common.mcp_policy import MCPToolPolicy
from backend.service.common.tool_runtime_events import bind_tool_event_context


class FakeTool:
    name = "fake"
    description = "fake tool"
    args_schema = None

    async def ainvoke(self, args):
        return {"echo": args}


class MCPAsyncPoolTest(unittest.TestCase):
    def test_pool_call_and_logging(self) -> None:
        pool = MCPToolPool(max_concurrency=1)
        tool = FakeTool()
        with patch("service.common.mcp_async_pool.log_tool_call") as mock_log:
            result = pool.call(tool, "server-1", "sess-1", {"text": "hi"})
            self.assertEqual(result, {"echo": {"text": "hi"}})
            mock_log.assert_called()

    def test_wrap_tool_blocks_high_risk_when_gate_enabled(self) -> None:
        pool = MCPToolPool(max_concurrency=1)
        tool = FakeTool()
        wrapped = pool.wrap_tool(
            tool,
            server_id="server-1",
            session_id="sess-1",
            policy=MCPToolPolicy(
                server_id="server-1",
                tool_name="fake",
                risk_level="high",
                hitl_required=False,
            ),
        )
        with patch.dict("os.environ", {"MCP_HITL_GATE_ENABLED": "1"}, clear=False):
            with self.assertRaises(PermissionError):
                wrapped.invoke({"text": "hi"})

    def test_wrap_tool_allows_high_risk_when_approved(self) -> None:
        pool = MCPToolPool(max_concurrency=1)
        tool = FakeTool()
        wrapped = pool.wrap_tool(
            tool,
            server_id="server-1",
            session_id="sess-1",
            policy=MCPToolPolicy(
                server_id="server-1",
                tool_name="fake",
                risk_level="high",
                hitl_required=False,
            ),
        )
        with patch.dict(
            "os.environ",
            {
                "MCP_HITL_GATE_ENABLED": "1",
                "MCP_HITL_APPROVED_TOOLS": "server-1:fake",
            },
            clear=False,
        ):
            result = wrapped.invoke({"text": "hi"})
        self.assertTrue(isinstance(result, str) and "echo" in result)

    def test_wrap_tool_emits_mcp_metadata(self) -> None:
        pool = MCPToolPool(max_concurrency=1)
        tool = FakeTool()
        wrapped = pool.wrap_tool(
            tool,
            server_id="server-1",
            session_id="sess-1",
            policy=MCPToolPolicy(
                server_id="server-1",
                tool_name="fake",
                risk_level="medium",
                hitl_required=True,
            ),
        )
        with patch.dict("os.environ", {"MCP_HITL_GATE_ENABLED": "0"}, clear=False):
            emitted: list[tuple[str, dict]] = []

            def _sink(event_type: str, payload: dict) -> None:
                emitted.append((event_type, dict(payload or {})))

            with bind_tool_event_context(emitter=_sink, step_id="s1", round_index=1):
                wrapped.invoke({"text": "hello"})

        self.assertGreaterEqual(len(emitted), 2)
        request_payload = emitted[0][1]
        response_payload = emitted[1][1]
        self.assertEqual(request_payload.get("tool_source"), "mcp")
        self.assertEqual(request_payload.get("tool_server_id"), "server-1")
        self.assertEqual(request_payload.get("risk_level"), "medium")
        self.assertTrue(bool(request_payload.get("hitl_required")))
        self.assertEqual(response_payload.get("tool_source"), "mcp")
        self.assertEqual(response_payload.get("tool_server_id"), "server-1")

    def test_wrap_sync_structured_tool_avoids_anyio_reentry(self) -> None:
        pool = MCPToolPool(max_concurrency=1)

        def _sync_handler(city: str) -> dict:
            async def _inner() -> dict:
                return {"city": city}

            # 模拟 stdio MCP 同步 handler 内部的 anyio.run 行为
            return anyio.run(_inner)

        sync_tool = StructuredTool.from_function(
            func=_sync_handler,
            name="maps_weather",
            description="weather",
        )
        wrapped = pool.wrap_tool(sync_tool, server_id="amap-maps", session_id="sess-1")

        with patch.dict("os.environ", {"MCP_HITL_GATE_ENABLED": "0"}, clear=False):
            result = wrapped.invoke({"city": "南京"})

        self.assertIn("南京", result)


if __name__ == "__main__":
    unittest.main()
