"""记忆服务包入口（统一对外导出）。

对业务方建议用法：
1) from backend.service.memory import get_memory_service
2) memory = get_memory_service()
3) 调用 memory.add/search/summary/forget/consolidate

说明：
- 这里提供单例，避免调用方反复创建服务对象；
- MemoryService 本身无外部连接状态，单例主要是统一使用姿势。
"""
from __future__ import annotations

from backend.service.memory.memory_service import (
    MemoryAddInput,
    MemoryAddResult,
    MemoryConsolidateInput,
    MemoryConsolidateResult,
    MemoryForgetInput,
    MemoryForgetResult,
    MemorySearchInput,
    MemorySearchItem,
    MemorySearchResult,
    MemoryService,
    MemorySummaryInput,
    MemorySummaryResult,
)

_MEMORY_SERVICE_SINGLETON: MemoryService | None = None


def get_memory_service() -> MemoryService:
    """获取全局 MemoryService 单例。"""
    global _MEMORY_SERVICE_SINGLETON
    if _MEMORY_SERVICE_SINGLETON is None:
        _MEMORY_SERVICE_SINGLETON = MemoryService()
    return _MEMORY_SERVICE_SINGLETON


__all__ = [
    "MemoryService",
    "get_memory_service",
    "MemoryAddInput",
    "MemoryAddResult",
    "MemorySearchInput",
    "MemorySearchItem",
    "MemorySearchResult",
    "MemorySummaryInput",
    "MemorySummaryResult",
    "MemoryForgetInput",
    "MemoryForgetResult",
    "MemoryConsolidateInput",
    "MemoryConsolidateResult",
]
