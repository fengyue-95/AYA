from __future__ import annotations

import pathlib
import sys
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from llm import frontend_answer_summarizer as summarizer


class FrontendAnswerSummarizerTest(unittest.TestCase):
    def test_disabled_returns_normalized_raw_text(self) -> None:
        with patch.dict("os.environ", {"CHAT_POLISH_ENABLED": "0"}):
            output = summarizer.summarize_answer_for_frontend("a\r\n\r\n\r\nb")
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
                summarizer.summarize_answer_for_frontend("原文")

    def test_small_model_invoke_success(self) -> None:
        class FakeLLM:
            def invoke(self, _prompt: str, config=None):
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
            patch("llm.frontend_answer_summarizer.build_chat_llm", return_value=FakeLLM()) as mock_build,
        ):
            output = summarizer.summarize_answer_for_frontend("原文", session_id="sess-1")
        self.assertIn("条目A", output)
        mock_build.assert_called_once()


if __name__ == "__main__":
    unittest.main()

