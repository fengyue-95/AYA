"""Prompt assembly tests for RAG + memory."""
from __future__ import annotations

import unittest

from service.chat.chat import _build_augmented_user_prompt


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
        self.assertIn("【权威知识】", prompt)
        self.assertIn("财务制度第5条", prompt)
        self.assertIn("【长期记忆】", prompt)
        self.assertIn("上次报销需要盖章", prompt)
        self.assertIn("【冲突处理规则】", prompt)
        self.assertIn("【最近对话】", prompt)
        self.assertIn("【当前问题】", prompt)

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
        self.assertIn("【权威知识】", prompt)
        self.assertIn("财务制度第12条", prompt)
        self.assertNotIn("【长期记忆】", prompt)
        self.assertNotIn("【冲突处理规则】", prompt)


if __name__ == "__main__":
    unittest.main()
