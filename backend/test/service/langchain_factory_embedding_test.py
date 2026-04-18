from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from backend.service.common.langchain_factory import (
    build_embeddings_from_env,
    reset_embeddings_cache,
)


class LangChainFactoryEmbeddingTest(unittest.TestCase):
    def tearDown(self) -> None:
        reset_embeddings_cache()

    def test_build_embeddings_from_env_uses_ollama_only(self) -> None:
        with (
            patch.dict(
                os.environ,
                {
                    "OLLAMA_EMBED_BASE_URL": "http://127.0.0.1:11434",
                    "OLLAMA_EMBED_MODEL": "nomic-embed-text:latest",
                },
                clear=False,
            ),
            patch("service.common.langchain_factory._build_ollama_embeddings") as mock_ollama,
        ):
            fake_embeddings = object()
            mock_ollama.return_value = fake_embeddings
            embeddings, provider, model = build_embeddings_from_env()
            self.assertIs(embeddings, fake_embeddings)
            self.assertEqual(provider, "ollama")
            self.assertEqual(model, "nomic-embed-text:latest")
            mock_ollama.assert_called_once_with(
                "http://127.0.0.1:11434",
                "nomic-embed-text:latest",
            )

    def test_build_embeddings_from_env_requires_ollama_base_url(self) -> None:
        with patch.dict(
            os.environ,
            {"OLLAMA_EMBED_BASE_URL": "", "OLLAMA_EMBED_MODEL": "nomic-embed-text:latest"},
            clear=False,
        ):
            with self.assertRaises(RuntimeError) as ctx:
                build_embeddings_from_env()
            self.assertIn("OLLAMA_EMBED_BASE_URL", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()

