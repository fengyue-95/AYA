"""Tests for LangChain tool loader."""
from __future__ import annotations

import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from service.common.langchain_tool_loader import (
    _tool_spec_to_structured_tool,
    build_langchain_toolset,
    build_mcp_server_config,
    get_mcp_tools,
)
from service.common.tool_loader import ToolSpec
from service.common.tool_runtime_events import bind_tool_event_context
from service.common.tool_loader import reset_tool_caches


class LangChainToolLoaderTest(unittest.TestCase):
    def setUp(self) -> None:
        # 清空缓存，避免不同测试间互相污染
        reset_tool_caches()

    def test_build_mcp_server_config_stdio(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = {
                "server_id": "stdio_mcp",
                "transport": "stdio",
                "command": "npx",
                "args": ["-y", "@example/mcp"],
                "env": {"FOO": "BAR"},
                "cwd": "/tmp",
            }
            config_path = Path(tmpdir) / "stdio_mcp.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")

            result = build_mcp_server_config(["stdio_mcp"], mcp_dir=tmpdir)
            self.assertIn("stdio_mcp", result)
            self.assertEqual(result["stdio_mcp"]["transport"], "stdio")
            self.assertEqual(result["stdio_mcp"]["command"], "npx")

    def test_build_mcp_server_config_http_transport(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = {
                "server_id": "sse_mcp",
                "transport": "http",
                "base_url": "http://localhost:8888/sse",
            }
            config_path = Path(tmpdir) / "sse_mcp.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")

            result = build_mcp_server_config(["sse_mcp"], mcp_dir=tmpdir)
            self.assertIn("sse_mcp", result)
            self.assertEqual(result["sse_mcp"]["transport"], "http")
            self.assertEqual(result["sse_mcp"]["url"], "http://localhost:8888/sse")

    def test_build_langchain_toolset_local_only(self) -> None:
        bundle = build_langchain_toolset(["send_email"], [], mcp_dir=None)
        tool_names = {tool.name for tool in bundle.local_tools}
        self.assertIn("send_email", tool_names)
        self.assertEqual(len(bundle.mcp_tools), 0)

    def test_get_mcp_tools_with_fake_client(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = {
                "server_id": "stdio_mcp",
                "transport": "stdio",
                "command": "npx",
                "args": ["-y", "@example/mcp"],
            }
            config_path = Path(tmpdir) / "stdio_mcp.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")

            class FakeTool:
                name = "fake_tool"
                description = "fake"
                args_schema = None

                async def ainvoke(self, args):
                    return {"ok": True, "args": args}

            class FakeClient:
                def __init__(self, *_args, **_kwargs) -> None:
                    pass

                async def get_tools(self) -> list[FakeTool]:
                    return [FakeTool()]

            fake_module = types.SimpleNamespace(MultiServerMCPClient=FakeClient)
            with patch.dict("sys.modules", {"langchain_mcp_adapters.client": fake_module}):
                tools = get_mcp_tools(["stdio_mcp"], mcp_dir=tmpdir)
                self.assertEqual(len(tools), 1)
                self.assertEqual(tools[0].name, "fake_tool")

    def test_local_tool_emits_nested_runtime_events_when_context_bound(self) -> None:
        def fake_file_write(**kwargs):
            return {
                "status": "ok",
                "path": kwargs.get("path", ""),
                "size": len(str(kwargs.get("content", ""))),
            }

        spec = ToolSpec(
            name="file_write",
            description="write file",
            input_schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
                "additionalProperties": False,
            },
            handler=fake_file_write,
        )
        tool = _tool_spec_to_structured_tool(spec)
        self.assertIsNotNone(tool)

        emitted: list[tuple[str, dict]] = []

        def sink(event_type: str, payload: dict) -> None:
            emitted.append((event_type, dict(payload or {})))

        with bind_tool_event_context(emitter=sink, step_id="s1", round_index=2):
            result = tool.invoke({"path": "demo.txt", "content": "hello"})

        self.assertTrue(isinstance(result, str) and result.strip())
        self.assertGreaterEqual(len(emitted), 2)
        self.assertEqual(emitted[0][0], "tool.request")
        self.assertEqual(emitted[0][1].get("tool_name"), "file_write")
        self.assertEqual(emitted[1][0], "tool.response")
        self.assertEqual(emitted[1][1].get("tool_name"), "file_write")
        self.assertTrue(bool(emitted[1][1].get("success")))


if __name__ == "__main__":
    unittest.main()
