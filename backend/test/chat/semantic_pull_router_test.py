"""语义拉力路由单元测试。"""
from __future__ import annotations

import unittest

from backend.algorithm.semantic_pull_router import RouterConfig, SemanticPullRouter, VectorMatch


class SemanticPullRouterTest(unittest.TestCase):
    def test_inertia_threshold(self) -> None:
        # 惯性分值足够高时，应该走会话缓存
        router = SemanticPullRouter(RouterConfig(inertia_threshold=0.8, offset_threshold=0.9))
        decision = router.decide(
            session_id="s1",
            norm_input="hello",
            current_vector=[1.0, 0.0],
            session_vector=[1.0, 0.0],
            session_domain="finance",
            global_match=None,
        )
        self.assertEqual(decision.route_type, "SESSION_CACHE")
        self.assertEqual(decision.domain_id, "finance")

    def test_offset_threshold(self) -> None:
        # 全局偏移分值足够高时，应该走全局缓存
        router = SemanticPullRouter(RouterConfig(inertia_threshold=0.9, offset_threshold=0.8))
        decision = router.decide(
            session_id="s1",
            norm_input="weather",
            current_vector=[1.0, 0.0],
            session_vector=[0.0, 1.0],
            session_domain="finance",
            global_match=VectorMatch(score=0.95, domain_id="weather"),
        )
        self.assertEqual(decision.route_type, "GLOBAL_CACHE")
        self.assertEqual(decision.domain_id, "weather")


if __name__ == "__main__":
    unittest.main()
