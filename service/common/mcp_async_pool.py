"""MCP 工具异步池化封装。

职责：
- 为 MCP 工具调用提供并发限制与异步执行
- 通过 BlockingPortal 在同步上下文中调用 async 工具
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, Dict

import anyio
from langchain_core.tools import StructuredTool

from service.common.async_portal import get_portal
from service.common.langfuse_integration import log_tool_call


class MCPToolPool:
    """按 server_id 维度的异步工具池。"""

    def __init__(self, max_concurrency: int) -> None:
        self._max_concurrency = max_concurrency
        self._semaphores: Dict[str, anyio.Semaphore] = {}
        self._lock = threading.Lock()

    def _get_semaphore(self, server_id: str) -> anyio.Semaphore:
        """获取或创建 server_id 对应的信号量。"""
        with self._lock:
            semaphore = self._semaphores.get(server_id)
            if semaphore is None:
                semaphore = anyio.Semaphore(self._max_concurrency)
                self._semaphores[server_id] = semaphore
            return semaphore

    async def _call_async(
        self,
        tool: Any,
        server_id: str,
        session_id: str | None,
        args: dict[str, Any],
    ) -> Any:
        """异步调用工具（含并发控制与 Langfuse 记录）。"""
        semaphore = self._get_semaphore(server_id)
        start = time.monotonic()
        async with semaphore:
            wait_ms = (time.monotonic() - start) * 1000
            if wait_ms >= 1:
                logger.info(
                    "mcp pool wait: server_id=%s wait_ms=%.2f",
                    server_id,
                    wait_ms,
                )
            error_msg = None
            result: Any = None
            try:
                result = await tool.ainvoke(args)
            except Exception as exc:
                error_msg = str(exc)
                raise
            finally:
                log_tool_call(
                    session_id=session_id,
                    tool_name=getattr(tool, "name", "unknown"),
                    tool_source="mcp",
                    tool_server_id=server_id,
                    tool_args=args,
                    tool_result=result,
                    error=error_msg,
                )
            return result

    def call(self, tool: Any, server_id: str, session_id: str | None, args: dict[str, Any]) -> Any:
        """同步调用工具（内部通过 BlockingPortal 执行异步逻辑）。"""
        portal = get_portal()
        return portal.call(self._call_async, tool, server_id, session_id, args)

    def wrap_tool(
        self,
        tool: Any,
        *,
        server_id: str,
        session_id: str | None = None,
    ) -> StructuredTool:
        """将 MCP Tool 包装为带池化能力的 StructuredTool。"""
        name = getattr(tool, "name", "mcp_tool")
        description = getattr(tool, "description", "") or ""
        args_schema = getattr(tool, "args_schema", None)

        def _sync_call(**kwargs: Any) -> Any:
            return self.call(tool, server_id, session_id, kwargs)

        async def _async_call(**kwargs: Any) -> Any:
            return await self._call_async(tool, server_id, session_id, kwargs)

        wrapped = StructuredTool.from_function(
            func=_sync_call,
            coroutine=_async_call,
            name=name,
            description=description,
            args_schema=args_schema,
            infer_schema=args_schema is None,
            return_direct=False,
        )

        if wrapped.metadata is None:
            wrapped.metadata = {}
        wrapped.metadata.setdefault("source", "mcp")
        wrapped.metadata.setdefault("server_id", server_id)
        return wrapped


_POOL: MCPToolPool | None = None
_POOL_LOCK = threading.Lock()
logger = logging.getLogger(__name__)


def get_mcp_tool_pool() -> MCPToolPool:
    """获取 MCP 工具池（惰性初始化）。"""
    global _POOL
    if _POOL is not None:
        return _POOL

    with _POOL_LOCK:
        if _POOL is not None:
            return _POOL
        max_concurrency = int(os.getenv("MCP_TOOL_POOL_MAX_CONCURRENCY", "4"))
        _POOL = MCPToolPool(max_concurrency=max_concurrency)
        logger.info("mcp pool created: max_concurrency=%d", max_concurrency)
        return _POOL
