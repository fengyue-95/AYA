"""Tests for LangChain-based LLM generation."""
from __future__ import annotations

import pathlib
import sys
import unittest
from unittest.mock import patch

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import StructuredTool

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.service.chat import llm_generation
from backend.service.chat.llm_generation import generate_answer_with_tools, generate_multimodal_answer


class FakeBoundToolModel:
    def __init__(self, responses=None, error_times: int = 0):
        self._responses = list(responses or [])
        self._error_times = error_times
        self.bound_tools = None
        self.calls: list[list[object]] = []

    def bind_tools(self, tools):
        self.bound_tools = list(tools)
        return self

    def invoke(self, messages, config=None):
        _ = config
        self.calls.append(list(messages))
        if self._error_times > 0:
            self._error_times -= 1
            raise RuntimeError("transient llm error")
        if not self._responses:
            raise AssertionError("no fake response left")
        next_item = self._responses.pop(0)
        if isinstance(next_item, Exception):
            raise next_item
        if callable(next_item):
            return next_item(list(messages))
        return next_item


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

    def test_generate_answer_with_tools_executes_tool_then_returns_final_answer(self) -> None:
        def echo(text: str) -> str:
            """echo"""
            return f"echo:{text}"

        tool = StructuredTool.from_function(
            func=echo,
            name="echo",
            description="echo",
        )

        def final_response(messages):
            tool_messages = [item for item in messages if isinstance(item, ToolMessage)]
            self.assertEqual(tool_messages[-1].content, "echo:hi")
            self.assertEqual(tool_messages[-1].status, "success")
            return AIMessage(content="done")

        fake_llm = FakeBoundToolModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[{"name": "echo", "args": {"text": "hi"}, "id": "call_1", "type": "tool_call"}],
                ),
                final_response,
            ]
        )

        with patch("service.chat.llm_generation._build_chat_client_from_env") as mock_build:
            mock_build.return_value = (fake_llm, "fake", 0.0, None)
            reply = generate_answer_with_tools("sys", "user", [tool])
        self.assertEqual(reply, "done")
        self.assertEqual([tool.name for tool in fake_llm.bound_tools], ["echo"])

    def test_generate_answer_with_tools_retries_after_tool_error_feedback(self) -> None:
        def flaky(text: str) -> str:
            """flaky"""
            if text == "bad":
                raise ValueError("bad input")
            return f"ok:{text}"

        tool = StructuredTool.from_function(
            func=flaky,
            name="flaky",
            description="flaky",
        )

        def retry_response(messages):
            tool_messages = [item for item in messages if isinstance(item, ToolMessage)]
            self.assertEqual(tool_messages[-1].status, "error")
            self.assertIn("ValueError", tool_messages[-1].content)
            return AIMessage(
                content="",
                tool_calls=[{"name": "flaky", "args": {"text": "good"}, "id": "call_2", "type": "tool_call"}],
            )

        def final_response(messages):
            tool_messages = [item for item in messages if isinstance(item, ToolMessage)]
            self.assertEqual(tool_messages[-1].status, "success")
            self.assertEqual(tool_messages[-1].content, "ok:good")
            return AIMessage(content="fixed")

        fake_llm = FakeBoundToolModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[{"name": "flaky", "args": {"text": "bad"}, "id": "call_1", "type": "tool_call"}],
                ),
                retry_response,
                final_response,
            ]
        )

        with patch("service.chat.llm_generation._build_chat_client_from_env") as mock_build:
            mock_build.return_value = (fake_llm, "fake", 0.0, None)
            reply = generate_answer_with_tools("sys", "user", [tool], max_rounds=4)
        self.assertEqual(reply, "fixed")

    def test_generate_answer_with_tools_unknown_tool_name_feeds_back_error(self) -> None:
        def final_response(messages):
            tool_messages = [item for item in messages if isinstance(item, ToolMessage)]
            self.assertEqual(tool_messages[-1].status, "error")
            self.assertIn("not available", tool_messages[-1].content)
            return AIMessage(content="fallback")

        fake_llm = FakeBoundToolModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[{"name": "missing_tool", "args": {"text": "hi"}, "id": "call_1", "type": "tool_call"}],
                ),
                final_response,
            ]
        )

        with patch("service.chat.llm_generation._build_chat_client_from_env") as mock_build:
            mock_build.return_value = (fake_llm, "fake", 0.0, None)
            reply = generate_answer_with_tools("sys", "user", [], max_rounds=3)
        self.assertEqual(reply, "fallback")

    def test_generate_answer_with_tools_invalid_tool_args_feeds_back_error(self) -> None:
        def echo(text: str) -> str:
            """echo"""
            return f"echo:{text}"

        tool = StructuredTool.from_function(
            func=echo,
            name="echo",
            description="echo",
        )

        def final_response(messages):
            tool_messages = [item for item in messages if isinstance(item, ToolMessage)]
            self.assertEqual(tool_messages[-1].status, "error")
            self.assertIn("ValidationError", tool_messages[-1].content)
            return AIMessage(content="retry-done")

        fake_llm = FakeBoundToolModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[{"name": "echo", "args": {"wrong": "x"}, "id": "call_1", "type": "tool_call"}],
                ),
                final_response,
            ]
        )

        with patch("service.chat.llm_generation._build_chat_client_from_env") as mock_build:
            mock_build.return_value = (fake_llm, "fake", 0.0, None)
            reply = generate_answer_with_tools("sys", "user", [tool], max_rounds=3)
        self.assertEqual(reply, "retry-done")

    def test_generate_answer_with_tools_returns_empty_after_invoke_retry_exhaustion(self) -> None:
        fake_llm = FakeBoundToolModel(error_times=3)
        with (
            patch("service.chat.llm_generation._build_chat_client_from_env") as mock_build,
            patch.dict("os.environ", {"CHAT_LLM_INVOKE_MAX_RETRIES": "2"}, clear=False),
        ):
            mock_build.return_value = (fake_llm, "fake", 0.0, None)
            reply = generate_answer_with_tools("sys", "user", [])
        self.assertEqual(reply, "")
        self.assertEqual(len(fake_llm.calls), 3)

    def test_generate_answer_with_tools_forwards_user_id_to_invoke_config(self) -> None:
        fake_llm = FakeMessagesListChatModel(responses=[AIMessage(content="ok")])
        with (
            patch("service.chat.llm_generation._build_chat_client_from_env") as mock_build,
            patch("service.chat.llm_generation.get_langchain_callback", return_value=None),
            patch("service.chat.llm_generation.build_langchain_invoke_config") as mock_config,
        ):
            mock_build.return_value = (fake_llm, "fake", 0.0, None)
            mock_config.return_value = {"metadata": {"langfuse_user_id": "19950617"}}
            reply = generate_answer_with_tools(
                "sys",
                "user",
                [],
                session_id="sess-42",
                user_id=19950617,
            )
        self.assertEqual(reply, "ok")
        mock_config.assert_called_once_with(
            session_id="sess-42",
            user_id=19950617,
            callbacks=None,
        )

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

    def test_polish_answer_forwards_user_id(self) -> None:
        with patch("service.chat.llm_generation.summarize_answer_for_frontend") as mock_summary:
            mock_summary.return_value = "ok"
            _ = llm_generation.polish_answer_for_frontend(
                "原文",
                session_id="sess-777",
                user_id=19950617,
            )
        mock_summary.assert_called_once_with(
            answer="原文",
            session_id="sess-777",
            user_id=19950617,
        )

    def test_generate_multimodal_answer_uses_qwen_agent(self) -> None:
        fake_agent = unittest.mock.Mock()
        fake_agent.invoke_multimodal.return_value = {"text": "图片总结"}
        with patch("service.chat.llm_generation.QwenOmniAgent", return_value=fake_agent) as mock_agent_cls:
            reply = generate_multimodal_answer(
                "sys",
                "user",
                image_paths=["/tmp/demo.png"],
                session_id="sess-1",
                user_id=19950617,
            )
        self.assertEqual(reply, "图片总结")
        mock_agent_cls.assert_called_once_with(
            modalities=["text"],
            stream=False,
            session_id="sess-1",
            user_id=19950617,
        )
        fake_agent.invoke_multimodal.assert_called_once()

    def test_build_reassurance_greeting_forwards_to_summarizer(self) -> None:
        with patch("service.chat.llm_generation.build_reassurance_greeting") as mock_build:
            mock_build.return_value = "已收到您的需求。"
            output = llm_generation.build_reassurance_greeting_for_frontend("原始问题")
        self.assertEqual(output, "已收到您的需求。")
        mock_build.assert_called_once_with(user_request="原始问题", session_id=None)

    def test_build_reassurance_greeting_forwards_session_id(self) -> None:
        with patch("service.chat.llm_generation.build_reassurance_greeting") as mock_build:
            mock_build.return_value = "ok"
            _ = llm_generation.build_reassurance_greeting_for_frontend("原始问题", session_id="sess-999")
        mock_build.assert_called_once_with(user_request="原始问题", session_id="sess-999")

    def test_build_reassurance_greeting_forwards_user_id(self) -> None:
        with patch("service.chat.llm_generation.build_reassurance_greeting") as mock_build:
            mock_build.return_value = "ok"
            _ = llm_generation.build_reassurance_greeting_for_frontend(
                "原始问题",
                session_id="sess-999",
                user_id=19950617,
            )
        mock_build.assert_called_once_with(
            user_request="原始问题",
            session_id="sess-999",
            user_id=19950617,
        )


if __name__ == "__main__":
    unittest.main()
