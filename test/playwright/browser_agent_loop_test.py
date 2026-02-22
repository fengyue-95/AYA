"""Loop-level tests for BrowserAgent."""
from __future__ import annotations

import re
import sys
from pathlib import Path
import unittest


ROOT_DIR = Path(__file__).resolve().parents[2]
PLAYWRIGHT_DIR = ROOT_DIR / "playwright"
if str(PLAYWRIGHT_DIR) not in sys.path:
    sys.path.insert(0, str(PLAYWRIGHT_DIR))

import browser_agent  # noqa: E402


class FakeLocator:
    def __init__(self, page: "FakePage", element_id: str | None) -> None:
        self.page = page
        self.element_id = element_id
        self.first = self

    def count(self) -> int:
        return int(self.element_id in self.page.elements)

    def scroll_into_view_if_needed(self, timeout: int | None = None) -> None:
        _ = timeout

    def click(self, timeout: int | None = None) -> None:
        _ = timeout
        if self.element_id not in self.page.elements:
            raise RuntimeError("missing element")
        self.page.clicked.append(self.element_id or "")
        self.page.title = f"clicked-{self.element_id}"
        self.page.url = f"{self.page.url}#clicked"

    def fill(self, text: str, timeout: int | None = None) -> None:
        _ = timeout
        if self.element_id not in self.page.elements:
            raise RuntimeError("missing element")
        self.page.typed[self.element_id or ""] = text
        self.page.elements[self.element_id or ""]["text"] = text
        self.page.title = f"typed-{self.element_id}"


class FakePage:
    def __init__(self) -> None:
        self.url = "https://example.test/start"
        self.title = "start"
        self.elements = {
            "element_0": {"tag": "input", "text": "", "placeholder": "Search", "role": "", "href": ""},
            "element_1": {"tag": "button", "text": "Submit", "placeholder": "", "role": "button", "href": ""},
        }
        self.clicked: list[str] = []
        self.typed: dict[str, str] = {}
        self.timeout_calls: list[int] = []

    def goto(self, url: str, wait_until: str | None = None) -> None:
        _ = wait_until
        self.url = url
        self.title = "loaded"

    def wait_for_load_state(self, state: str, timeout: int | None = None) -> None:
        _ = (state, timeout)

    def wait_for_timeout(self, timeout_ms: int) -> None:
        self.timeout_calls.append(timeout_ms)

    def evaluate(self, script: str, arg: dict | None = None):
        if "window.scrollBy" in script:
            return None
        max_elements = (arg or {}).get("maxElements", 80)
        items = []
        for index, (element_id, item) in enumerate(self.elements.items()):
            if index >= max_elements:
                break
            items.append(
                {
                    "id": element_id,
                    "tag": item["tag"],
                    "text": item["text"],
                    "placeholder": item["placeholder"],
                    "role": item["role"],
                    "href": item.get("href", ""),
                    "disabled": False,
                    "in_viewport": True,
                }
            )
        return {"url": self.url, "title": self.title, "elements": items}

    def locator(self, selector: str) -> FakeLocator:
        match = re.search(r"data-agent-id='([^']+)'", selector)
        element_id = match.group(1) if match else None
        return FakeLocator(self, element_id)


class LoginAwareLocator(FakeLocator):
    def click(self, timeout: int | None = None) -> None:
        _ = timeout
        if self.element_id not in self.page.elements:
            raise RuntimeError("missing element")
        self.page.clicked.append(self.element_id or "")
        href = (self.page.elements[self.element_id or ""].get("href") or "").strip()
        if href:
            self.page.goto(href)
            return
        self.page.title = f"clicked-{self.element_id}"
        self.page.url = f"{self.page.url}#clicked"


class LoginRecoveryPage(FakePage):
    def __init__(self) -> None:
        super().__init__()
        self.search_url = "https://www.google.com/search?q=example+install+guide"
        self.goto(self.search_url)

    def goto(self, url: str, wait_until: str | None = None) -> None:
        _ = wait_until
        self.url = url
        if "google.com/search" in url:
            self.title = "Search Results"
            self.elements = {
                "element_0": {
                    "tag": "a",
                    "text": "Example install guide (need sign in)",
                    "placeholder": "",
                    "role": "",
                    "href": "https://news.example.com/login",
                },
                "element_1": {
                    "tag": "a",
                    "text": "Official install guide",
                    "placeholder": "",
                    "role": "",
                    "href": "https://docs.example.com/install",
                },
            }
            return
        if "news.example.com/login" in url:
            self.title = "Sign in - Example"
            self.elements = {
                "element_0": {
                    "tag": "input",
                    "text": "",
                    "placeholder": "Email",
                    "role": "",
                    "href": "",
                }
            }
            return
        if "docs.example.com/install" in url:
            self.title = "Install Guide"
            self.elements = {
                "element_0": {
                    "tag": "a",
                    "text": "Installation steps",
                    "placeholder": "",
                    "role": "",
                    "href": "https://docs.example.com/install#steps",
                }
            }
            return
        self.title = "loaded"
        self.elements = {}

    def locator(self, selector: str) -> LoginAwareLocator:
        match = re.search(r"data-agent-id='([^']+)'", selector)
        element_id = match.group(1) if match else None
        return LoginAwareLocator(self, element_id)


class ExternalResultPage(FakePage):
    def __init__(self) -> None:
        super().__init__()
        self.goto("https://www.google.com/search?q=python+install")

    def goto(self, url: str, wait_until: str | None = None) -> None:
        _ = wait_until
        self.url = url
        if "google.com/search" in url:
            self.title = "Google Search"
            self.elements = {
                "element_1": {
                    "tag": "a",
                    "text": "Python 安装教程",
                    "placeholder": "",
                    "role": "",
                    "href": "https://docs.python.org/3/using/index.html",
                }
            }
            return
        if "docs.python.org" in url:
            self.title = "Python Setup and Usage"
            self.elements = {
                "element_0": {
                    "tag": "a",
                    "text": "Using Python",
                    "placeholder": "",
                    "role": "",
                    "href": "https://docs.python.org/3/using/",
                }
            }
            return
        self.title = "loaded"
        self.elements = {}

    def locator(self, selector: str) -> LoginAwareLocator:
        match = re.search(r"data-agent-id='([^']+)'", selector)
        element_id = match.group(1) if match else None
        return LoginAwareLocator(self, element_id)


class ReflectionReasoner:
    def __init__(self) -> None:
        self.calls = 0
        self.hints: list[str | None] = []

    def decide(
        self,
        *,
        goal: str,
        observation: browser_agent.Observation,
        history: tuple[browser_agent.StepRecord, ...],
        reflection_hint: str | None,
        negative_memory: tuple[str, ...],
    ) -> str:
        _ = (goal, observation, history, negative_memory)
        self.calls += 1
        self.hints.append(reflection_hint)
        if self.calls <= 3:
            return "WAIT()"
        return 'ANSWER("done")'


class FinalAnswerReasoner:
    """Always clicks in normal loop, answers only when forced by final hint."""

    def decide(
        self,
        *,
        goal: str,
        observation: browser_agent.Observation,
        history: tuple[browser_agent.StepRecord, ...],
        reflection_hint: str | None,
        negative_memory: tuple[str, ...],
    ) -> str:
        _ = (goal, observation, history, negative_memory)
        if reflection_hint and "MUST output ANSWER" in reflection_hint:
            return 'ANSWER("Playwright can be installed via npm i -D @playwright/test")'
        return "CLICK(element_1)"


class BrowserAgentLoopTest(unittest.TestCase):
    def test_agent_completes_scripted_actions(self) -> None:
        page = FakePage()
        reasoner = browser_agent.ListReasoner(
            commands=[
                'TYPE(element_0, "playwright docs")',
                "CLICK(element_1)",
                'ANSWER("task complete")',
            ]
        )
        agent = browser_agent.BrowserAgent(
            reasoner=reasoner,
            max_steps=6,
            max_no_change_steps=2,
        )
        result = agent.run(page=page, goal="search docs", start_url="https://example.test")
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.answer, "task complete")
        self.assertEqual(page.typed["element_0"], "playwright docs")
        self.assertIn("element_1", page.clicked)
        self.assertEqual(len(result.history), 2)

    def test_agent_tracks_missing_element_failure(self) -> None:
        page = FakePage()
        reasoner = browser_agent.ListReasoner(
            commands=[
                "CLICK(element_999)",
                'ANSWER("fallback answer")',
            ]
        )
        agent = browser_agent.BrowserAgent(reasoner=reasoner, max_steps=4)
        result = agent.run(page=page, goal="click missing")
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.answer, "fallback answer")
        self.assertEqual(len(result.history), 1)
        self.assertFalse(result.history[0].success)
        self.assertIn("element_not_found", result.history[0].message)

    def test_agent_emits_reflection_hint_after_stall(self) -> None:
        page = FakePage()
        reasoner = ReflectionReasoner()
        agent = browser_agent.BrowserAgent(
            reasoner=reasoner,
            max_steps=6,
            max_no_change_steps=2,
        )
        result = agent.run(page=page, goal="stall then reflect")
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.answer, "done")
        self.assertGreaterEqual(len(reasoner.hints), 4)
        self.assertIsNone(reasoner.hints[0])
        self.assertIsNone(reasoner.hints[1])
        self.assertIsNotNone(reasoner.hints[3])

    def test_agent_forces_final_answer_attempt_on_max_steps(self) -> None:
        page = FakePage()
        reasoner = FinalAnswerReasoner()
        agent = browser_agent.BrowserAgent(
            reasoner=reasoner,
            max_steps=2,
        )
        result = agent.run(page=page, goal="find playwright install")
        self.assertEqual(result.status, "completed")
        self.assertIsNotNone(result.answer)
        self.assertIn("@playwright/test", result.answer or "")

    def test_agent_stops_when_human_verification_detected(self) -> None:
        page = FakePage()
        page.url = "https://duckduckgo.com/challenge"
        page.title = "验证你是人类"
        reasoner = browser_agent.ListReasoner(commands=["WAIT()"])
        agent = browser_agent.BrowserAgent(reasoner=reasoner, max_steps=4)
        result = agent.run(page=page, goal="find playwright install")
        self.assertEqual(result.status, "blocked_human_verification")
        self.assertIn("人机验证", result.answer or "")
        self.assertEqual(len(result.history), 1)
        self.assertEqual(result.history[0].command, "BLOCKED_HUMAN_VERIFICATION")

    def test_agent_auto_clicks_playwright_docs_on_search_page(self) -> None:
        page = FakePage()
        page.url = "https://www.google.com/search?q=playwright+install"
        page.elements = {
            "element_0": {
                "tag": "a",
                "text": "Random site",
                "placeholder": "",
                "role": "",
                "href": "https://example.com",
            },
            "element_1": {
                "tag": "a",
                "text": "Playwright docs intro",
                "placeholder": "",
                "role": "",
                "href": "https://playwright.dev/docs/intro",
            },
        }
        reasoner = browser_agent.ListReasoner(commands=['ANSWER("done")'])
        agent = browser_agent.BrowserAgent(reasoner=reasoner, max_steps=4)
        result = agent.run(page=page, goal="我想知道 playwright 的安装方式")
        self.assertEqual(result.status, "completed")
        self.assertIn("element_1", page.clicked)
        self.assertTrue(result.history[0].command.startswith("AUTO_CLICK("))

    def test_agent_skips_login_page_and_switches_to_other_result(self) -> None:
        page = LoginRecoveryPage()
        reasoner = browser_agent.ListReasoner(commands=['ANSWER("done")'])
        agent = browser_agent.BrowserAgent(reasoner=reasoner, max_steps=6)
        result = agent.run(page=page, goal="example install guide")
        self.assertEqual(result.status, "completed")
        self.assertIn("element_0", page.clicked)
        self.assertIn("element_1", page.clicked)
        self.assertTrue(any("SKIP_LOGIN_REQUIRED_SITE" == item.command for item in result.history))
        self.assertIn("docs.example.com/install", page.url)

    def test_search_page_login_button_should_not_trigger_login_required_skip(self) -> None:
        page = FakePage()
        page.url = "https://www.google.com/search?q=abc"
        page.title = "Google 搜索"
        page.elements = {
            "element_0": {
                "tag": "a",
                "text": "登录",
                "placeholder": "",
                "role": "",
                "href": "https://accounts.google.com/",
            },
            "element_1": {
                "tag": "a",
                "text": "ABC 官方文档安装",
                "placeholder": "",
                "role": "",
                "href": "https://docs.example.com/install",
            },
        }
        reasoner = browser_agent.ListReasoner(commands=['ANSWER("done")'])
        agent = browser_agent.BrowserAgent(reasoner=reasoner, max_steps=4)
        result = agent.run(page=page, goal="abc 安装方式")
        self.assertEqual(result.status, "completed")
        self.assertFalse(any(item.command == "SKIP_LOGIN_REQUIRED_SITE" for item in result.history))

    def test_search_page_answer_blocked_until_open_external_result(self) -> None:
        page = ExternalResultPage()
        reasoner = browser_agent.ListReasoner(
            commands=[
                'ANSWER("直接总结")',
                "CLICK(element_1)",
                'ANSWER("完成总结")',
            ]
        )
        agent = browser_agent.BrowserAgent(
            reasoner=reasoner,
            max_steps=6,
            min_successful_actions_before_answer=1,
        )
        # 使用低匹配目标，避免 auto click 抢先执行，覆盖“先 ANSWER 被阻止”的路径。
        result = agent.run(page=page, goal="请帮我总结")
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.answer, "完成总结")
        self.assertTrue(any(item.message == "answer_blocked_need_open_result" for item in result.history))


if __name__ == "__main__":
    unittest.main()
