"""RAG pipeline tests (rewrite + retrieval + structured refs)."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.service.chat import rag_pipeline


class RagPipelineTest(unittest.TestCase):
    def test_build_standalone_query_keyword(self) -> None:
        """当没有 LLM rewriter 时，应走关键词拼接策略。"""
        result = rag_pipeline.build_standalone_query(
            norm_input="票据要求",
            history_snapshot=["user: 财务报销流程"],
            domain_hint="财务报销",
            s_inertia=0.6,
            rewriter=None,
        )
        self.assertEqual(result.strategy, "keyword")
        self.assertEqual(result.standalone_query, "财务报销 票据要求")

    def test_build_standalone_query_llm(self) -> None:
        """当 s_inertia 较高且提供 rewriter 时，应走 LLM 重写。"""
        def _rewriter(_history: str, _query: str) -> str:
            return "财务报销对票据有什么要求？"

        result = rag_pipeline.build_standalone_query(
            norm_input="那票据有什么要求？",
            history_snapshot=["user: 财务报销流程是什么？"],
            domain_hint="财务报销",
            s_inertia=0.7,
            rewriter=_rewriter,
        )
        self.assertEqual(result.strategy, "llm")
        self.assertEqual(result.standalone_query, "财务报销对票据有什么要求？")

    def test_retrieve_rag_context_structured_refs(self) -> None:
        """检索结果应被转成结构化引用格式（含来源/置信度）。"""
        messages = [SimpleNamespace(role="user", content="票据要求")]
        domain_docs = [
            {"score": 0.91, "payload": {"text": "财务制度第5条", "title": "制度条款"}},
            {"score": 0.88, "payload": {"text": "财务制度第12条", "title": "制度条款"}},
        ]
        memory_docs = [
            {"score": 0.77, "payload": {"text": "上次报销票据需盖章", "source": "memory"}},
        ]

        with patch.object(rag_pipeline, "get_embedding", return_value=[0.1, 0.2]), \
            patch.object(rag_pipeline, "search_domain_knowledge_docs", return_value=domain_docs), \
            patch.object(rag_pipeline, "search_user_memory_docs", return_value=memory_docs):
            rewrite_result, domain_refs, memory_refs = rag_pipeline.retrieve_rag_context(
                domain_id="finance",
                user_id=42,
                messages=messages,
                current_vector=[0.1, 0.2],
                domain_hint="财务报销",
                s_inertia=0.6,
                rewriter=None,
            )

        self.assertEqual(rewrite_result.strategy, "keyword")
        self.assertEqual(len(domain_refs), 2)
        self.assertEqual(domain_refs[0]["source"], "domain_knowledge")
        self.assertEqual(domain_refs[0]["score"], 0.91)
        self.assertEqual(len(memory_refs), 1)
        self.assertEqual(memory_refs[0]["source"], "memory")


if __name__ == "__main__":
    unittest.main()
