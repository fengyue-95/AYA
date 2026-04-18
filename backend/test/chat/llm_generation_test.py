"""LLM generation tests."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage

from backend.service.chat import llm_generation


class LlmGenerationTest(unittest.TestCase):
    def test_generate_answer_without_config(self) -> None:
        """未配置 API Key 时应返回空字符串。"""
        with patch.object(llm_generation, "_build_chat_client_from_env", return_value=None):
            result = llm_generation.generate_answer("sys", "user")
        self.assertEqual(result, "")

    def test_generate_answer_with_client(self) -> None:
        """有可用 LangChain chat model 时应返回模型输出文本。"""
        class FakeClient:
            def invoke(self, messages, config=None):
                _ = (messages, config)
                return AIMessage(content="ok")

        with patch.object(
            llm_generation,
            "_build_chat_client_from_env",
            return_value=(FakeClient(), "fake-model", 0.2, None),
        ):
            result = llm_generation.generate_answer("sys", "user")
        self.assertEqual(result, "ok")


if __name__ == "__main__":
    unittest.main()
