"""Tests for LangChain tool loader."""
from __future__ import annotations

import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend.service.common.langchain_tool_loader import (
    _tool_spec_to_structured_tool,
    build_langchain_toolset,
    build_mcp_server_config,
    get_mcp_tools,
    reset_langchain_tool_caches,
    summarize_langchain_tool,
)
from backend.service.common.tool_loader import ToolSpec
from backend.service.common.tool_runtime_events import bind_tool_event_context
from backend.service.common.tool_loader import reset_tool_caches


class LangChainToolLoaderTest(unittest.TestCase):
    def setUp(self) -> None:
        # 清空缓存，避免不同测试间互相污染
        reset_tool_caches()
        reset_langchain_tool_caches()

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
        summary = summarize_langchain_tool(bundle.local_tools[0])
        self.assertEqual(summary["name"], "send_email")
        self.assertTrue(bool(summary["description"]))
        self.assertIn("to", summary["required_params"])
        self.assertIn("subject", summary["required_params"])
        self.assertIn("content", summary["required_params"])
        self.assertIn("cc", summary["optional_params"])
        self.assertIn("attachment_paths", summary["optional_params"])
        self.assertEqual(
            bundle.local_tools[0].metadata.get("required_params"),
            summary["required_params"],
        )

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

    def test_build_langchain_toolset_uses_static_mcp_tools_without_runtime_discovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = {
                "server_id": "amap-maps",
                "transport": "stdio",
                "command": "npx",
                "args": ["-y", "@amap/amap-maps-mcp-server"],
                "tools": [
                    {
                        "name": "maps_geo",
                        "description": "将详细的结构化地址转换为经纬度坐标。",
                        "input_schema": {
                            "type": "object",
                            "properties": {
                                "address": {"type": "string", "description": "待解析的结构化地址信息"},
                                "city": {"type": "string", "description": "指定查询的城市"},
                            },
                            "required": ["address"],
                            "additionalProperties": False,
                        },
                    },
                    {
                        "name": "maps_weather",
                        "description": "根据城市名称或者标准adcode查询指定城市的天气",
                        "input_schema": {
                            "type": "object",
                            "properties": {
                                "city": {"type": "string", "description": "城市名称或者adcode"},
                            },
                            "required": ["city"],
                            "additionalProperties": False,
                        },
                    },
                ],
            }
            config_path = Path(tmpdir) / "amap-maps.json"
            config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")

            with patch(
                "service.common.langchain_tool_loader._get_mcp_tools_async",
                new=AsyncMock(side_effect=AssertionError("static tools should skip runtime discovery")),
            ):
                bundle = build_langchain_toolset([], ["amap-maps"], mcp_dir=tmpdir, session_id="sess-static")

            self.assertEqual(len(bundle.mcp_tools), 2)
            self.assertEqual({tool.name for tool in bundle.mcp_tools}, {"maps_geo", "maps_weather"})

            geo_tool = next(tool for tool in bundle.mcp_tools if tool.name == "maps_geo")
            summary = summarize_langchain_tool(geo_tool)
            self.assertEqual(summary["name"], "maps_geo")
            self.assertEqual(summary["description"], "将详细的结构化地址转换为经纬度坐标。")
            self.assertIn("address", summary["required_params"])
            self.assertIn("city", summary["optional_params"])
            self.assertEqual(geo_tool.metadata.get("source"), "mcp")
            self.assertEqual(geo_tool.metadata.get("server_id"), "amap-maps")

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
