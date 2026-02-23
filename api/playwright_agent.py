"""Playwright Agent API 兼容转发层。

核心实现已迁移到 playwright/playwright_agent.py。
此文件保留原导入路径，避免现有调用方与测试断裂。
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys


_MODULE_NAME = "aya_playwright_agent_api_impl"
_MODULE_PATH = Path(__file__).resolve().parents[1] / "playwright" / "playwright_agent.py"


def _load_impl():
    cached = sys.modules.get(_MODULE_NAME)
    if cached is not None and getattr(cached, "__file__", "") == str(_MODULE_PATH):
        return cached

    spec = importlib.util.spec_from_file_location(_MODULE_NAME, _MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load playwright agent api module: {_MODULE_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[_MODULE_NAME] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(_MODULE_NAME, None)
        raise
    return module


_impl = _load_impl()
# 将当前模块名直接映射到实现模块，确保:
# 1) 旧导入路径可用
# 2) unittest.patch("api.playwright_agent.*") 可命中真实执行对象
sys.modules[__name__] = _impl
