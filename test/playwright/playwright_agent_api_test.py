"""API tests for Playwright browser agent endpoint."""
from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.playwright_agent import (
    PlaywrightAgentRequest,
    _is_unhelpful_referral_answer,
    _make_openai_reasoner,
    _make_visual_reasoner,
    router as playwright_agent_router,
)


@dataclass(frozen=True)
class _FakeAction:
    name: str
    element_id: str | None = None
    text: str | None = None

    def compact(self) -> str:
        if self.name == "CLICK":
            return f"CLICK({self.element_id})"
        return f"{self.name}()"


@dataclass(frozen=True)
class _FakeStep:
    step: int
    command: str
    action: _FakeAction
    success: bool
    message: str
    page_changed: bool
    before_url: str
    after_url: str
    reflection_hint_used: bool


@dataclass(frozen=True)
class _FakeRunResult:
    status: str
    answer: str | None
    steps: int
    history: tuple[_FakeStep, ...]
    negative_memory: tuple[str, ...]


@dataclass(frozen=True)
class _FakeMaxRunResult:
    status: str
    answer: str | None
    steps: int
    history: tuple["_FakeStep", ...]
    negative_memory: tuple[str, ...]


@dataclass(frozen=True)
class _FakeElement:
    id: str
    tag: str
    text: str
    placeholder: str
    role: str
    disabled: bool
    in_viewport: bool


@dataclass(frozen=True)
class _FakeObservation:
    url: str
    title: str
    elements: tuple[_FakeElement, ...]


class _FakeReasonerModule:
    @staticmethod
    def build_reasoner_prompt(**kwargs):
        _ = kwargs
        return "decide next action"

    @staticmethod
    def build_visual_reasoner_prompt(**kwargs):
        _ = kwargs
        return "decide visual next action"


class _FakeOpenAIClient:
    last_create_kwargs: dict | None = None

    def __init__(self, *args, **kwargs):
        _ = (args, kwargs)
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create),
        )
        self.models = SimpleNamespace(list=lambda: SimpleNamespace(data=[]))

    def _create(self, **kwargs):
        _FakeOpenAIClient.last_create_kwargs = kwargs
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="CLICK(element_1)")
                )
            ]
        )


class _FakeModule:
    class ListReasoner:
        def __init__(self, commands, fallback):
            self.commands = commands
            self.fallback = fallback

    @staticmethod
    def run_agent_with_playwright(
        *,
        goal,
        reasoner,
        start_url,
        headless,
        max_steps,
        keep_window_open_seconds=0,
        min_successful_actions_before_answer=0,
        use_stealth=True,
        use_human_like=True,
        enable_set_of_mark=False,
        min_action_delay_seconds=1.0,
        max_action_delay_seconds=3.0,
        user_agent=None,
        cookies=None,
    ):
        _ = (
            goal,
            reasoner,
            start_url,
            headless,
            max_steps,
            keep_window_open_seconds,
            min_successful_actions_before_answer,
            use_stealth,
            use_human_like,
            enable_set_of_mark,
            min_action_delay_seconds,
            max_action_delay_seconds,
            user_agent,
            cookies,
        )
        return _FakeRunResult(
            status="completed",
            answer="done",
            steps=2,
            history=(
                _FakeStep(
                    step=1,
                    command="CLICK(element_1)",
                    action=_FakeAction(name="CLICK", element_id="element_1"),
                    success=True,
                    message="clicked",
                    page_changed=True,
                    before_url="https://a.com",
                    after_url="https://b.com",
                    reflection_hint_used=False,
                ),
            ),
            negative_memory=(),
        )


class _FakeMaxModule:
    class ListReasoner:
        def __init__(self, commands, fallback):
            self.commands = commands
            self.fallback = fallback

    @staticmethod
    def run_agent_with_playwright(
        *,
        goal,
        reasoner,
        start_url,
        headless,
        max_steps,
        keep_window_open_seconds=0,
        min_successful_actions_before_answer=0,
        use_stealth=True,
        use_human_like=True,
        enable_set_of_mark=False,
        min_action_delay_seconds=1.0,
        max_action_delay_seconds=3.0,
        user_agent=None,
        cookies=None,
    ):
        _ = (
            goal,
            reasoner,
            start_url,
            headless,
            max_steps,
            keep_window_open_seconds,
            min_successful_actions_before_answer,
            use_stealth,
            use_human_like,
            enable_set_of_mark,
            min_action_delay_seconds,
            max_action_delay_seconds,
            user_agent,
            cookies,
        )
        return _FakeMaxRunResult(
            status="max_steps",
            answer=None,
            steps=3,
            history=(
                _FakeStep(
                    step=1,
                    command="CLICK(element_1)",
                    action=_FakeAction(name="CLICK", element_id="element_1"),
                    success=True,
                    message="clicked",
                    page_changed=True,
                    before_url="https://a.com",
                    after_url="https://playwright.dev/docs/intro#installing-playwright",
                    reflection_hint_used=False,
                ),
            ),
            negative_memory=(),
        )


class PlaywrightAgentApiTest(unittest.TestCase):
    def setUp(self) -> None:
        app = FastAPI()
        app.include_router(playwright_agent_router, prefix="/api")
        self.client = TestClient(app)

    def test_run_playwright_agent_scripted_success(self) -> None:
        payload = {
            "goal": "search docs",
            "start_url": "https://example.com",
            "scripted_actions": ['CLICK(element_1)', 'ANSWER("done")'],
            "max_steps": 6,
        }
        with patch("api.playwright_agent._load_browser_agent_module", return_value=_FakeModule):
            resp = self.client.post("/api/playwright-agent/run", json=payload)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "completed")
        self.assertEqual(body["answer"], "done")
        self.assertEqual(body["steps"], 2)
        self.assertEqual(len(body["history"]), 1)
        self.assertEqual(body["history"][0]["command"], "CLICK(element_1)")
        self.assertEqual(body["history"][0]["action"], "CLICK(element_1)")

    def test_run_playwright_agent_requires_api_key_without_scripted_actions(self) -> None:
        payload = {
            "goal": "search docs",
            "start_url": "https://example.com",
            "llm_api_key": "",
        }
        with patch("api.playwright_agent._load_browser_agent_module", return_value=_FakeModule):
            resp = self.client.post("/api/playwright-agent/run", json=payload)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("llm_api_key", resp.json()["detail"])

    def test_run_playwright_agent_uses_search_fallback_when_start_url_missing(self) -> None:
        payload = {
            "goal": "playwright install guide",
            "scripted_actions": ['ANSWER("done")'],
            "max_steps": 6,
        }
        with patch("api.playwright_agent._load_browser_agent_module", return_value=_FakeModule), patch.object(
            _FakeModule,
            "run_agent_with_playwright",
            wraps=_FakeModule.run_agent_with_playwright,
        ) as mocked_run:
            resp = self.client.post("/api/playwright-agent/run", json=payload)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("google.com/search?", mocked_run.call_args.kwargs["start_url"])
        self.assertIn("playwright+install+guide", mocked_run.call_args.kwargs["start_url"])

    def test_run_playwright_agent_uses_search_engine_for_generic_goal(self) -> None:
        payload = {
            "goal": "today weather in beijing",
            "scripted_actions": ['ANSWER("done")'],
            "max_steps": 6,
        }
        with patch("api.playwright_agent._load_browser_agent_module", return_value=_FakeModule), patch.object(
            _FakeModule,
            "run_agent_with_playwright",
            wraps=_FakeModule.run_agent_with_playwright,
        ) as mocked_run:
            resp = self.client.post("/api/playwright-agent/run", json=payload)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("google.com/search?", mocked_run.call_args.kwargs["start_url"])

    def test_run_playwright_agent_requires_start_url_when_fallback_disabled(self) -> None:
        payload = {
            "goal": "playwright install guide",
            "search_fallback": False,
            "scripted_actions": ['ANSWER("done")'],
            "max_steps": 6,
        }
        with patch("api.playwright_agent._load_browser_agent_module", return_value=_FakeModule):
            resp = self.client.post("/api/playwright-agent/run", json=payload)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("start_url is required", resp.json()["detail"])

    def test_load_browser_agent_module_success(self) -> None:
        from api import playwright_agent

        module = playwright_agent._load_browser_agent_module()
        self.assertTrue(hasattr(module, "BrowserAgent"))
        self.assertTrue(hasattr(module, "run_agent_with_playwright"))

    def test_observe_playwright_page_success(self) -> None:
        payload = {
            "start_url": "https://example.com",
            "headless": True,
            "viewport_only": True,
            "max_elements": 5,
        }
        fake_observation = _FakeObservation(
            url="https://example.com/",
            title="Example",
            elements=(
                _FakeElement(
                    id="element_0",
                    tag="input",
                    text="",
                    placeholder="Search",
                    role="",
                    disabled=False,
                    in_viewport=True,
                ),
                _FakeElement(
                    id="element_1",
                    tag="button",
                    text="Go",
                    placeholder="",
                    role="button",
                    disabled=False,
                    in_viewport=True,
                ),
            ),
        )
        with patch("api.playwright_agent._load_browser_agent_module", return_value=_FakeModule), patch(
            "api.playwright_agent._observe_with_playwright", return_value=fake_observation
        ):
            resp = self.client.post("/api/playwright-agent/observe", json=payload)

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["url"], "https://example.com/")
        self.assertEqual(body["title"], "Example")
        self.assertEqual(body["element_count"], 2)
        self.assertEqual(body["elements"][0]["id"], "element_0")
        self.assertEqual(body["elements"][1]["tag"], "button")

    def test_observe_playwright_page_load_module_failed(self) -> None:
        payload = {
            "start_url": "https://example.com",
        }
        with patch("api.playwright_agent._load_browser_agent_module", side_effect=RuntimeError("boom")):
            resp = self.client.post("/api/playwright-agent/observe", json=payload)
        self.assertEqual(resp.status_code, 500)
        self.assertIn("load browser agent failed", resp.json()["detail"])

    def test_run_playwright_agent_passes_keep_window_open_seconds(self) -> None:
        payload = {
            "goal": "search docs",
            "start_url": "https://example.com",
            "scripted_actions": ['ANSWER("done")'],
            "max_steps": 6,
            "headless": False,
            "keep_window_open_seconds": 3,
        }
        with patch("api.playwright_agent._load_browser_agent_module", return_value=_FakeModule), patch.object(
            _FakeModule,
            "run_agent_with_playwright",
            wraps=_FakeModule.run_agent_with_playwright,
        ) as mocked_run:
            resp = self.client.post("/api/playwright-agent/run", json=payload)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(mocked_run.call_args.kwargs["keep_window_open_seconds"], 3)

    def test_run_playwright_agent_passes_use_stealth(self) -> None:
        payload = {
            "goal": "search docs",
            "start_url": "https://example.com",
            "scripted_actions": ['ANSWER("done")'],
            "max_steps": 6,
            "use_stealth": False,
        }
        with patch("api.playwright_agent._load_browser_agent_module", return_value=_FakeModule), patch.object(
            _FakeModule,
            "run_agent_with_playwright",
            wraps=_FakeModule.run_agent_with_playwright,
        ) as mocked_run:
            resp = self.client.post("/api/playwright-agent/run", json=payload)
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(mocked_run.call_args.kwargs["use_stealth"])

    def test_run_playwright_agent_passes_human_like_ua_and_cookies(self) -> None:
        payload = {
            "goal": "search docs",
            "start_url": "https://example.com",
            "scripted_actions": ['ANSWER("done")'],
            "max_steps": 6,
            "use_human_like": True,
            "min_action_delay_seconds": 1.2,
            "max_action_delay_seconds": 2.8,
            "user_agent": "Mozilla/5.0 test",
            "cookies": [
                {
                    "name": "sessionid",
                    "value": "abc",
                    "domain": ".example.com",
                    "path": "/",
                }
            ],
        }
        with patch("api.playwright_agent._load_browser_agent_module", return_value=_FakeModule), patch.object(
            _FakeModule,
            "run_agent_with_playwright",
            wraps=_FakeModule.run_agent_with_playwright,
        ) as mocked_run:
            resp = self.client.post("/api/playwright-agent/run", json=payload)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(mocked_run.call_args.kwargs["use_human_like"])
        self.assertEqual(mocked_run.call_args.kwargs["min_action_delay_seconds"], 1.2)
        self.assertEqual(mocked_run.call_args.kwargs["max_action_delay_seconds"], 2.8)
        self.assertEqual(mocked_run.call_args.kwargs["user_agent"], "Mozilla/5.0 test")
        self.assertEqual(len(mocked_run.call_args.kwargs["cookies"]), 1)

    def test_run_playwright_agent_passes_min_actions_for_llm_mode(self) -> None:
        payload = {
            "goal": "search docs",
            "start_url": "https://example.com",
            "llm_api_key": "sk-test",
            "require_interaction_before_answer": True,
            "min_successful_actions_before_answer": 2,
        }
        with patch("api.playwright_agent._load_browser_agent_module", return_value=_FakeModule), patch(
            "api.playwright_agent._make_openai_reasoner", return_value=object()
        ), patch.object(
            _FakeModule,
            "run_agent_with_playwright",
            wraps=_FakeModule.run_agent_with_playwright,
        ) as mocked_run:
            resp = self.client.post("/api/playwright-agent/run", json=payload)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            mocked_run.call_args.kwargs["min_successful_actions_before_answer"],
            2,
        )

    def test_run_playwright_agent_uses_visual_reasoner_when_enabled(self) -> None:
        payload = {
            "goal": "search docs",
            "start_url": "https://example.com",
            "use_visual_som": True,
            "qwen_api_key": "sk-qwen",
            "qwen_model": "qwen3-omni-flash",
            "qwen_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        }
        with patch("api.playwright_agent._load_browser_agent_module", return_value=_FakeModule), patch(
            "api.playwright_agent._make_visual_reasoner", return_value=object()
        ) as mocked_visual, patch.object(
            _FakeModule,
            "run_agent_with_playwright",
            wraps=_FakeModule.run_agent_with_playwright,
        ) as mocked_run:
            resp = self.client.post("/api/playwright-agent/run", json=payload)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(mocked_visual.called)
        self.assertTrue(mocked_run.call_args.kwargs["enable_set_of_mark"])

    def test_run_playwright_agent_uses_fallback_answer_when_max_steps(self) -> None:
        payload = {
            "goal": "我想知道 playwright 的安装方式",
            "start_url": "https://playwright.dev",
            "llm_api_key": "sk-test",
        }
        with patch("api.playwright_agent._load_browser_agent_module", return_value=_FakeMaxModule), patch(
            "api.playwright_agent._make_openai_reasoner", return_value=object()
        ), patch(
            "api.playwright_agent._synthesize_final_answer_with_llm",
            return_value="可以用 npm init playwright@latest 安装。",
        ):
            resp = self.client.post("/api/playwright-agent/run", json=payload)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "completed_fallback")
        self.assertEqual(body["answer"], "可以用 npm init playwright@latest 安装。")

    def test_run_playwright_agent_uses_heuristic_fallback_when_llm_fallback_empty(self) -> None:
        payload = {
            "goal": "我想知道 playwright 的安装方式",
            "start_url": "https://playwright.dev",
            "llm_api_key": "sk-test",
        }
        with patch("api.playwright_agent._load_browser_agent_module", return_value=_FakeMaxModule), patch(
            "api.playwright_agent._make_openai_reasoner", return_value=object()
        ), patch(
            "api.playwright_agent._synthesize_final_answer_with_llm",
            return_value=None,
        ):
            resp = self.client.post("/api/playwright-agent/run", json=payload)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "completed_fallback")
        self.assertIn("自动流程未在当前步数内完成最终总结", body["answer"])
        self.assertIn("https://playwright.dev/docs/intro#installing-playwright", body["answer"])

    def test_unhelpful_referral_answer_detection(self) -> None:
        bad_answer = "廖雪峰官网有教程，访问 https://liaoxuefeng.com/books/python/install/index.html 查看。"
        good_answer = "安装步骤：1. 下载 Python；2. 安装时勾选 PATH；3. 运行 python --version 验证。"
        self.assertTrue(_is_unhelpful_referral_answer(bad_answer))
        self.assertFalse(_is_unhelpful_referral_answer(good_answer))

    def test_openai_reasoner_passes_langfuse_session_id(self) -> None:
        _FakeOpenAIClient.last_create_kwargs = None
        req = PlaywrightAgentRequest(
            goal="search docs",
            start_url="https://example.com",
            llm_api_key="sk-test",
            llm_model="test-model",
            session_id="sess-openai",
        )
        with patch(
            "api.playwright_agent.get_openai_client_class",
            return_value=_FakeOpenAIClient,
        ), patch(
            "api.playwright_agent.build_langfuse_kwargs",
            return_value={"session_id": "sess-openai"},
        ):
            reasoner = _make_openai_reasoner(_FakeReasonerModule, req)
            action = reasoner.decide(
                goal=req.goal,
                observation=SimpleNamespace(),
                history=[],
                reflection_hint=None,
                negative_memory=[],
            )
        self.assertEqual(action, "CLICK(element_1)")
        self.assertIsNotNone(_FakeOpenAIClient.last_create_kwargs)
        self.assertEqual(
            _FakeOpenAIClient.last_create_kwargs.get("session_id"),  # type: ignore[union-attr]
            "sess-openai",
        )

    def test_visual_reasoner_uses_langfuse_session_id_priority(self) -> None:
        _FakeOpenAIClient.last_create_kwargs = None
        req = PlaywrightAgentRequest(
            goal="search docs",
            start_url="https://example.com",
            use_visual_som=True,
            qwen_api_key="sk-qwen",
            qwen_model="qwen-test",
            session_id="sess-fallback",
            langfuse_session_id="sess-qwen-priority",
        )
        with patch(
            "api.playwright_agent.get_openai_client_class",
            return_value=_FakeOpenAIClient,
        ), patch(
            "api.playwright_agent.build_langfuse_kwargs",
            side_effect=lambda client, session_id: {"session_id": session_id},
        ) as mocked_kwargs:
            reasoner = _make_visual_reasoner(_FakeReasonerModule, req)
            action = reasoner.decide(
                goal=req.goal,
                observation=SimpleNamespace(som_image_base64="ZmFrZQ=="),
                history=[],
                reflection_hint=None,
                negative_memory=[],
            )
        self.assertEqual(action, "CLICK(element_1)")
        self.assertEqual(mocked_kwargs.call_args.args[1], "sess-qwen-priority")
        self.assertIsNotNone(_FakeOpenAIClient.last_create_kwargs)
        self.assertEqual(
            _FakeOpenAIClient.last_create_kwargs.get("session_id"),  # type: ignore[union-attr]
            "sess-qwen-priority",
        )


if __name__ == "__main__":
    unittest.main()
