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


class NoChangeSearchLocator(FakeLocator):
    def click(self, timeout: int | None = None) -> None:
        _ = timeout
        if self.element_id not in self.page.elements:
            raise RuntimeError("missing element")
        self.page.clicked.append(self.element_id or "")
        # 故意不改 title/url，模拟“点击了但页面没变化”。


class NoChangeSearchPage(FakePage):
    def __init__(self) -> None:
        super().__init__()
        self.url = "https://www.google.com/search?q=python+install"
        self.title = "Google Search"
        self.elements = {
            "element_0": {
                "tag": "a",
                "text": "Python install docs official",
                "placeholder": "",
                "role": "",
                "href": "https://docs.example.com/python/install",
            },
            "element_1": {
                "tag": "a",
                "text": "Python install tutorial",
                "placeholder": "",
                "role": "",
                "href": "https://guide.example.com/python/install",
            },
        }

    def locator(self, selector: str) -> NoChangeSearchLocator:
        match = re.search(r"data-agent-id='([^']+)'", selector)
        element_id = match.group(1) if match else None
        return NoChangeSearchLocator(self, element_id)


class RevisitSearchPage(FakePage):
    def __init__(self) -> None:
        super().__init__()
        self.search_url = "https://www.google.com/search?q=python+install"
        self.goto(self.search_url)

    def goto(self, url: str, wait_until: str | None = None) -> None:
        _ = wait_until
        self.url = url
        if "google.com/search" in url:
            self.title = "Google Search"
            self.elements = {
                "element_0": {
                    "tag": "a",
                    "text": "Blog Python install",
                    "placeholder": "",
                    "role": "",
                    "href": "https://blog.example.com/python-install",
                },
                "element_1": {
                    "tag": "a",
                    "text": "Official Python docs install",
                    "placeholder": "",
                    "role": "",
                    "href": "https://docs.python.org/3/using/index.html",
                },
            }
            return
        if "blog.example.com/python-install" in url:
            self.title = "Blog install page"
            self.elements = {
                "element_0": {
                    "tag": "a",
                    "text": "Back to search",
                    "placeholder": "",
                    "role": "",
                    "href": self.search_url,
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


class CaptchaRecoveryPage(FakePage):
    def __init__(self) -> None:
        super().__init__()
        self.search_url = "https://www.google.com/search?q=playwright+install"
        self.goto(self.search_url)

    def goto(self, url: str, wait_until: str | None = None) -> None:
        _ = wait_until
        self.url = url
        if "google.com/search" in url:
            self.title = "Google Search"
            self.elements = {
                "element_0": {
                    "tag": "a",
                    "text": "Blocked result",
                    "placeholder": "",
                    "role": "",
                    "href": "https://blocked.example.com/challenge",
                },
                "element_1": {
                    "tag": "a",
                    "text": "Playwright install docs",
                    "placeholder": "",
                    "role": "",
                    "href": "https://docs.example.com/install",
                },
            }
            return
        if "blocked.example.com/challenge" in url:
            self.title = "Verify you are human"
            self.elements = {
                "element_0": {
                    "tag": "button",
                    "text": "I'm human",
                    "placeholder": "",
                    "role": "button",
                    "href": "",
                }
            }
            return
        if "docs.example.com/install" in url:
            self.title = "Install Guide"
            self.elements = {
                "element_0": {
                    "tag": "a",
                    "text": "Installation",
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


class InfoRichLoginPage(FakePage):
    def __init__(self) -> None:
        super().__init__()
        self.url = "https://hk-trip-com.translate.goog/guide"
        self.title = "南京到杭州 4-5 日行程（登录后查看更多）"
        self.elements = {
            "element_0": {
                "tag": "a",
                "text": "南京到杭州自驾建议：全程约 280 公里，建议分两段驾驶并预留服务区休息。",
                "placeholder": "",
                "role": "",
                "href": "https://example.com/route",
            },
            "element_1": {
                "tag": "a",
                "text": "高铁方案：南京南到杭州东约 1.5 小时，适合 4-5 日轻度出行。",
                "placeholder": "",
                "role": "",
                "href": "https://example.com/train",
            },
            "element_2": {
                "tag": "a",
                "text": "行程规划：西湖、灵隐寺、河坊街、千岛湖可按 4-5 日拆分。",
                "placeholder": "",
                "role": "",
                "href": "https://example.com/plan",
            },
            "element_3": {
                "tag": "button",
                "text": "登录",
                "placeholder": "",
                "role": "button",
                "href": "",
            },
        }


class LoginBouncePage(FakePage):
    def __init__(self) -> None:
        super().__init__()
        self.search_url = "https://www.google.com/search?q=python+install"
        self.goto(self.search_url)

    def goto(self, url: str, wait_until: str | None = None) -> None:
        _ = wait_until
        self.url = url
        if "google.com/search" in url:
            self.title = "Google Search"
            self.elements = {
                "element_0": {
                    "tag": "a",
                    "text": "Python install blog",
                    "placeholder": "",
                    "role": "",
                    "href": "https://blog.example.com/post/python-install",
                },
                "element_1": {
                    "tag": "a",
                    "text": "Python official docs install",
                    "placeholder": "",
                    "role": "",
                    "href": "https://docs.python.org/3/using/index.html",
                },
            }
            return
        if "blog.example.com/post/python-install" in url:
            self.title = "Blog post"
            self.elements = {
                "element_0": {
                    "tag": "a",
                    "text": "Continue reading",
                    "placeholder": "",
                    "role": "",
                    "href": "https://auth.example.com/login",
                }
            }
            return
        if "auth.example.com/login" in url:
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


class EarlyFinalizeReasoner:
    """在“信息已充分”提示下输出最终答案，否则继续执行动作。"""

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
        if reflection_hint and "Information appears sufficient" in reflection_hint:
            return (
                'ANSWER("安装步骤：1. 安装 Playwright 依赖；'
                '2. 执行 playwright install 下载浏览器；'
                '3. 运行示例测试验证环境。")'
            )
        return "CLICK(element_1)"


class SomIndexObserver:
    def observe(self, page: FakePage) -> browser_agent.Observation:
        elements = (
            browser_agent.ElementSnapshot(
                id="element_0",
                tag="input",
                text="",
                placeholder="Search",
                role="",
                href="",
                disabled=False,
                in_viewport=True,
                som_index=1,
            ),
            browser_agent.ElementSnapshot(
                id="element_1",
                tag="button",
                text="Submit",
                placeholder="",
                role="button",
                href="",
                disabled=False,
                in_viewport=True,
                som_index=2,
            ),
        )
        return browser_agent.Observation(url=page.url, title=page.title, elements=elements)


class BrowserAgentLoopTest(unittest.TestCase):
    def test_is_login_required_page_false_for_content_page_with_login_entry(self) -> None:
        observation = browser_agent.Observation(
            url="https://blog.example.com/travel-guide",
            title="南京到杭州 4-5 日行程建议",
            elements=(
                browser_agent.ElementSnapshot(
                    id="element_0",
                    tag="a",
                    text="登录",
                    placeholder="",
                    role="",
                    href="https://auth.example.com/login",
                    disabled=False,
                    in_viewport=True,
                ),
                browser_agent.ElementSnapshot(
                    id="element_1",
                    tag="p",
                    text="南京到杭州自驾建议第一天走宁杭高速，第二天西湖和灵隐寺，第三天千岛湖。",
                    placeholder="",
                    role="",
                    href="",
                    disabled=False,
                    in_viewport=True,
                ),
                browser_agent.ElementSnapshot(
                    id="element_2",
                    tag="p",
                    text="高铁方案可选南京南到杭州东，约一小时四十分钟，适合轻度游。",
                    placeholder="",
                    role="",
                    href="",
                    disabled=False,
                    in_viewport=True,
                ),
            ),
        )
        self.assertFalse(browser_agent.is_login_required_page(observation))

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

    def test_agent_auto_scrolls_when_procedural_goal_stalls(self) -> None:
        page = FakePage()
        reasoner = browser_agent.ListReasoner(
            commands=[
                "WAIT()",
                "WAIT()",
                "CLICK(element_1)",
                "CLICK(element_1)",
                'ANSWER("done")',
            ]
        )
        agent = browser_agent.BrowserAgent(
            reasoner=reasoner,
            max_steps=8,
            max_no_change_steps=2,
        )
        result = agent.run(page=page, goal="python 安装步骤")
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.answer, "done")
        self.assertTrue(any(item.command == "AUTO_SCROLL_DOWN()" for item in result.history))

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

    def test_agent_can_finalize_early_when_page_info_is_sufficient(self) -> None:
        page = FakePage()
        page.url = "https://docs.example.com/playwright/install"
        page.title = "Playwright 安装指南"
        page.elements = {
            "element_0": {
                "tag": "a",
                "text": "安装 Playwright: 使用 npm 安装测试依赖并初始化项目。",
                "placeholder": "",
                "role": "",
                "href": "https://docs.example.com/playwright/install#npm",
            },
            "element_1": {
                "tag": "a",
                "text": "运行 playwright install 下载 Chromium、Firefox、WebKit 浏览器。",
                "placeholder": "",
                "role": "",
                "href": "https://docs.example.com/playwright/install#browsers",
            },
            "element_2": {
                "tag": "a",
                "text": "验证步骤：执行示例测试并查看测试报告确认安装成功。",
                "placeholder": "",
                "role": "",
                "href": "https://docs.example.com/playwright/install#verify",
            },
        }
        reasoner = EarlyFinalizeReasoner()
        agent = browser_agent.BrowserAgent(
            reasoner=reasoner,
            max_steps=8,
            min_successful_actions_before_answer=1,
        )
        result = agent.run(page=page, goal="我想知道 playwright 的安装方式")
        self.assertEqual(result.status, "completed")
        self.assertLess(result.steps, 8)
        self.assertIn("安装步骤", result.answer or "")
        # 先有一次有效交互，再提前收敛答案。
        self.assertIn("element_1", page.clicked)

    def test_agent_resolves_som_index_action(self) -> None:
        page = FakePage()
        reasoner = browser_agent.ListReasoner(
            commands=[
                "CLICK(2)",
                'ANSWER("done")',
            ]
        )
        agent = browser_agent.BrowserAgent(
            reasoner=reasoner,
            observer=SomIndexObserver(),
            max_steps=4,
        )
        result = agent.run(page=page, goal="click with som")
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.answer, "done")
        self.assertIn("element_1", page.clicked)

    def test_agent_skips_human_verification_and_switches_to_other_result(self) -> None:
        page = CaptchaRecoveryPage()
        reasoner = browser_agent.ListReasoner(
            commands=[
                "CLICK(element_0)",
                "CLICK(element_1)",
                'ANSWER("done")',
            ]
        )
        agent = browser_agent.BrowserAgent(reasoner=reasoner, max_steps=8)
        # 使用低匹配目标，避免搜索页 auto-action 抢先点击其他结果。
        result = agent.run(page=page, goal="请继续浏览")
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.answer, "done")
        self.assertTrue(any(item.command == "SKIP_HUMAN_VERIFICATION_SITE" for item in result.history))
        self.assertIn("docs.example.com/install", page.url)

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

    def test_auto_click_should_avoid_repeating_same_no_change_element(self) -> None:
        page = NoChangeSearchPage()
        reasoner = browser_agent.ListReasoner(commands=['ANSWER("done")'])
        agent = browser_agent.BrowserAgent(reasoner=reasoner, max_steps=2)
        result = agent.run(page=page, goal="python install")
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.answer, "done")
        auto_commands = [item.command for item in result.history if item.command.startswith("AUTO_CLICK(")]
        self.assertGreaterEqual(len(auto_commands), 2)
        self.assertNotEqual(auto_commands[0], auto_commands[1])

    def test_should_skip_revisiting_same_result_url_from_search(self) -> None:
        page = RevisitSearchPage()
        reasoner = browser_agent.ListReasoner(
            commands=[
                "CLICK(element_0)",
                "CLICK(element_0)",
                "CLICK(element_0)",
                "CLICK(element_1)",
                'ANSWER("done")',
            ]
        )
        agent = browser_agent.BrowserAgent(reasoner=reasoner, max_steps=8)
        result = agent.run(page=page, goal="请继续浏览")
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.answer, "done")
        self.assertIn("docs.python.org", page.url)
        self.assertTrue(any(item.message.startswith("skip_revisit_url:") for item in result.history))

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

    def test_login_page_with_sufficient_visible_info_should_not_skip_immediately(self) -> None:
        page = InfoRichLoginPage()
        reasoner = browser_agent.ListReasoner(commands=['ANSWER("可见信息已足够总结")'])
        agent = browser_agent.BrowserAgent(reasoner=reasoner, max_steps=4)
        result = agent.run(page=page, goal="南京到杭州自驾或高铁4-5日游计划")
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.answer, "可见信息已足够总结")
        self.assertFalse(any(item.command == "SKIP_LOGIN_REQUIRED_SITE" for item in result.history))

    def test_login_skip_should_block_same_domain_family_and_avoid_bounce(self) -> None:
        page = LoginBouncePage()
        reasoner = browser_agent.ListReasoner(
            commands=[
                "CLICK(element_0)",
                'ANSWER("done")',
            ]
        )
        agent = browser_agent.BrowserAgent(reasoner=reasoner, max_steps=10)
        result = agent.run(page=page, goal="python install")
        self.assertEqual(result.status, "completed")
        self.assertIn("docs.python.org", page.url)
        skip_records = [item for item in result.history if item.command == "SKIP_LOGIN_REQUIRED_SITE"]
        self.assertGreaterEqual(len(skip_records), 1)
        auto_clicks = [item.command for item in result.history if item.command.startswith("AUTO_CLICK(")]
        # 第一次允许点 blog，跳过登录后不应再次点回同一域族。
        self.assertTrue(auto_clicks.count("AUTO_CLICK(element_0)") <= 1)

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

    def test_link_only_answer_should_be_blocked_and_continue(self) -> None:
        page = FakePage()
        page.url = "https://docs.example.com/python"
        page.title = "Python Install Guide"
        reasoner = browser_agent.ListReasoner(
            commands=[
                'ANSWER("你可以访问 https://liaoxuefeng.com/books/python/install/index.html 获取安装步骤。")',
                'ANSWER("安装步骤：1. 下载 Python 安装包；2. 勾选加入 PATH；3. 运行 python --version 验证。")',
            ]
        )
        agent = browser_agent.BrowserAgent(reasoner=reasoner, max_steps=4)
        result = agent.run(page=page, goal="总结这个页面内容")
        self.assertEqual(result.status, "completed")
        self.assertIn("安装步骤", result.answer or "")
        self.assertTrue(any(item.message == "answer_blocked_link_only" for item in result.history))


if __name__ == "__main__":
    unittest.main()
