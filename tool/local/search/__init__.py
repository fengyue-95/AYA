"""Search engines package.

为避免单个引擎依赖缺失时影响整个包导入，这里使用懒加载导出。
"""
from __future__ import annotations

from tool.local.search.base import SearchItem, WebSearchEngine

__all__ = [
    "SearchItem",
    "WebSearchEngine",
    "BaiduSearchEngine",
    "DuckDuckGoSearchEngine",
    "GoogleSearchEngine",
    "BingSearchEngine",
]

def __getattr__(name: str):
    if name == "BaiduSearchEngine":
        from tool.local.search.baidu_search import BaiduSearchEngine

        return BaiduSearchEngine
    if name == "DuckDuckGoSearchEngine":
        from tool.local.search.duckduckgo_search import DuckDuckGoSearchEngine

        return DuckDuckGoSearchEngine
    if name == "GoogleSearchEngine":
        from tool.local.search.google_search import GoogleSearchEngine

        return GoogleSearchEngine
    if name == "BingSearchEngine":
        from tool.local.search.bing_search import BingSearchEngine

        return BingSearchEngine
    raise AttributeError(name)
