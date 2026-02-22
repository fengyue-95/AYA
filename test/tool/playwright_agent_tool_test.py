"""Tests for local playwright agent tool wrappers."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tool" / "local" / "playwright_agent_tool.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("playwright_agent_tool_test_mod", MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load module for test")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class PlaywrightAgentToolTest(unittest.TestCase):
    def test_run_tool_scripted_success(self) -> None:
        mod = _load_module()

        class FakeModule:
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
                    min_action_delay_seconds,
                    max_action_delay_seconds,
                    user_agent,
                    cookies,
                )
                return SimpleNamespace(
                    status="completed",
                    answer="done",
                    steps=2,
                    history=(
                        SimpleNamespace(
                            step=1,
                            command="CLICK(element_1)",
                            action=SimpleNamespace(compact=lambda: "CLICK(element_1)"),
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

        with patch.object(mod, "_load_browser_agent_module", return_value=FakeModule):
            result = mod.playwright_agent_run_tool(
                goal="find docs",
                scripted_actions=["CLICK(element_1)", 'ANSWER("done")'],
                search_fallback=True,
            )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["answer"], "done")
        self.assertIn("resolved_start_url", result)
        self.assertEqual(result["history"][0]["command"], "CLICK(element_1)")

    def test_run_tool_returns_error_when_goal_missing_and_no_start_url(self) -> None:
        mod = _load_module()
        with patch.object(mod, "_load_browser_agent_module", return_value=object()):
            result = mod.playwright_agent_run_tool(
                goal="",
                start_url=None,
                search_fallback=True,
                scripted_actions=["WAIT()"],
            )
        self.assertIn("error", result)


if __name__ == "__main__":
    unittest.main()
