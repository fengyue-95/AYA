"""LangChain 工具加载器（本地工具 + MCP 工具）。

职责：
- 根据 prompt_templates.tools / prompt_templates.mcp_servers 生成 LangChain Tool 列表
- 本地工具统一转换为 StructuredTool
- MCP 工具通过 langchain-mcp-adapters 的 MultiServerMCPClient 拉取

注意：
- 该模块仅负责“工具发现与封装”，不负责执行与业务编排
- MCP 工具自描述拉取使用异步接口，外层提供同步封装
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Iterable, Sequence, Tuple

from pydantic import Field, create_model

from langchain_core.tools import StructuredTool

from service.common.mcp_async_pool import get_mcp_tool_pool
from service.common.mcp_policy import MCPToolPolicy
from service.common.tool_loader import MCPServerConfig, ToolSpec, load_local_tool_registry, load_mcp_registry
from service.common.tool_runtime_events import emit_tool_request, emit_tool_response

logger = logging.getLogger(__name__)


_MCP_TOOL_CACHE: dict[Tuple[Any, ...], tuple[float, list[Any]]] = {}
_MCP_TOOL_CACHE_LOCK = threading.Lock()


def _coerce_tool_result_text(result: Any) -> str:
    """将工具输出统一规整为字符串，避免 Agent 回灌非字符串 content。"""
    if result is None:
        return ""
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        content = result.get("content")
        if isinstance(content, list):
            chunks: list[str] = []
            for part in content:
                if isinstance(part, dict):
                    text = part.get("text")
                    if isinstance(text, str) and text.strip():
                        chunks.append(text)
                elif isinstance(part, str) and part.strip():
                    chunks.append(part)
            if chunks:
                return "\n".join(chunks).strip()
    try:
        return json.dumps(result, ensure_ascii=False, default=str)
    except Exception:
        return str(result)


def _mcp_cache_key(server_id: str, server: MCPServerConfig) -> tuple[Any, ...]:
    """生成 MCP 工具缓存 key（服务配置变化后自动失效）。"""
    return (
        server_id,
        server.transport,
        server.base_url,
        server.command,
        tuple(server.args or []),
        tuple(sorted((server.env or {}).items())),
        server.cwd,
    )

@dataclass(frozen=True)
class LangChainToolBundle:
    """LangChain 工具加载结果。"""

    local_tools: list[Any]
    mcp_tools: list[Any]

    @property
    def all_tools(self) -> list[Any]:
        """合并后的工具列表（本地 + MCP）。"""
        return [*self.local_tools, *self.mcp_tools]


def _unique_ids(ids: Sequence[str]) -> list[str]:
    """清理并去重 MCP 服务器 ID 列表。"""
    out: list[str] = []
    seen = set()
    for value in ids or []:
        raw = str(value or "").strip()
        if not raw or raw in seen:
            continue
        seen.add(raw)
        out.append(raw)
    return out


def _json_schema_to_type(schema: dict[str, Any]) -> Any:
    """将 JSON Schema 的 type 转换为 Python 类型。

    只处理常见类型：string/number/integer/boolean/array/object。
    未识别的类型直接回退为 Any。
    """
    raw_type = schema.get("type")
    if isinstance(raw_type, list):
        # 允许 null 的场景：选择第一个非 null 类型
        raw_type = next((t for t in raw_type if t != "null"), None)
    if raw_type == "string":
        return str
    if raw_type == "integer":
        return int
    if raw_type == "number":
        return float
    if raw_type == "boolean":
        return bool
    if raw_type == "array":
        item_schema = schema.get("items") or {}
        item_type = _json_schema_to_type(item_schema)
        return list[item_type]
    if raw_type == "object":
        return dict
    return Any


def _build_args_schema(name: str, schema: dict[str, Any]) -> type:
    """由 JSON Schema 构建 Pydantic 模型（用于 StructuredTool 参数校验）。"""
    properties = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    fields: dict[str, tuple[Any, Field]] = {}
    for prop_name, prop_schema in properties.items():
        py_type = _json_schema_to_type(prop_schema or {})
        description = str(prop_schema.get("description") or "")
        if prop_name in required:
            # 必填字段：使用 Ellipsis 作为默认值
            fields[prop_name] = (py_type, Field(..., description=description))
        else:
            # 非必填字段：默认 None
            fields[prop_name] = (py_type | None, Field(None, description=description))

    return create_model(f"{name.title()}Args", **fields)


def _tool_spec_to_structured_tool(spec: ToolSpec) -> StructuredTool | None:
    """将 ToolSpec 转换为 LangChain StructuredTool。"""
    if spec.handler is None:
        return None

    args_schema = _build_args_schema(spec.name, spec.input_schema or {})

    def _is_success(raw: Any) -> bool:
        if isinstance(raw, dict):
            err = raw.get("error")
            if isinstance(err, str) and err.strip():
                return False
        return True

    def _safe_handler(**kwargs: Any) -> str:
        started = time.perf_counter()
        call_id = emit_tool_request(
            spec.name,
            {"tool_args": dict(kwargs or {})},
        )
        try:
            raw = spec.handler(**kwargs)
            text = _coerce_tool_result_text(raw)
            emit_tool_response(
                call_id=call_id,
                tool_name=spec.name,
                success=_is_success(raw),
                duration_ms=int((time.perf_counter() - started) * 1000),
                response={"output": text},
            )
            return text
        except Exception as exc:
            emit_tool_response(
                call_id=call_id,
                tool_name=spec.name,
                success=False,
                duration_ms=int((time.perf_counter() - started) * 1000),
                response={
                    "output": "",
                    "error_type": exc.__class__.__name__,
                    "error_message": str(exc),
                },
            )
            raise

    tool = StructuredTool.from_function(
        func=_safe_handler,
        name=spec.name,
        description=spec.description,
        args_schema=args_schema,
        return_direct=False,
    )
    # 附加元数据（便于日志与溯源）
    if tool.metadata is None:
        tool.metadata = {}
    tool.metadata.setdefault("source", spec.source)
    if spec.server_id:
        tool.metadata.setdefault("server_id", spec.server_id)
    return tool


def build_mcp_server_config(
    server_ids: Sequence[str],
    *,
    mcp_dir: str | None = None,
) -> dict[str, dict[str, Any]]:
    """根据 MCP JSON 配置构建 MultiServerMCPClient 的配置字典。"""
    ids = _unique_ids(server_ids)
    if not ids:
        return {}

    registry = load_mcp_registry(base_dir=mcp_dir)
    config: dict[str, dict[str, Any]] = {}
    for server_id in ids:
        server = registry.get(server_id)
        if server is None:
            continue
        mapped = _map_mcp_server(server)
        if mapped:
            config[server_id] = mapped
    return config


def _map_mcp_server(server: MCPServerConfig) -> dict[str, Any] | None:
    """将 MCPServerConfig 映射为 langchain-mcp-adapters 期望的结构。"""
    if server.transport == "stdio":
        if not server.command:
            return None
        return {
            "transport": "stdio",
            "command": server.command,
            "args": list(server.args or []),
            "env": dict(server.env or {}),
            "cwd": server.cwd,
        }

    if server.transport in {"sse", "http"}:
        if not server.base_url:
            return None
        cfg: dict[str, Any] = {
            # `http` 对应 streamable-http，`sse` 对应传统 SSE。
            "transport": server.transport,
            "url": server.base_url,
        }
        if server.headers:
            cfg["headers"] = dict(server.headers)
        return cfg

    logger.warning("未知 MCP transport，已跳过: server_id=%s", server.server_id)
    return None


async def _get_mcp_tools_async(server_config: dict[str, dict[str, Any]]) -> list[Any]:
    """异步获取 MCP 工具列表（LangChain Tool）。"""
    if not server_config:
        return []

    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("缺少依赖：langchain-mcp-adapters") from exc

    client = MultiServerMCPClient(server_config)
    tools = await client.get_tools()
    return list(tools or [])


def _get_cached_tools(cache_key: tuple[Any, ...], ttl_seconds: int) -> list[Any] | None:
    """读取缓存（过期则自动清理）。"""
    if ttl_seconds <= 0:
        return None
    with _MCP_TOOL_CACHE_LOCK:
        cached = _MCP_TOOL_CACHE.get(cache_key)
        if not cached:
            return None
        ts, tools = cached
        if time.time() - ts > ttl_seconds:
            _MCP_TOOL_CACHE.pop(cache_key, None)
            return None
        return tools


def _store_cached_tools(cache_key: tuple[Any, ...], tools: list[Any]) -> None:
    """写入缓存（线程安全）。"""
    with _MCP_TOOL_CACHE_LOCK:
        _MCP_TOOL_CACHE[cache_key] = (time.time(), tools)


def get_mcp_tools(
    server_ids: Sequence[str],
    *,
    mcp_dir: str | None = None,
    session_id: str | None = None,
) -> list[Any]:
    """同步封装：获取 MCP 工具列表（内部使用 asyncio.run）。"""
    ids = _unique_ids(server_ids)
    if not ids:
        return []

    registry = load_mcp_registry(base_dir=mcp_dir)
    ttl_seconds = int(os.getenv("MCP_TOOL_CACHE_TTL", "300"))
    pooled_tools: list[Any] = []
    pool = get_mcp_tool_pool()

    for server_id in ids:
        server = registry.get(server_id)
        if server is None:
            continue
        cache_key = _mcp_cache_key(server_id, server)
        cached = _get_cached_tools(cache_key, ttl_seconds)
        if cached is not None:
            pooled_tools.extend(cached)
            continue

        config = build_mcp_server_config([server_id], mcp_dir=mcp_dir)
        if not config:
            continue

        try:
            tools = asyncio.run(_get_mcp_tools_async(config))
        except RuntimeError as exc:
            logger.warning("MCP 工具加载失败: %s", exc)
            continue
        except Exception as exc:
            logger.warning("MCP 工具加载异常: %s", exc)
            continue

        wrapped_tools: list[Any] = []
        for tool in tools:
            policy = MCPToolPolicy(
                server_id=server_id,
                tool_name=str(getattr(tool, "name", "") or ""),
                risk_level=str(server.risk_level or "low"),
                hitl_required=bool(server.hitl_required),
            )
            wrapped = pool.wrap_tool(
                tool,
                server_id=server_id,
                session_id=session_id,
                policy=policy,
            )
            wrapped_tools.append(wrapped)
        _store_cached_tools(cache_key, wrapped_tools)
        pooled_tools.extend(wrapped_tools)

    return pooled_tools


def build_langchain_toolset(
    tool_names: Iterable[str],
    mcp_servers: Iterable[str],
    *,
    local_dir: str | None = None,
    mcp_dir: str | None = None,
    session_id: str | None = None,
) -> LangChainToolBundle:
    """根据模板字段构建 LangChain 工具列表。

    - tool_names：本地工具名称列表
    - mcp_servers：MCP 服务器 ID 列表
    """
    local_registry = load_local_tool_registry(base_dir=local_dir)

    local_tools: list[Any] = []
    for name in [x for x in tool_names if x]:
        spec = local_registry.get(name)
        if spec is None:
            continue
        tool = _tool_spec_to_structured_tool(spec)
        if tool is not None:
            local_tools.append(tool)

    mcp_tools: list[Any] = []
    if mcp_servers:
        mcp_tools = get_mcp_tools(mcp_servers, mcp_dir=mcp_dir, session_id=session_id)
        # 标记 MCP 来源（若适配器未填充元数据）
        for tool in mcp_tools:
            metadata = getattr(tool, "metadata", None)
            if metadata is None:
                try:
                    tool.metadata = {}
                    metadata = tool.metadata
                except Exception:
                    metadata = None
            if isinstance(metadata, dict):
                metadata.setdefault("source", "mcp")

    return LangChainToolBundle(local_tools=local_tools, mcp_tools=mcp_tools)
