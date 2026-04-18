"""Tests for LangChain embeddings provider wrapper."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from backend.service.common.embedding_provider import get_embedding


class EmbeddingProviderTest(unittest.TestCase):
    def test_get_embedding_logs(self) -> None:
        class FakeEmbeddings:
            def embed_query(self, text: str):
                return [0.1, 0.2]

        with (
            patch("service.common.embedding_provider.build_embeddings_from_env") as mock_build,
            patch("service.common.embedding_provider.log_embedding_call") as mock_log,
        ):
            mock_build.return_value = (FakeEmbeddings(), "ollama", "nomic-embed-text:latest")
            vector = get_embedding("hello", session_id="sess-1")
            self.assertEqual(vector, [0.1, 0.2])
            mock_log.assert_called()


if __name__ == "__main__":
    unittest.main()
