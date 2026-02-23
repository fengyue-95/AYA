"""Tests for local web search tools."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tool" / "local" / "web_search.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("web_search_tool_test_mod", MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load module for test")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeItem:
    def __init__(self, title: str, url: str, description: str = "") -> None:
        self.title = title
        self.url = url
        self.description = description


class _FakeEngine:
    def perform_search(self, query: str, num_results: int = 10, **_kwargs):
        return [_FakeItem(f"{query}-{i}", f"https://example.com/{i}", "desc") for i in range(num_results)]


class WebSearchToolTest(unittest.TestCase):
    def test_web_search_tool_requires_query(self) -> None:
        mod = _load_module()
        result = mod.web_search_tool(query="python安装方式")
        print("[web_search_tool_requires_query]", result)
        self.assertIn("error", result)

    def test_single_engine_search_success(self) -> None:
        mod = _load_module()
        with patch.object(mod, "_load_engine_class", return_value=_FakeEngine):
            result = mod.google_search_tool(query="playwright", num_results=2)
        print("[single_engine_search_success]", result)
        self.assertEqual(result.get("status"), "success")
        self.assertEqual(len(result.get("results") or []), 2)
        self.assertEqual(result["results"][0]["source"], "google")

    def test_single_engine_search_unsupported(self) -> None:
        mod = _load_module()
        result = mod.web_search_tool(query="playwright", engine="unknown")
        print("[single_engine_search_unsupported]", result)
        self.assertIn("error", result)
        self.assertIn("unsupported_engine", result["error"])


if __name__ == "__main__":
    unittest.main()
