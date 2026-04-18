"""MCP 工具异步池化封装。

职责：
- 为 MCP 工具调用提供并发限制与异步执行
- 通过 BlockingPortal 在同步上下文中调用 async 工具
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any, Dict

import anyio
from langchain_core.tools import StructuredTool

from backend.service.common.async_portal import get_portal
from backend.service.common.langfuse_integration import log_tool_call
from backend.service.common.mcp_policy import (
    MCPToolPolicy,
    PolicyDecision,
    evaluate_mcp_tool_policy,
)
from backend.service.common.tool_runtime_events import emit_tool_request, emit_tool_response


def _coerce_tool_result_text(result: Any) -> str:
    """将工具结果规整为字符串，避免下游消息 content 出现 list/dict。"""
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
                # 对仅提供同步 func 的 StructuredTool，ainvoke 可能在当前事件循环线程内
                # 触发底层 anyio.run，导致 "Already running asyncio in this thread"。
                # 这类工具改为线程池执行 invoke，避免事件循环重入。
                if isinstance(tool, StructuredTool) and getattr(tool, "coroutine", None) is None:
                    result = await anyio.to_thread.run_sync(tool.invoke, args)
                elif hasattr(tool, "ainvoke"):
                    result = await tool.ainvoke(args)
                elif hasattr(tool, "invoke"):
                    result = await anyio.to_thread.run_sync(tool.invoke, args)
                else:
                    raise RuntimeError(f"tool is not invokable: {getattr(tool, 'name', 'unknown')}")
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

    @staticmethod
    def _deny_by_policy(decision: PolicyDecision, policy: MCPToolPolicy) -> None:
        """将策略拒绝转为统一异常，便于上层识别与审计。"""
        raise PermissionError(
            (
                f"{decision.reason_code}: {decision.message}; "
                f"server={policy.server_id} tool={policy.tool_name} "
                f"risk={policy.risk_level} hitl_required={policy.hitl_required}"
            )
        )

    def wrap_tool(
        self,
        tool: Any,
        *,
        server_id: str,
        session_id: str | None = None,
        policy: MCPToolPolicy | None = None,
    ) -> StructuredTool:
        """将 MCP Tool 包装为带池化能力的 StructuredTool。"""
        name = getattr(tool, "name", "mcp_tool")
        description = getattr(tool, "description", "") or ""
        args_schema = getattr(tool, "args_schema", None)
        effective_policy = policy or MCPToolPolicy(server_id=server_id, tool_name=str(name))
        mcp_meta = {
            "tool_source": "mcp",
            "tool_server_id": server_id,
            "risk_level": str(effective_policy.risk_level or "low"),
            "hitl_required": bool(effective_policy.hitl_required),
        }

        def _sync_call(**kwargs: Any) -> Any:
            started = time.perf_counter()
            call_id = emit_tool_request(
                str(name),
                {
                    "tool_args": dict(kwargs or {}),
                    "_tool_meta": dict(mcp_meta),
                },
                event_meta=mcp_meta,
            )
            try:
                decision = evaluate_mcp_tool_policy(effective_policy)
                if not decision.allowed:
                    self._deny_by_policy(decision, effective_policy)
                raw = self.call(tool, server_id, session_id, kwargs)
                text = _coerce_tool_result_text(raw)
                emit_tool_response(
                    call_id=call_id,
                    tool_name=str(name),
                    success=True,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    response={
                        "output": text,
                        "_tool_meta": dict(mcp_meta),
                    },
                    event_meta=mcp_meta,
                )
                return text
            except Exception as exc:
                emit_tool_response(
                    call_id=call_id,
                    tool_name=str(name),
                    success=False,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    response={
                        "output": "",
                        "error_type": exc.__class__.__name__,
                        "error_message": str(exc),
                        "_tool_meta": dict(mcp_meta),
                    },
                    event_meta=mcp_meta,
                )
                raise

        async def _async_call(**kwargs: Any) -> Any:
            started = time.perf_counter()
            call_id = emit_tool_request(
                str(name),
                {
                    "tool_args": dict(kwargs or {}),
                    "_tool_meta": dict(mcp_meta),
                },
                event_meta=mcp_meta,
            )
            try:
                decision = evaluate_mcp_tool_policy(effective_policy)
                if not decision.allowed:
                    self._deny_by_policy(decision, effective_policy)
                raw = await self._call_async(tool, server_id, session_id, kwargs)
                text = _coerce_tool_result_text(raw)
                emit_tool_response(
                    call_id=call_id,
                    tool_name=str(name),
                    success=True,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    response={
                        "output": text,
                        "_tool_meta": dict(mcp_meta),
                    },
                    event_meta=mcp_meta,
                )
                return text
            except Exception as exc:
                emit_tool_response(
                    call_id=call_id,
                    tool_name=str(name),
                    success=False,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    response={
                        "output": "",
                        "error_type": exc.__class__.__name__,
                        "error_message": str(exc),
                        "_tool_meta": dict(mcp_meta),
                    },
                    event_meta=mcp_meta,
                )
                raise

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
        wrapped.metadata.setdefault("risk_level", effective_policy.risk_level)
        wrapped.metadata.setdefault("hitl_required", effective_policy.hitl_required)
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
