"""语义轨道存储相关单元测试（不依赖 Redis）。"""
from __future__ import annotations

import unittest

from backend.service.chat.store import semantic_store


class SemanticStoreTest(unittest.TestCase):
    def test_encode_decode_vector(self) -> None:
        # 验证 float32 二进制编解码一致性
        original = [0.1, -0.2, 3.5, 4.25]
        encoded = semantic_store.encode_vector(original)
        decoded = semantic_store.decode_vector(encoded)
        self.assertEqual(len(decoded), len(original))
        for a, b in zip(decoded, original):
            self.assertAlmostEqual(a, b, places=6)

    def test_apply_decay(self) -> None:
        # 验证语义衰减公式：current * 0.7 + last * 0.3
        current = [1.0, 1.0]
        last = [0.0, 2.0]
        result = semantic_store._apply_decay(current, last, (0.7, 0.3))
        self.assertEqual(len(result), 2)
        self.assertAlmostEqual(result[0], 0.7, places=6)
        self.assertAlmostEqual(result[1], 1.3, places=6)


if __name__ == "__main__":
    unittest.main()
