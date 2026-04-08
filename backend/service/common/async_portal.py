"""共享 BlockingPortal（用于在同步代码中运行异步任务）。"""
from __future__ import annotations

import threading
from typing import Any

import anyio
from anyio.from_thread import BlockingPortal


_PORTAL: BlockingPortal | None = None
_PORTAL_LOCK = threading.Lock()
_PORTAL_READY = threading.Event()
_PORTAL_STOP = threading.Event()
_PORTAL_THREAD: threading.Thread | None = None


def _portal_thread_main() -> None:
    """后台线程入口：启动 BlockingPortal 并等待停止信号。"""
    global _PORTAL
    with anyio.from_thread.start_blocking_portal() as portal:
        _PORTAL = portal
        _PORTAL_READY.set()
        # 保持 portal 存活，直到显式 stop
        _PORTAL_STOP.wait()


def get_portal() -> BlockingPortal:
    """获取全局 BlockingPortal（惰性初始化）。"""
    global _PORTAL_THREAD
    if _PORTAL is not None:
        return _PORTAL

    with _PORTAL_LOCK:
        if _PORTAL is not None:
            return _PORTAL
        _PORTAL_READY.clear()
        _PORTAL_STOP.clear()
        _PORTAL_THREAD = threading.Thread(target=_portal_thread_main, daemon=True)
        _PORTAL_THREAD.start()
        _PORTAL_READY.wait(timeout=5)
        if _PORTAL is None:
            raise RuntimeError("BlockingPortal 初始化失败")
        return _PORTAL


def stop_portal() -> None:
    """停止 BlockingPortal（测试或进程退出时使用）。"""
    if _PORTAL is None:
        return
    _PORTAL_STOP.set()
    try:
        _PORTAL.stop()
    except Exception:
        pass
