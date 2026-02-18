"""Tests for MCP async tool pool."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from service.common.mcp_async_pool import MCPToolPool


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


if __name__ == "__main__":
    unittest.main()
