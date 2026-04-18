from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api import mcp as mcp_api
from backend.service.common.langchain_tool_loader import LangChainToolBundle


def test_list_mcp_servers_returns_sorted_rows(monkeypatch) -> None:
    class _Tool:
        def __init__(self, name: str) -> None:
            self.name = name

    class _Server:
        def __init__(
            self,
            *,
            server_id: str,
            name: str,
            description: str,
            transport: str,
            enabled: bool,
            risk_level: str,
            hitl_required: bool,
            tool_names: list[str],
        ) -> None:
            self.server_id = server_id
            self.name = name
            self.description = description
            self.transport = transport
            self.enabled = enabled
            self.risk_level = risk_level
            self.hitl_required = hitl_required
            self.tools = [_Tool(name) for name in tool_names]

    monkeypatch.setattr(
        mcp_api,
        "load_mcp_registry",
        lambda: {
            "zeta": _Server(
                server_id="zeta",
                name="Zeta Search",
                description="zeta desc",
                transport="sse",
                enabled=True,
                risk_level="high",
                hitl_required=True,
                tool_names=["search"],
            ),
            "alpha": _Server(
                server_id="alpha",
                name="Alpha Tools",
                description="alpha desc",
                transport="stdio",
                enabled=True,
                risk_level="low",
                hitl_required=False,
                tool_names=["query", "ping"],
            ),
        },
    )

    result = mcp_api.list_mcp_servers()
    assert result.total == 2
    assert [item.server_id for item in result.servers] == ["alpha", "zeta"]
    assert result.servers[0].name == "Alpha Tools"
    assert result.servers[0].description == "alpha desc"
    assert result.servers[0].tools_declared_count == 2
    assert result.servers[0].tool_names == ["query", "ping"]
    assert result.servers[1].risk_level == "high"
    assert result.servers[1].hitl_required is True


def test_summarize_toolset_returns_local_mcp_and_merged_rows(monkeypatch) -> None:
    class _Tool:
        def __init__(self, name: str, description: str, required: list[str], optional: list[str]) -> None:
            self.name = name
            self.description = description
            self.metadata = {
                "tool_summary": {
                    "name": name,
                    "description": description,
                    "required_params": required,
                    "optional_params": optional,
                    "parameters": [
                        {
                            "name": item,
                            "required": True,
                            "type": "string",
                            "description": f"{item} desc",
                        }
                        for item in required
                    ]
                    + [
                        {
                            "name": item,
                            "required": False,
                            "type": "string",
                            "description": f"{item} desc",
                        }
                        for item in optional
                    ],
                    "input_schema": {
                        "type": "object",
                        "properties": {
                            item: {"type": "string", "description": f"{item} desc"}
                            for item in [*required, *optional]
                        },
                        "required": required,
                    },
                }
            }

    local_tool = _Tool("send_email", "send mail", ["to", "subject"], ["cc"])
    mcp_tool = _Tool("query_ticket", "query ticket", ["from_station"], ["date"])

    monkeypatch.setattr(
        mcp_api,
        "build_langchain_toolset",
        lambda tool_names, mcp_servers, session_id=None: LangChainToolBundle(
            local_tools=[local_tool] if tool_names else [],
            mcp_tools=[mcp_tool] if mcp_servers else [],
        ),
    )

    result = mcp_api.summarize_toolset(
        mcp_api.ToolSummaryRequest(
            tool_names=["send_email"],
            mcp_servers=["12306"],
            session_id="sess-1",
        )
    )

    assert result.local_count == 1
    assert result.mcp_count == 1
    assert result.total_count == 2
    assert result.local_tools[0].name == "send_email"
    assert result.local_tools[0].description == "send mail"
    assert result.local_tools[0].required_params == ["to", "subject"]
    assert result.local_tools[0].optional_params == ["cc"]
    assert result.local_tools[0].parameters[0].name == "to"
    assert result.mcp_tools[0].name == "query_ticket"
    assert result.all_tools[1].optional_params == ["date"]
