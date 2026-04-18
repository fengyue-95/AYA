"""MCP 服务列表 API。"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from backend.service.common.langchain_tool_loader import LangChainToolBundle, build_langchain_toolset
from backend.service.common.mcp_registry import load_mcp_registry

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


class ToolParameterItem(BaseModel):
    """工具参数摘要。"""

    name: str = Field(description="参数名")
    required: bool = Field(description="是否必填")
    type: str = Field(default="", description="参数类型")
    description: str = Field(default="", description="参数描述")


class ToolSummaryItem(BaseModel):
    """单个工具摘要。"""

    name: str = Field(description="工具名")
    description: str = Field(default="", description="工具说明")
    required_params: list[str] = Field(default_factory=list, description="必填参数")
    optional_params: list[str] = Field(default_factory=list, description="可选参数")
    parameters: list[ToolParameterItem] = Field(default_factory=list, description="参数明细")
    input_schema: dict = Field(default_factory=dict, description="输入 schema")


class ToolSummaryRequest(BaseModel):
    """工具摘要调试请求。"""

    tool_names: list[str] = Field(default_factory=list, description="本地工具名列表")
    mcp_servers: list[str] = Field(default_factory=list, description="MCP 服务 ID 列表")
    session_id: str | None = Field(default=None, description="可选 session_id，用于复用运行时上下文")


class ToolSummaryResponse(BaseModel):
    """工具摘要调试响应。"""

    local_count: int = Field(description="本地工具数量")
    mcp_count: int = Field(description="MCP 工具数量")
    total_count: int = Field(description="合并工具数量")
    local_tools: list[ToolSummaryItem] = Field(default_factory=list, description="本地工具摘要")
    mcp_tools: list[ToolSummaryItem] = Field(default_factory=list, description="MCP 工具摘要")
    all_tools: list[ToolSummaryItem] = Field(default_factory=list, description="合并工具摘要")


def _to_tool_summary_rows(rows: list[dict]) -> list[ToolSummaryItem]:
    """将摘要字典转换为响应模型。"""
    return [
        ToolSummaryItem(
            name=str(item.get("name") or ""),
            description=str(item.get("description") or ""),
            required_params=[str(x or "") for x in list(item.get("required_params") or []) if str(x or "").strip()],
            optional_params=[str(x or "") for x in list(item.get("optional_params") or []) if str(x or "").strip()],
            parameters=[
                ToolParameterItem(
                    name=str(param.get("name") or ""),
                    required=bool(param.get("required")),
                    type=str(param.get("type") or ""),
                    description=str(param.get("description") or ""),
                )
                for param in list(item.get("parameters") or [])
                if isinstance(param, dict)
            ],
            input_schema=dict(item.get("input_schema") or {}),
        )
        for item in rows
        if isinstance(item, dict)
    ]


def summarize_tool_bundle(bundle: LangChainToolBundle) -> ToolSummaryResponse:
    """将 LangChainToolBundle 转成可序列化的调试摘要。"""
    local_rows = _to_tool_summary_rows(bundle.all_tool_summaries[: len(bundle.local_tools)])
    all_rows = _to_tool_summary_rows(bundle.all_tool_summaries)
    mcp_rows = _to_tool_summary_rows(bundle.all_tool_summaries[len(bundle.local_tools):])
    return ToolSummaryResponse(
        local_count=len(local_rows),
        mcp_count=len(mcp_rows),
        total_count=len(all_rows),
        local_tools=local_rows,
        mcp_tools=mcp_rows,
        all_tools=all_rows,
    )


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


@router.post("/mcp/toolset/summary", response_model=ToolSummaryResponse)
def summarize_toolset(payload: ToolSummaryRequest) -> ToolSummaryResponse:
    """返回指定工具集合的调试摘要。"""
    bundle = build_langchain_toolset(
        payload.tool_names,
        payload.mcp_servers,
        session_id=payload.session_id,
    )
    return summarize_tool_bundle(bundle)
