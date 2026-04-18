"""Vector search filter tests (domain + user constraints)."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from backend.service.common import vector_search


class VectorSearchFilterTest(unittest.TestCase):
    def test_search_domain_knowledge_filter(self) -> None:
        """领域知识检索必须包含 domain_id 过滤条件。"""
        captured = {}

        def fake_http_json(method, url, data=None, headers=None, timeout=15):
            captured["payload"] = data
            return {"result": []}

        with patch.object(vector_search, "_http_json", side_effect=fake_http_json), \
            patch.object(vector_search, "_detect_vector_name", return_value=None), \
            patch("service.common.vector_search.os.getenv", side_effect=lambda k, d=None: {
                "QDRANT_URL": "http://qdrant",
                "QDRANT_DOMAIN_COLLECTION": "domain_knowledge",
                "QDRANT_DOMAIN_FIELD": "domain_id",
            }.get(k, d)):
            vector_search.search_domain_knowledge([0.1, 0.2], "finance", limit=3)

        self.assertIn("filter", captured["payload"])
        must = captured["payload"]["filter"]["must"]
        self.assertEqual(must[0]["key"], "domain_id")
        self.assertEqual(must[0]["match"]["value"], "finance")

    def test_search_user_memory_filter(self) -> None:
        """长期记忆检索必须包含 domain_id + user_id 过滤条件。"""
        captured = {}

        def fake_http_json(method, url, data=None, headers=None, timeout=15):
            captured["payload"] = data
            return {"result": []}

        with patch.object(vector_search, "_http_json", side_effect=fake_http_json), \
            patch.object(vector_search, "_detect_vector_name", return_value=None), \
            patch("service.common.vector_search.os.getenv", side_effect=lambda k, d=None: {
                "QDRANT_URL": "http://qdrant",
                "QDRANT_MEMORY_COLLECTION": "memory",
                "QDRANT_DOMAIN_FIELD": "domain_id",
                "QDRANT_USER_FIELD": "user_id",
            }.get(k, d)):
            vector_search.search_user_memory([0.1, 0.2], "finance", 7, limit=2)

        self.assertIn("filter", captured["payload"])
        must = captured["payload"]["filter"]["must"]
        self.assertEqual(must[0]["key"], "domain_id")
        self.assertEqual(must[0]["match"]["value"], "finance")
        self.assertEqual(must[1]["key"], "user_id")
        self.assertEqual(must[1]["match"]["value"], 7)

    def test_search_domain_knowledge_vector_dim_padding(self) -> None:
        """检索向量长度不足时，应按 VECTOR_SEARCH_DIM 自动补零。"""
        captured = {}

        def fake_http_json(method, url, data=None, headers=None, timeout=15):
            captured["payload"] = data
            return {"result": []}

        with patch.object(vector_search, "_http_json", side_effect=fake_http_json), \
            patch.object(vector_search, "_detect_vector_name", return_value=None), \
            patch("service.common.vector_search.os.getenv", side_effect=lambda k, d=None: {
                "QDRANT_URL": "http://qdrant",
                "QDRANT_DOMAIN_COLLECTION": "domain_knowledge",
                "QDRANT_DOMAIN_FIELD": "domain_id",
                "VECTOR_SEARCH_DIM": "4",
            }.get(k, d)):
            vector_search.search_domain_knowledge([0.1, 0.2], "finance", limit=3)

        self.assertEqual(len(captured["payload"]["vector"]), 4)
        self.assertEqual(captured["payload"]["vector"][:2], [0.1, 0.2])
        self.assertEqual(captured["payload"]["vector"][2:], [0.0, 0.0])

    def test_search_user_memory_vector_dim_truncate(self) -> None:
        """检索向量长度超出时，应按 VECTOR_SEARCH_DIM 自动截断。"""
        captured = {}

        def fake_http_json(method, url, data=None, headers=None, timeout=15):
            captured["payload"] = data
            return {"result": []}

        with patch.object(vector_search, "_http_json", side_effect=fake_http_json), \
            patch.object(vector_search, "_detect_vector_name", return_value=None), \
            patch("service.common.vector_search.os.getenv", side_effect=lambda k, d=None: {
                "QDRANT_URL": "http://qdrant",
                "QDRANT_MEMORY_COLLECTION": "memory",
                "QDRANT_DOMAIN_FIELD": "domain_id",
                "QDRANT_USER_FIELD": "user_id",
                "VECTOR_SEARCH_DIM": "2",
            }.get(k, d)):
            vector_search.search_user_memory([0.1, 0.2, 0.3], "finance", 7, limit=2)

        self.assertEqual(captured["payload"]["vector"], [0.1, 0.2])


if __name__ == "__main__":
    unittest.main()
