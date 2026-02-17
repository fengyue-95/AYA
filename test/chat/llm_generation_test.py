"""LLM generation tests."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from service.chat import llm_generation


class LlmGenerationTest(unittest.TestCase):
    def test_generate_answer_without_config(self) -> None:
        """未配置 API Key 时应返回空字符串。"""
        with patch.object(llm_generation, "_build_chat_client_from_env", return_value=None):
            result = llm_generation.generate_answer("sys", "user")
        self.assertEqual(result, "")

    def test_generate_answer_with_client(self) -> None:
        """有可用客户端时应返回模型输出文本。"""
        class FakeMessage:
            def __init__(self, content: str) -> None:
                self.content = content

        class FakeChoice:
            def __init__(self, content: str) -> None:
                self.message = FakeMessage(content)

        class FakeResp:
            def __init__(self, content: str) -> None:
                self.choices = [FakeChoice(content)]

        class FakeClient:
            class chat:
                class completions:
                    @staticmethod
                    def create(**_kwargs):
                        return FakeResp("ok")

        with patch.object(
            llm_generation,
            "_build_chat_client_from_env",
            return_value=(FakeClient(), "fake-model", 0.2, None),
        ):
            result = llm_generation.generate_answer("sys", "user")
        self.assertEqual(result, "ok")


if __name__ == "__main__":
    unittest.main()
