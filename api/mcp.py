"""MCP 服务列表 API。"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from service.common.mcp_registry import load_mcp_registry

router = APIRouter()


class MCPServerItem(BaseModel):
    """单个 MCP 服务展示项。"""

    server_id: str = Field(description="服务唯一 ID")
    name: str = Field(default="", description="展示名称")
    description: str = Field(default="", description="服务描述")
    transport: str = Field(description="传输类型（http/sse/stdio）")
    enabled: bool = Field(description="是否启用")
    risk_level: str = Field(description="风险等级（low/medium/high）")
    hitl_required: bool = Field(description="是否需要人工确认")
    tools_declared_count: int = Field(description="配置声明的工具数量")
    tool_names: list[str] = Field(default_factory=list, description="配置声明的工具名列表")


class MCPServerListResponse(BaseModel):
    """MCP 服务列表响应。"""

    total: int = Field(description="服务数量")
    servers: list[MCPServerItem] = Field(default_factory=list, description="服务列表")


@router.get("/mcp/servers", response_model=MCPServerListResponse)
def list_mcp_servers() -> MCPServerListResponse:
    """返回当前已加载的 MCP 服务清单。"""
    registry = load_mcp_registry()
    servers = sorted(registry.values(), key=lambda item: str(item.server_id or ""))
    rows = [
        MCPServerItem(
            server_id=server.server_id,
            name=str(getattr(server, "name", "") or "").strip(),
            description=str(getattr(server, "description", "") or "").strip(),
            transport=server.transport,
            enabled=bool(server.enabled),
            risk_level=str(server.risk_level or "low"),
            hitl_required=bool(server.hitl_required),
            tools_declared_count=len(server.tools or []),
            tool_names=[str(tool.name or "") for tool in list(server.tools or []) if str(tool.name or "").strip()],
        )
        for server in servers
    ]
    return MCPServerListResponse(total=len(rows), servers=rows)
