from __future__ import annotations

import pathlib
import sys
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.service.chat.frontend_polish import answer_summarizer
from backend.service.chat.frontend_polish import reassurance_greeting_builder as greeting_builder


class FrontendAnswerSummarizerTest(unittest.TestCase):
    def test_disabled_returns_normalized_raw_text(self) -> None:
        with patch.dict("os.environ", {"CHAT_POLISH_ENABLED": "0"}):
            output = answer_summarizer.summarize_answer_for_frontend("a\r\n\r\n\r\nb")
        self.assertEqual(output, "a\n\nb")

    def test_missing_required_small_model_config_raises(self) -> None:
        env = {
            "CHAT_POLISH_ENABLED": "1",
            "CHAT_POLISH_SMALL_MODEL": "",
            "CHAT_POLISH_SMALL_BASE_URL": "http://x/v1",
            "CHAT_POLISH_SMALL_API_KEY": "k",
            "CHAT_POLISH_SMALL_TEMPERATURE": "0.2",
            "CHAT_POLISH_SMALL_MAX_TOKENS": "256",
            # 即使有主模型配置，也不允许兜底
            "OPENAI_API_KEY": "main-key",
        }
        with patch.dict("os.environ", env, clear=False):
            with self.assertRaises(RuntimeError):
                answer_summarizer.summarize_answer_for_frontend("原文")

    def test_small_model_invoke_success(self) -> None:
        captured: dict[str, object] = {}

        class FakeLLM:
            def invoke(self, _prompt, config=None):
                captured["prompt"] = _prompt
                _ = config
                return AIMessage(content="段落1\n\n- 条目A\n- 条目B")

        env = {
            "CHAT_POLISH_ENABLED": "1",
            "CHAT_POLISH_SMALL_MODEL": "qwen3.5-plus",
            "CHAT_POLISH_SMALL_BASE_URL": "https://example.com/v1",
            "CHAT_POLISH_SMALL_API_KEY": "sk-test",
            "CHAT_POLISH_SMALL_TEMPERATURE": "0.2",
            "CHAT_POLISH_SMALL_MAX_TOKENS": "256",
        }
        with (
            patch.dict("os.environ", env, clear=False),
            patch("service.chat.frontend_polish.common.build_chat_llm", return_value=FakeLLM()) as mock_build,
        ):
            output = answer_summarizer.summarize_answer_for_frontend("原文", session_id="sess-1")
        self.assertIn("条目A", output)
        mock_build.assert_called_once()
        prompt = captured.get("prompt")
        self.assertIsInstance(prompt, list)
        self.assertEqual(len(prompt), 2)
        self.assertIsInstance(prompt[0], SystemMessage)
        self.assertIsInstance(prompt[1], HumanMessage)
        self.assertIn("你是前端回答总结器", prompt[0].content)
        self.assertIn("原始内容：\n原文", prompt[1].content)

    def test_build_reassurance_greeting_falls_back_when_disabled(self) -> None:
        with patch.dict("os.environ", {"CHAT_POLISH_ENABLED": "0"}):
            output = greeting_builder.build_reassurance_greeting("生成一个关于医疗 AI 的白皮书")
        self.assertIn("已收到您的需求", output)
        self.assertIn("生成一个关于医疗 AI 的白皮书", output)

    def test_build_reassurance_greeting_uses_small_model_when_available(self) -> None:
        captured: dict[str, object] = {}

        class FakeLLM:
            def invoke(self, _prompt, config=None):
                captured["prompt"] = _prompt
                _ = config
                return AIMessage(content="已收到您的需求，正在为您整理生成式AI医疗影像白皮书。")

        env = {
            "CHAT_POLISH_ENABLED": "1",
            "CHAT_POLISH_SMALL_MODEL": "qwen3.5-plus",
            "CHAT_POLISH_SMALL_BASE_URL": "https://example.com/v1",
            "CHAT_POLISH_SMALL_API_KEY": "sk-test",
            "CHAT_POLISH_SMALL_TEMPERATURE": "0.2",
            "CHAT_POLISH_SMALL_MAX_TOKENS": "256",
        }
        with (
            patch.dict("os.environ", env, clear=False),
            patch("service.chat.frontend_polish.common.build_chat_llm", return_value=FakeLLM()) as mock_build,
        ):
            output = greeting_builder.build_reassurance_greeting("生成一个关于医疗 AI 的白皮书", session_id="sess-2")
        self.assertEqual(output, "已收到您的需求，正在为您整理生成式AI医疗影像白皮书。")
        mock_build.assert_called_once()
        prompt = captured.get("prompt")
        self.assertIsInstance(prompt, list)
        self.assertEqual(len(prompt), 2)
        self.assertIsInstance(prompt[0], SystemMessage)
        self.assertIsInstance(prompt[1], HumanMessage)
        self.assertIn("你是任务确认反馈润色器", prompt[0].content)
        self.assertIn("用户需求：\n生成一个关于医疗 AI 的白皮书", prompt[1].content)


if __name__ == "__main__":
    unittest.main()
