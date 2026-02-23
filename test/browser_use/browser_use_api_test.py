"""API tests for browser-use HTTP endpoint."""
from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.browser_use import router as browser_use_router


class BrowserUseApiTest(unittest.TestCase):
    def setUp(self) -> None:
        app = FastAPI()
        app.include_router(browser_use_router, prefix="/api")
        self.client = TestClient(app)

    def test_run_browser_use_task_success(self) -> None:
        payload = {
            "task": "提取页面中的安装步骤",
            "start_url": "https://playwright.dev/docs/intro",
            "extraction_schema": {
                "type": "object",
                "properties": {"steps": {"type": "array", "items": {"type": "string"}}},
            },
            "headless": True,
            "max_steps": 12,
        }
        mock_result = {"steps": ["安装依赖", "下载浏览器", "执行测试"]}
        with patch("api.browser_use.run_browser_task", new=AsyncMock(return_value=mock_result)) as mocked_run:
            resp = self.client.post("/api/browser-use/run", json=payload)

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "completed")
        self.assertIn("请先打开页面：https://playwright.dev/docs/intro", body["task"])
        self.assertEqual(body["result"]["steps"][0], "安装依赖")
        self.assertEqual(mocked_run.await_count, 1)
        self.assertEqual(
            mocked_run.await_args.kwargs["task"],
            body["task"],
        )

    def test_run_browser_use_task_requires_task(self) -> None:
        payload = {"task": "   "}
        resp = self.client.post("/api/browser-use/run", json=payload)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("task is required", resp.json()["detail"])

    def test_run_browser_use_task_value_error_to_400(self) -> None:
        payload = {"task": "打开页面并提取内容"}
        with patch(
            "api.browser_use.run_browser_task",
            new=AsyncMock(side_effect=ValueError("OPENAI_API_KEY is not set")),
        ):
            resp = self.client.post("/api/browser-use/run", json=payload)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("OPENAI_API_KEY", resp.json()["detail"])

    def test_run_browser_use_task_runtime_error_to_500(self) -> None:
        payload = {"task": "打开页面并提取内容"}
        with patch(
            "api.browser_use.run_browser_task",
            new=AsyncMock(side_effect=RuntimeError("agent crashed")),
        ):
            resp = self.client.post("/api/browser-use/run", json=payload)
        self.assertEqual(resp.status_code, 500)
        self.assertIn("browser-use run failed", resp.json()["detail"])


if __name__ == "__main__":
    unittest.main()

