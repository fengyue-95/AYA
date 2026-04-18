"""Keyword injection query rewrite tests."""
from __future__ import annotations

import unittest

from backend.algorithm.query_rewrite_keyword import rewrite_with_keyword


class QueryRewriteKeywordTest(unittest.TestCase):
    def test_prefix_keyword(self) -> None:
        result = rewrite_with_keyword("票据要求", "财务报销")
        self.assertEqual(result.strategy, "keyword")
        self.assertEqual(result.standalone_query, "财务报销 票据要求")

    def test_empty_hint(self) -> None:
        result = rewrite_with_keyword("票据要求", "")
        self.assertEqual(result.standalone_query, "票据要求")

    def test_empty_query(self) -> None:
        result = rewrite_with_keyword("", "财务报销")
        self.assertEqual(result.standalone_query, "财务报销")


if __name__ == "__main__":
    unittest.main()
