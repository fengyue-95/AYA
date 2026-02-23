"""Tests for local browser-use tool wrappers."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch


ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tool" / "local" / "browser_use_tool.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("browser_use_tool_test_mod", MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load module for test")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class BrowserUseToolTest(unittest.TestCase):
    def test_run_tool_success(self) -> None:
        mod = _load_module()
        mock_result = {
            "status": "completed",
            "task": "请先打开页面：https://playwright.dev/docs/intro\n然后完成任务：提取安装步骤",
            "result": {"answer": "done"},
        }
        with patch.object(
            mod,
            "run_browser_use_task_async",
            new=AsyncMock(return_value=mock_result),
        ) as mocked_run:
            result = mod.browser_use_run_tool(
                task="提取安装步骤",
                start_url="https://playwright.dev/docs/intro",
                max_steps=10,
            )

        self.assertEqual(result["status"], "completed")
        self.assertIn("请先打开页面：https://playwright.dev/docs/intro", result["task"])
        self.assertEqual(result["result"]["answer"], "done")
        self.assertEqual(mocked_run.await_count, 1)

    def test_run_tool_returns_error_when_task_empty(self) -> None:
        mod = _load_module()
        result = mod.browser_use_run_tool(task=" ")
        self.assertIn("error", result)
        self.assertIn("task 不能为空", result["error"])

    def test_observe_tool_success(self) -> None:
        mod = _load_module()
        observed = {
            "status": "completed",
            "task": "dummy",
            "result": {
                "url": "https://example.com",
                "title": "Example",
                "elements": [
                    {"type": "link", "text": "Docs", "href": "https://example.com/docs"},
                    {"type": "button", "text": "Sign in", "href": ""},
                ],
            },
        }
        with patch.object(mod, "browser_use_run_tool", return_value=observed):
            result = mod.browser_use_observe_tool(
                start_url="https://example.com",
                max_elements=5,
            )
        self.assertEqual(result["url"], "https://example.com")
        self.assertEqual(result["title"], "Example")
        self.assertEqual(result["element_count"], 2)
        self.assertEqual(result["elements"][0]["text"], "Docs")


if __name__ == "__main__":
    unittest.main()
