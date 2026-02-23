"""动态工具加载器（本地工具 + MCP 服务）。

说明：
- 本地工具扫描 `tool/local`，模块需暴露 TOOL_SPECS 或 get_tool_specs()
- MCP 服务扫描 `tool/mcp` 下的 JSON 配置
- 工具加载失败不会中断主流程（仅跳过并记录日志）
"""
from __future__ import annotations

import importlib.util
import json
import logging
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ToolSpec:
    """工具规范（统一结构）。"""

    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[..., Any] | None = None
    source: str = "local"
    server_id: str | None = None

    def to_openai_tool(self) -> dict[str, Any]:
        """转换为 OpenAI tools 参数格式。"""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.input_schema,
            },
        }


@dataclass(frozen=True)
class MCPToolConfig:
    """MCP 工具配置（来自 JSON）。"""

    name: str
    description: str
    input_schema: dict[str, Any]
    path: str | None = None
    method: str = "POST"


@dataclass(frozen=True)
class MCPServerConfig:
    """MCP 服务配置（来自 JSON）。"""

    server_id: str
    transport: str
    base_url: str | None
    headers: dict[str, str]
    timeout: int
    command: str | None
    args: list[str]
    env: dict[str, str]
    cwd: str | None
    tools: list[MCPToolConfig]


# stdio 工具发现缓存：避免每次请求都重复拉起 MCP 进程
_STDIO_TOOL_CACHE: dict[tuple[Any, ...], list[MCPToolConfig]] = {}
_STDIO_TOOL_CACHE_LOCK = threading.Lock()


def _default_tool_root() -> Path:
    """获取 tool 根目录（默认为项目根下的 tool/）。"""
    return Path(__file__).resolve().parents[2] / "tool"


def _default_local_dir() -> Path:
    """本地工具目录。"""
    return _default_tool_root() / "local"


def _default_mcp_dir() -> Path:
    """MCP 服务配置目录。"""
    return _default_tool_root() / "mcp"


def _load_module_from_path(path: Path) -> Any:
    """从指定路径动态加载 Python 模块。"""
    module_name = f"tool_local_{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载模块: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _spec_from_obj(obj: Any) -> ToolSpec | None:
    """将模块导出对象统一解析为 ToolSpec。"""
    if isinstance(obj, ToolSpec):
        return obj
    if isinstance(obj, dict):
        name = obj.get("name")
        description = obj.get("description") or ""
        input_schema = obj.get("input_schema") or {}
        handler = obj.get("handler")
        if not name:
            return None
        return ToolSpec(
            name=str(name),
            description=str(description),
            input_schema=dict(input_schema),
            handler=handler,
            source=str(obj.get("source") or "local"),
            server_id=obj.get("server_id"),
        )
    return None


@lru_cache(maxsize=1)
def load_local_tool_registry(base_dir: str | None = None) -> dict[str, ToolSpec]:
    """扫描本地工具并构建注册表。

    - 只扫描 .py 文件
    - 读取 TOOL_SPECS 或 get_tool_specs()
    - 结果缓存以降低运行时开销
    """
    registry: dict[str, ToolSpec] = {}
    local_dir = Path(base_dir) if base_dir else _default_local_dir()
    if not local_dir.exists():
        return registry

    for item in local_dir.iterdir():
        # 跳过非 Python 文件或私有模块
        if item.suffix != ".py" or item.name.startswith("_"):
            continue
        # 跳过常见基础模块（不包含 TOOL_SPECS）。
        if item.stem in {"base", "logger"}:
            continue
        try:
            module = _load_module_from_path(item)
        except Exception as exc:  # noqa: BLE001
            logger.warning("load local tool module failed: path=%s err=%s", item, exc)
            continue
        specs: list[Any] = []
        try:
            if hasattr(module, "TOOL_SPECS"):
                specs = list(getattr(module, "TOOL_SPECS") or [])
            elif hasattr(module, "get_tool_specs"):
                specs = list(module.get_tool_specs() or [])
        except Exception as exc:  # noqa: BLE001
            logger.warning("read TOOL_SPECS failed: module=%s err=%s", item, exc)
            continue
        for raw in specs:
            spec = _spec_from_obj(raw)
            if spec is None:
                continue
            registry[spec.name] = spec
    return registry


@lru_cache(maxsize=1)
def load_mcp_registry(base_dir: str | None = None) -> dict[str, MCPServerConfig]:
    """扫描 MCP 配置并构建服务注册表。

    支持两类 transport：
    - http：必须提供 base_url
    - stdio：必须提供 command
    """
    registry: dict[str, MCPServerConfig] = {}
    mcp_dir = Path(base_dir) if base_dir else _default_mcp_dir()
    if not mcp_dir.exists():
        return registry

    for item in mcp_dir.iterdir():
        # 仅支持 JSON 配置
        if item.suffix not in {".json"}:
            continue
        data = json.loads(item.read_text(encoding="utf-8"))
        server_id = str(data.get("server_id") or item.stem)
        transport = str(data.get("transport") or "http").strip().lower()
        base_url = str(data.get("base_url") or "").strip() or None
        command = str(data.get("command") or "").strip() or None
        args = [str(arg) for arg in (data.get("args") or [])]
        env = {str(k): str(v) for k, v in (data.get("env") or {}).items()}
        cwd = str(data.get("cwd") or "").strip() or None
        # 运行时校验：http 必须有 base_url；stdio 必须有 command
        if transport == "http" and not base_url:
            continue
        if transport == "stdio" and not command:
            continue
        headers = {str(k): str(v) for k, v in (data.get("headers") or {}).items()}
        timeout = int(data.get("timeout") or 15)
        tools: list[MCPToolConfig] = []
        for raw_tool in data.get("tools") or []:
            if not isinstance(raw_tool, dict):
                continue
            name = raw_tool.get("name")
            if not name:
                continue
            tools.append(
                MCPToolConfig(
                    name=str(name),
                    description=str(raw_tool.get("description") or ""),
                    input_schema=dict(raw_tool.get("input_schema") or {}),
                    path=raw_tool.get("path"),
                    method=str(raw_tool.get("method") or "POST"),
                )
            )
        registry[server_id] = MCPServerConfig(
            server_id=server_id,
            transport=transport,
            base_url=base_url,
            headers=headers,
            timeout=timeout,
            command=command,
            args=args,
            env=env,
            cwd=cwd,
            tools=tools,
        )
    return registry


def _http_json(
    method: str,
    url: str,
    data: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 15,
) -> dict[str, Any]:
    """简单 HTTP JSON 请求封装（仅用于 MCP http 传输）。"""
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=body, method=method.upper())
    req.add_header("Content-Type", "application/json")
    if headers:
        for key, value in headers.items():
            req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8")
        raise RuntimeError(f"HTTP {exc.code} error: {detail}") from exc


def _build_mcp_handler(server: MCPServerConfig, tool: MCPToolConfig) -> Callable[..., Any]:
    """构造 MCP 工具调用 handler（支持 http / stdio）。"""

    def _stdio_call(**kwargs: Any) -> Any:
        """stdio 模式调用 MCP 工具（同步封装）。"""
        return _call_stdio_tool(server, tool.name, kwargs)

    def _handler(**kwargs: Any) -> Any:
        if server.transport == "http" and server.base_url:
            path = tool.path or f"/tools/{tool.name}"
            url = f"{server.base_url.rstrip('/')}{path}"
            payload = {"arguments": kwargs}
            return _http_json(
                tool.method,
                url,
                data=payload,
                headers=server.headers,
                timeout=server.timeout,
            )
        if server.transport == "stdio":
            return _stdio_call(**kwargs)
        raise RuntimeError(f"MCP transport not supported: {server.transport}")

    return _handler


def _stdio_cache_key(server: MCPServerConfig) -> tuple[Any, ...]:
    """生成 stdio MCP 工具缓存 key（命令 + 参数 + 环境）。"""
    env_items = tuple(sorted((server.env or {}).items()))
    args = tuple(server.args or [])
    return (server.server_id, server.command, args, env_items, server.cwd)


def _discover_stdio_tools(server: MCPServerConfig) -> list[MCPToolConfig]:
    """通过 MCP stdio 协议拉取工具自描述，并转换为 MCPToolConfig 列表。"""
    if server.transport != "stdio" or not server.command:
        return []

    try:
        # 延迟导入，避免在未安装 MCP 依赖时直接崩溃
        import anyio
        from mcp.client.session import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client
    except Exception as exc:  # pragma: no cover - 仅在依赖缺失时触发
        logger.warning("mcp stdio import failed: server=%s err=%s", server.server_id, exc)
        return []

    async def _list_tools() -> list[MCPToolConfig]:
        """启动 MCP 进程并调用 tools/list 获取工具清单。"""
        params = StdioServerParameters(
            command=server.command,
            args=server.args or [],
            env=server.env or None,
            cwd=server.cwd,
        )
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.list_tools()
                tools: list[MCPToolConfig] = []
                for tool in result.tools:
                    tools.append(
                        MCPToolConfig(
                            name=tool.name,
                            description=tool.description or "",
                            input_schema=dict(tool.inputSchema or {}),
                            path=None,
                            method="STDIO",
                        )
                    )
                return tools

    try:
        if server.timeout and server.timeout > 0:
            async def _with_timeout() -> list[MCPToolConfig]:
                # 超时兜底，避免 stdio 进程卡死拖慢请求
                with anyio.fail_after(server.timeout):
                    return await _list_tools()
            return anyio.run(_with_timeout)
        return anyio.run(_list_tools)
    except Exception as exc:
        logger.warning(
            "mcp stdio tool discovery failed: server=%s err=%s",
            server.server_id,
            exc,
        )
        return []


def _get_stdio_tools(server: MCPServerConfig) -> list[MCPToolConfig]:
    """获取 stdio MCP 工具列表（带缓存）。"""
    cache_key = _stdio_cache_key(server)
    with _STDIO_TOOL_CACHE_LOCK:
        cached = _STDIO_TOOL_CACHE.get(cache_key)
    if cached is not None:
        return cached

    tools = _discover_stdio_tools(server)
    if tools:
        with _STDIO_TOOL_CACHE_LOCK:
            _STDIO_TOOL_CACHE[cache_key] = tools
    return tools


def _call_stdio_tool(
    server: MCPServerConfig,
    tool_name: str,
    arguments: dict[str, Any] | None,
) -> dict[str, Any]:
    """通过 MCP stdio 调用指定工具，并返回 JSON 结果。"""
    if server.transport != "stdio" or not server.command:
        raise RuntimeError(f"MCP transport not supported: {server.transport}")

    try:
        # 延迟导入，避免在未安装 MCP 依赖时直接崩溃
        import anyio
        from mcp.client.session import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client
    except Exception as exc:  # pragma: no cover - 仅在依赖缺失时触发
        logger.warning("mcp stdio import failed: server=%s err=%s", server.server_id, exc)
        raise RuntimeError("mcp stdio dependency missing") from exc

    async def _call() -> dict[str, Any]:
        """启动 MCP 进程并调用 tools/call 执行工具。"""
        params = StdioServerParameters(
            command=server.command,
            args=server.args or [],
            env=server.env or None,
            cwd=server.cwd,
        )
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool(
                    name=tool_name,
                    arguments=arguments or {},
                )
                # 统一返回 JSON 结构，便于 LLM 消费
                return result.model_dump(exclude_none=True)

    try:
        if server.timeout and server.timeout > 0:
            async def _with_timeout() -> dict[str, Any]:
                # 超时兜底，避免 stdio 进程卡死拖慢请求
                with anyio.fail_after(server.timeout):
                    return await _call()
            return anyio.run(_with_timeout)
        return anyio.run(_call)
    except Exception as exc:
        logger.warning(
            "mcp stdio tool call failed: server=%s tool=%s err=%s",
            server.server_id,
            tool_name,
            exc,
        )
        raise


def build_toolset(
    tool_names: Iterable[str],
    mcp_servers: Iterable[str],
    *,
    local_dir: str | None = None,
    mcp_dir: str | None = None,
) -> list[ToolSpec]:
    """根据模板字段构建本次请求可用工具列表。

    - 先加载本地工具，再加载 MCP 工具
    - 同名工具后加载的会覆盖前者（按当前顺序）
    """
    tools: list[ToolSpec] = []
    tool_names = [name for name in tool_names if name]
    mcp_servers = [name for name in mcp_servers if name]

    local_registry = load_local_tool_registry(base_dir=local_dir)
    # 本地工具按名称过滤
    for name in tool_names:
        spec = local_registry.get(name)
        if spec is not None:
            tools.append(spec)

    mcp_registry = load_mcp_registry(base_dir=mcp_dir)
    # MCP 工具按 server_id 拉取（缺失则跳过）
    for server_id in mcp_servers:
        server = mcp_registry.get(server_id)
        if server is None:
            continue
        resolved_tools = server.tools
        # stdio 模式：如果未显式提供 tools，则尝试走自描述拉取
        if server.transport == "stdio" and not resolved_tools:
            resolved_tools = _get_stdio_tools(server)
        if not resolved_tools:
            # 若未提供具体工具清单，注册一个占位工具，便于前端与日志可见
            # （建议在配置中补齐 tools 列表，或实现 MCP 工具自描述拉取）
            tools.append(
                ToolSpec(
                    name=f"{server.server_id}_mcp",
                    description=f"MCP 服务占位工具：{server.server_id}",
                    input_schema={
                        "type": "object",
                        "properties": {
                            "tool_name": {"type": "string", "description": "MCP 工具名"},
                            "arguments": {"type": "object", "description": "MCP 工具参数"},
                        },
                        "required": ["tool_name"],
                        "additionalProperties": False,
                    },
                    handler=lambda **_: {
                        "error": "MCP tools 未配置，需补齐 tools 列表或实现工具自描述拉取。"
                    },
                    source="mcp",
                    server_id=server.server_id,
                )
            )
            continue
        for tool in resolved_tools:
            tools.append(
                ToolSpec(
                    name=tool.name,
                    description=tool.description,
                    input_schema=tool.input_schema,
                    handler=_build_mcp_handler(server, tool),
                    source="mcp",
                    server_id=server.server_id,
                )
            )

    return tools


def reset_tool_caches() -> None:
    """清空缓存（测试或热加载时使用）。"""
    load_local_tool_registry.cache_clear()
    load_mcp_registry.cache_clear()
    with _STDIO_TOOL_CACHE_LOCK:
        _STDIO_TOOL_CACHE.clear()
