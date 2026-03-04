"""Tests for LangChain-based LLM generation."""
from __future__ import annotations

import pathlib
import sys
import unittest
from unittest.mock import patch

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from service.chat import llm_generation
from service.chat.llm_generation import generate_answer_with_tools


class LLMGenerationTest(unittest.TestCase):
    def test_build_chat_client_passes_session_to_default_builder(self) -> None:
        with patch("service.chat.llm_generation.build_default_chat_llm") as mock_builder:
            fake_llm = object()
            mock_builder.return_value = fake_llm
            callback = object()
            output = llm_generation._build_chat_client_from_env(
                session_id="sess-123",
                callbacks=[callback],
            )
        self.assertIsNotNone(output)
        self.assertIs(output[0], fake_llm)
        mock_builder.assert_called_once_with(session_id="sess-123", callbacks=[callback])

    def test_generate_answer_with_tools_fake_llm(self) -> None:
        # 使用假模型返回固定输出，避免真实网络调用
        fake_llm = FakeMessagesListChatModel(responses=[AIMessage(content="ok")])
        with patch("service.chat.llm_generation._build_chat_client_from_env") as mock_build:
            mock_build.return_value = (fake_llm, "fake", 0.0, None)
            reply = generate_answer_with_tools("sys", "user", [])
            self.assertEqual(reply, "ok")

    def test_generate_answer_with_tools_and_tool_available(self) -> None:
        # 构造一个可调用工具
        def echo(text: str) -> str:
            """echo"""
            return f"echo:{text}"

        tool = StructuredTool.from_function(
            func=echo,
            name="echo",
            description="echo",
        )

        # 模型直接返回最终回答（工具存在但不触发调用）
        fake_llm = FakeMessagesListChatModel(responses=[AIMessage(content="done")])

        class FakeAgent:
            def invoke(self, *_args, **_kwargs):
                return {"messages": [AIMessage(content="done")]}

        with (
            patch("service.chat.llm_generation._build_chat_client_from_env") as mock_build,
            patch("service.chat.llm_generation.create_agent") as mock_agent,
        ):
            mock_build.return_value = (fake_llm, "fake", 0.0, None)
            mock_agent.return_value = FakeAgent()
            reply = generate_answer_with_tools("sys", "user", [tool])
            self.assertEqual(reply, "done")

    def test_polish_answer_forwards_to_summarizer(self) -> None:
        with patch("service.chat.llm_generation.summarize_answer_for_frontend") as mock_summary:
            mock_summary.return_value = "整理后"
            output = llm_generation.polish_answer_for_frontend("原文")
        self.assertEqual(output, "整理后")
        mock_summary.assert_called_once_with(answer="原文", session_id=None)

    def test_polish_answer_forwards_session_id(self) -> None:
        with patch("service.chat.llm_generation.summarize_answer_for_frontend") as mock_summary:
            mock_summary.return_value = "ok"
            _ = llm_generation.polish_answer_for_frontend("原文", session_id="sess-777")
        mock_summary.assert_called_once_with(answer="原文", session_id="sess-777")


if __name__ == "__main__":
    unittest.main()
