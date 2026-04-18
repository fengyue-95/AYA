"""Tests for dynamic tool loading (local + MCP)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.service.common.tool_loader import (
    MCPToolConfig,
    build_toolset,
    load_local_tool_registry,
    load_mcp_registry,
    reset_tool_caches,
)


def _extract_mcp_text_json(result: dict) -> dict:
    """从 MCP 标准返回中提取 text JSON。"""
    content = result.get("content")
    if not isinstance(content, list) or not content:
        return {}
    first = content[0] if isinstance(content[0], dict) else {}
    text = first.get("text")
    if not isinstance(text, str) or not text.strip():
        return {}
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


class ToolLoaderTest(unittest.TestCase):
    def setUp(self) -> None:
        # 每次用例前清空缓存，避免前一用例污染
        reset_tool_caches()

    def test_load_local_tool_registry(self) -> None:
        # 本地工具注册表应包含邮箱和 browser HITL 工具
        registry = load_local_tool_registry()
        self.assertIn("send_email", registry)
        self.assertEqual(registry["send_email"].name, "send_email")
        self.assertIn("get_today_date", registry)
        self.assertIn("create_pptx", registry)
        self.assertIn("browser_session_start", registry)
        self.assertIn("browser_session_status", registry)
        self.assertIn("browser_session_control", registry)
        self.assertIn("browser_session_result", registry)
        self.assertIn("tavily_search", registry)
        self.assertIn("ask-user", registry)

    def test_load_local_tool_registry_skip_broken_module(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            broken = Path(tmpdir) / "broken_tool.py"
            broken.write_text('raise RuntimeError("boom")\n', encoding="utf-8")
            good = Path(tmpdir) / "good_tool.py"
            good.write_text(
                "\n".join(
                    [
                        "from backend.service.common.tool_loader import ToolSpec",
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

    def test_load_mcp_registry_resolve_env_placeholders(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = {
                "server_id": "env_mcp",
                "transport": "stdio",
                "command": "uv",
                "args": ["run", "python", "-m", "demo"],
                "env": {
                    "API_KEY": "${TEST_MCP_API_KEY}",
                },
            }
            (Path(tmpdir) / "env_mcp.json").write_text(json.dumps(config), encoding="utf-8")
            with patch.dict("os.environ", {"TEST_MCP_API_KEY": "demo-key-123"}, clear=False):
                registry = load_mcp_registry(base_dir=tmpdir)
            self.assertIn("env_mcp", registry)
            self.assertEqual(registry["env_mcp"].env.get("API_KEY"), "demo-key-123")

    def test_load_mcp_registry_skip_disabled_server(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = {
                "server_id": "disabled_mcp",
                "transport": "stdio",
                "command": "uv",
                "args": ["run", "python", "-m", "demo"],
                "enabled": False,
            }
            (Path(tmpdir) / "disabled_mcp.json").write_text(json.dumps(config), encoding="utf-8")
            registry = load_mcp_registry(base_dir=tmpdir)
            self.assertNotIn("disabled_mcp", registry)

    def test_load_mcp_registry_parse_risk_and_hitl(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = {
                "server_id": "risk_mcp",
                "name": "Risk MCP",
                "description": "Risk description",
                "transport": "stdio",
                "command": "uv",
                "args": ["run", "python", "-m", "demo"],
                "risk_level": "high",
                "hitl_required": True,
            }
            (Path(tmpdir) / "risk_mcp.json").write_text(json.dumps(config), encoding="utf-8")
            registry = load_mcp_registry(base_dir=tmpdir)
            self.assertIn("risk_mcp", registry)
            server = registry["risk_mcp"]
            self.assertEqual(server.name, "Risk MCP")
            self.assertEqual(server.description, "Risk description")
            self.assertEqual(server.risk_level, "high")
            self.assertTrue(server.hitl_required)

    def test_build_toolset_12306_query_tickets(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            # 模拟 12306 MCP 配置（stdio）
            config = {
                "server_id": "12306",
                "transport": "stdio",
                "command": "uv",
                "args": ["run", "python", "-m", "mcp_12306.cli"],
                "tools": [],
            }
            config_path = Path(tmpdir) / "12306.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")

            # 模拟从 MCP 自描述中发现 query-tickets 工具
            with patch("service.common.tool_loader._get_stdio_tools") as mock_get_tools:
                mock_get_tools.return_value = [
                    MCPToolConfig(
                        name="query-tickets",
                        description="query 12306 tickets",
                        input_schema={
                            "type": "object",
                            "properties": {
                                "from_station": {"type": "string"},
                                "to_station": {"type": "string"},
                                "train_date": {"type": "string"},
                            },
                            "required": ["from_station", "to_station", "train_date"],
                        },
                    )
                ]
                tools = build_toolset([], ["12306"], mcp_dir=tmpdir)

            query_ticket_tool = next((tool for tool in tools if tool.name == "query-tickets"), None)
            self.assertIsNotNone(query_ticket_tool)
            self.assertEqual(query_ticket_tool.source, "mcp")
            self.assertEqual(query_ticket_tool.server_id, "12306")

            # 验证 handler 调用时，参数会原样传递到底层 stdio 调用
            with patch("service.common.tool_loader._call_stdio_tool") as mock_call:
                # 贴近真实 MCP 返回结构：业务结果在 content[0].text 中
                mock_call.return_value = {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {
                                    "success": True,
                                    "trains": [],
                                },
                                ensure_ascii=False,
                            ),
                        }
                    ],
                    "isError": False,
                }
                result = query_ticket_tool.handler(
                    from_station="南京",
                    to_station="杭州",
                    train_date="2026-03-01",
                )
                payload = _extract_mcp_text_json(result)
                self.assertIsNotNone(payload)
                self.assertEqual(payload.get("success"), True)
                self.assertEqual(mock_call.call_count, 1)
                _server, tool_name, arguments = mock_call.call_args.args
                self.assertEqual(tool_name, "query-tickets")
                self.assertEqual(arguments["from_station"], "南京")
                self.assertEqual(arguments["to_station"], "杭州")
                self.assertEqual(arguments["train_date"], "2026-03-01")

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
