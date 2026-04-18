"""Prompt assembly tests for RAG + memory."""
from __future__ import annotations

import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.service.chat.chat import _build_augmented_user_prompt, _build_prompt_bundle


class PromptAssemblyTest(unittest.TestCase):
    def test_prompt_includes_domain_and_memory(self) -> None:
        """同时有权威知识与长期记忆时，必须包含冲突优先规则。"""
        user_template = "{{input}}"
        domain_refs = [
            {
                "id": "doc-1",
                "source": "domain_knowledge",
                "title": "制度条款",
                "score": 0.92,
                "text": "财务制度第5条",
            }
        ]
        memory_refs = [
            {
                "id": "mem-1",
                "source": "long_memory",
                "title": "",
                "score": 0.7,
                "text": "上次报销需要盖章",
            }
        ]
        history = ["user: 报销流程？", "assistant: 说明流程"]
        prompt = _build_augmented_user_prompt(
            user_template=user_template,
            standalone_query="票据要求",
            domain_refs=domain_refs,
            memory_refs=memory_refs,
            history_snapshot=history,
        )
        self.assertIn("### 权威知识 (RAG)", prompt)
        self.assertIn("财务制度第5条", prompt)
        self.assertIn("### 长期记忆 (用户历史背景)", prompt)
        self.assertIn("上次报销需要盖章", prompt)
        self.assertIn("### 近期对话 (短期记忆)", prompt)
        self.assertIn("### 用户当前真实意图", prompt)

    def test_prompt_without_memory(self) -> None:
        """没有长期记忆时，不应插入冲突处理规则。"""
        user_template = "{{input}}"
        domain_refs = [
            {
                "id": "doc-1",
                "source": "domain_knowledge",
                "title": "",
                "score": 0.9,
                "text": "财务制度第12条",
            }
        ]
        prompt = _build_augmented_user_prompt(
            user_template=user_template,
            standalone_query="票据要求",
            domain_refs=domain_refs,
            memory_refs=[],
            history_snapshot=[],
        )
        self.assertIn("### 权威知识 (RAG)", prompt)
        self.assertIn("财务制度第12条", prompt)
        self.assertNotIn("### 长期记忆 (用户历史背景)", prompt)

    def test_prompt_bundle_injects_default_runtime_tools(self) -> None:
        template = SimpleNamespace(
            system_prompt="sys",
            user_template="{{input}}",
            tools=["send_email"],
            mcp_servers=[],
        )
        with patch("service.chat.chat._resolve_prompt_template", return_value=template):
            _system_prompt, _user_template, tools, _mcp_servers = _build_prompt_bundle("general")
        self.assertIn("send_email", tools)
        self.assertIn("ask-user", tools)
        self.assertIn("file_write", tools)
        self.assertIn("file_read", tools)
        self.assertIn("file_list", tools)


if __name__ == "__main__":
    unittest.main()
