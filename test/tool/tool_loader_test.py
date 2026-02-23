"""Tests for dynamic tool loading (local + MCP)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from service.common.tool_loader import (
    MCPToolConfig,
    build_toolset,
    load_local_tool_registry,
    load_mcp_registry,
    reset_tool_caches,
)


class ToolLoaderTest(unittest.TestCase):
    def setUp(self) -> None:
        # 每次用例前清空缓存，避免前一用例污染
        reset_tool_caches()

    def test_load_local_tool_registry(self) -> None:
        # 本地工具注册表应包含邮箱和搜索工具
        registry = load_local_tool_registry()
        self.assertIn("send_email", registry)
        self.assertEqual(registry["send_email"].name, "send_email")
        self.assertIn("web_search", registry)
        self.assertIn("google_search", registry)
        self.assertIn("duckduckgo_search", registry)
        self.assertIn("bing_search", registry)
        self.assertIn("baidu_search", registry)

    def test_load_local_tool_registry_skip_broken_module(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            broken = Path(tmpdir) / "broken_tool.py"
            broken.write_text('raise RuntimeError("boom")\n', encoding="utf-8")
            good = Path(tmpdir) / "good_tool.py"
            good.write_text(
                "\n".join(
                    [
                        "from service.common.tool_loader import ToolSpec",
                        "def echo(text: str):",
                        "    return {'text': text}",
                        "TOOL_SPECS = [ToolSpec(",
                        "    name='echo',",
                        "    description='echo',",
                        "    input_schema={'type':'object','properties':{'text':{'type':'string'}},'required':['text']},",
                        "    handler=echo,",
                        ")]",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            registry = load_local_tool_registry(base_dir=tmpdir)
            self.assertIn("echo", registry)

    def test_load_mcp_registry(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            # 构造一个最小可用的 HTTP MCP 配置
            config = {
                "server_id": "test_mcp",
                "transport": "http",
                "base_url": "http://localhost:1234",
                "timeout": 10,
                "tools": [
                    {
                        "name": "remote_echo",
                        "description": "remote echo",
                        "input_schema": {
                            "type": "object",
                            "properties": {"text": {"type": "string"}},
                            "required": ["text"],
                        },
                    }
                ],
            }
            config_path = Path(tmpdir) / "test_mcp.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")

            registry = load_mcp_registry(base_dir=tmpdir)
            self.assertIn("test_mcp", registry)
            self.assertEqual(registry["test_mcp"].base_url, "http://localhost:1234")
            self.assertEqual(len(registry["test_mcp"].tools), 1)

    def test_load_mcp_stdio_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            # 构造一个 stdio MCP 配置（仅验证注册，不调用）
            config = {
                "server_id": "stdio_mcp",
                "transport": "stdio",
                "command": "npx",
                "args": ["-y", "@amap/amap-maps-mcp-server"],
                "tools": [],
            }
            config_path = Path(tmpdir) / "stdio_mcp.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")

            registry = load_mcp_registry(base_dir=tmpdir)
            self.assertIn("stdio_mcp", registry)
            self.assertEqual(registry["stdio_mcp"].transport, "stdio")
            # 模拟 stdio 工具自描述拉取（避免真实启动 MCP 进程）
            with patch("service.common.tool_loader._get_stdio_tools") as mock_get_tools:
                mock_get_tools.return_value = [
                    MCPToolConfig(
                        name="stdio_echo",
                        description="stdio echo",
                        input_schema={
                            "type": "object",
                            "properties": {"text": {"type": "string"}},
                            "required": ["text"],
                        },
                    )
                ]
                tools = build_toolset([], ["stdio_mcp"], mcp_dir=tmpdir)
                tool_names = {tool.name for tool in tools}
                self.assertIn("stdio_echo", tool_names)

    def test_build_toolset_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            # MCP 工具 + 本地工具混合加载
            config = {
                "server_id": "test_mcp",
                "base_url": "http://localhost:1234",
                "tools": [
                    {
                        "name": "remote_echo",
                        "description": "remote echo",
                        "input_schema": {
                            "type": "object",
                            "properties": {"text": {"type": "string"}},
                            "required": ["text"],
                        },
                    }
                ],
            }
            config_path = Path(tmpdir) / "test_mcp.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")

            tools = build_toolset(
                ["send_email", "missing_tool"],
                ["test_mcp", "missing_server"],
                mcp_dir=tmpdir,
            )
            tool_names = {tool.name for tool in tools}
            self.assertIn("send_email", tool_names)
            self.assertIn("remote_echo", tool_names)


if __name__ == "__main__":
    unittest.main()
