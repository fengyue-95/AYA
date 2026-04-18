"""LLM query rewrite tests."""
from __future__ import annotations

import unittest

from backend.algorithm.query_rewrite_llm import rewrite_with_llm


def _rewriter(history_snapshot: str, norm_input: str) -> str:
    _ = history_snapshot
    if norm_input == "那票据有什么要求？":
        return "财务报销对票据有什么要求？"
    return norm_input


class QueryRewriteLLMTest(unittest.TestCase):
    def test_rewrite_followup(self) -> None:
        history = ["user: 财务报销流程是什么？", "assistant: 说明了流程"]
        result = rewrite_with_llm("那票据有什么要求？", history, _rewriter)
        self.assertEqual(result.strategy, "llm")
        self.assertEqual(result.standalone_query, "财务报销对票据有什么要求？")

    def test_fallback_to_input(self) -> None:
        history = ["user: 上海天气怎么样？", "assistant: 给了天气"]
        result = rewrite_with_llm("那北京呢？", history, lambda _h, q: "")
        self.assertEqual(result.standalone_query, "那北京呢？")


if __name__ == "__main__":
    unittest.main()
