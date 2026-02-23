"""Tests for DOM observer and Playwright action actor."""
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

    def fill(self, text: str, timeout: int | None = None) -> None:
        _ = timeout
        if self.element_id not in self.page.elements:
            raise RuntimeError("missing element")
        self.page.typed[self.element_id or ""] = text
        self.page.elements[self.element_id or ""]["text"] = text
        self.page.title = f"typed-{self.element_id}"


class FakePage:
    def __init__(self) -> None:
        self.url = "https://example.test"
        self.title = "home"
        self.elements = {
            "element_0": {"tag": "input", "text": "", "placeholder": "Search", "role": "", "href": ""},
            "element_1": {"tag": "button", "text": "Go", "placeholder": "", "role": "button", "href": ""},
            "element_2": {"tag": "a", "text": "More", "placeholder": "", "role": "", "href": "https://example.test/more"},
        }
        self.clicked: list[str] = []
        self.typed: dict[str, str] = {}
        self.wait_calls: list[tuple[str, int | None]] = []
        self.timeout_calls: list[int] = []
        self.scroll_calls = 0

    def wait_for_load_state(self, state: str, timeout: int | None = None) -> None:
        self.wait_calls.append((state, timeout))

    def wait_for_timeout(self, timeout_ms: int) -> None:
        self.timeout_calls.append(timeout_ms)

    def evaluate(self, script: str, arg: dict | None = None):
        if "window.scrollBy" in script:
            self.scroll_calls += 1
            self.title = f"scrolled-{self.scroll_calls}"
            return None
        max_elements = (arg or {}).get("maxElements", 80)
        elements = []
        for index, (element_id, item) in enumerate(self.elements.items()):
            if index >= max_elements:
                break
            elements.append(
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
        return {"url": self.url, "title": self.title, "elements": elements}

    def locator(self, selector: str) -> FakeLocator:
        match = re.search(r"data-agent-id='([^']+)'", selector)
        element_id = match.group(1) if match else None
        return FakeLocator(self, element_id)


class FakeVisualPage(FakePage):
    def __init__(self) -> None:
        super().__init__()
        self.som_cleared = False

    def evaluate(self, script: str, arg: dict | None = None):
        if "__aya_som_overlay_root__" in script and "drawnIds" in script:
            ids = list((arg or {}).get("ids") or [])
            return ids[:2]
        if "__aya_som_overlay_root__" in script and "removeChild" in script:
            self.som_cleared = True
            return None
        return super().evaluate(script, arg)

    def screenshot(self, type: str = "png", full_page: bool = False):
        _ = (type, full_page)
        return b"fake-image"


class TimeoutWaitPage(FakePage):
    def wait_for_load_state(self, state: str, timeout: int | None = None) -> None:
        self.wait_calls.append((state, timeout))
        raise RuntimeError("Timeout 5000ms exceeded.")


class ObserverAndActorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.page = FakePage()

    def test_observer_extracts_interactive_elements(self) -> None:
        observer = browser_agent.DOMObserver(max_elements=2)
        snapshot = observer.observe(self.page)
        self.assertEqual(snapshot.url, "https://example.test")
        self.assertEqual(snapshot.title, "home")
        self.assertEqual(len(snapshot.elements), 2)
        self.assertEqual(snapshot.elements[0].id, "element_0")

    def test_actor_click_and_type(self) -> None:
        actor = browser_agent.PlaywrightActor()
        click_feedback = actor.execute(
            self.page,
            browser_agent.AgentAction(name="CLICK", element_id="element_1"),
        )
        type_feedback = actor.execute(
            self.page,
            browser_agent.AgentAction(name="TYPE", element_id="element_0", text="playwright"),
        )
        self.assertTrue(click_feedback.success)
        self.assertTrue(type_feedback.success)
        self.assertIn("element_1", self.page.clicked)
        self.assertEqual(self.page.typed["element_0"], "playwright")

    def test_actor_missing_element(self) -> None:
        actor = browser_agent.PlaywrightActor()
        feedback = actor.execute(
            self.page,
            browser_agent.AgentAction(name="CLICK", element_id="element_999"),
        )
        self.assertFalse(feedback.success)
        self.assertIn("element_not_found", feedback.message)

    def test_actor_scroll_and_wait(self) -> None:
        actor = browser_agent.PlaywrightActor(human_like=False)
        scroll_feedback = actor.execute(self.page, browser_agent.AgentAction(name="SCROLL_DOWN"))
        wait_feedback = actor.execute(self.page, browser_agent.AgentAction(name="WAIT"))
        self.assertTrue(scroll_feedback.success)
        self.assertTrue(wait_feedback.success)
        self.assertEqual(self.page.scroll_calls, 1)
        self.assertEqual(self.page.timeout_calls, [800])

    def test_observer_builds_som_indices_and_screenshot(self) -> None:
        page = FakeVisualPage()
        observer = browser_agent.DOMObserver(enable_set_of_mark=True, max_elements=5)
        snapshot = observer.observe(page)
        self.assertIsNotNone(snapshot.som_image_base64)
        self.assertTrue(snapshot.som_image_base64)
        self.assertEqual(snapshot.elements[0].som_index, 1)
        self.assertEqual(snapshot.elements[1].som_index, 2)
        self.assertIsNone(snapshot.elements[2].som_index)
        self.assertTrue(page.som_cleared)

    def test_actor_click_not_failed_by_networkidle_timeout(self) -> None:
        page = TimeoutWaitPage()
        actor = browser_agent.PlaywrightActor()
        feedback = actor.execute(page, browser_agent.AgentAction(name="CLICK", element_id="element_1"))
        self.assertTrue(feedback.success)
        self.assertEqual(feedback.message, "clicked:element_1")


if __name__ == "__main__":
    unittest.main()
