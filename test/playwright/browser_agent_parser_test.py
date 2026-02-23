"""Tests for action parser and prompt builder."""
from __future__ import annotations

import sys
from pathlib import Path
import unittest


ROOT_DIR = Path(__file__).resolve().parents[2]
PLAYWRIGHT_DIR = ROOT_DIR / "playwright"
if str(PLAYWRIGHT_DIR) not in sys.path:
    sys.path.insert(0, str(PLAYWRIGHT_DIR))

import browser_agent  # noqa: E402


class ActionParserTest(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = browser_agent.ActionParser()

    def test_parse_click(self) -> None:
        action = self.parser.parse("CLICK(element_1)")
        self.assertEqual(action.name, "CLICK")
        self.assertEqual(action.element_id, "element_1")

    def test_parse_type_with_quotes(self) -> None:
        action = self.parser.parse('TYPE("element_2", "hello world")')
        self.assertEqual(action.name, "TYPE")
        self.assertEqual(action.element_id, "element_2")
        self.assertEqual(action.text, "hello world")

    def test_parse_json_action(self) -> None:
        action = self.parser.parse('{"action":"TYPE","id":"element_3","text":"abc"}')
        self.assertEqual(action.name, "TYPE")
        self.assertEqual(action.element_id, "element_3")
        self.assertEqual(action.text, "abc")

    def test_parse_click_with_som_index(self) -> None:
        action = self.parser.parse("CLICK(5)")
        self.assertEqual(action.name, "CLICK")
        self.assertIsNone(action.element_id)
        self.assertEqual(action.som_index, 5)

    def test_parse_json_type_with_som_index(self) -> None:
        action = self.parser.parse('{"action":"TYPE","index":7,"text":"hello"}')
        self.assertEqual(action.name, "TYPE")
        self.assertIsNone(action.element_id)
        self.assertEqual(action.som_index, 7)
        self.assertEqual(action.text, "hello")

    def test_parse_invalid_action_raises(self) -> None:
        with self.assertRaises(browser_agent.ActionParseError):
            self.parser.parse("OPEN_URL(https://example.com)")

    def test_build_reasoner_prompt_contains_constraints(self) -> None:
        observation = browser_agent.Observation(
            url="https://example.com",
            title="Example",
            elements=(
                browser_agent.ElementSnapshot(
                    id="element_0",
                    tag="input",
                    text="",
                    placeholder="Search",
                    role="",
                    href="",
                    disabled=False,
                    in_viewport=True,
                ),
            ),
        )
        prompt = browser_agent.build_reasoner_prompt(
            goal="Search docs",
            observation=observation,
            history=(),
            reflection_hint=None,
            negative_memory=(),
        )
        self.assertIn("Goal: Search docs", prompt)
        self.assertIn("CLICK(id), TYPE(id, text)", prompt)
        self.assertIn("element_0", prompt)


if __name__ == "__main__":
    unittest.main()
