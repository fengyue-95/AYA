from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api import mcp as mcp_api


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
