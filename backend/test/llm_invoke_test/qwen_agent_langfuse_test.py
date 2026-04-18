from __future__ import annotations

import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.llm.qwen_agent import QwenOmniAgent


class _FakeOpenAIClient:
    instances: list["_FakeOpenAIClient"] = []

    def __init__(self, **kwargs) -> None:
        self.init_kwargs = kwargs
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
        _FakeOpenAIClient.instances.append(self)

    def _create(self, **kwargs):
        self.calls.append(dict(kwargs))
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
            usage={"total_tokens": 1},
        )


class QwenAgentLangfuseTest(unittest.TestCase):
    def setUp(self) -> None:
        _FakeOpenAIClient.instances.clear()

    def test_invoke_merges_langfuse_metadata(self) -> None:
        with (
            patch("llm.qwen_agent.get_openai_client_class", return_value=_FakeOpenAIClient),
            patch(
                "llm.qwen_agent.build_langfuse_kwargs",
                return_value={
                    "name": "Qwen-generation",
                    "metadata": {
                        "langfuse_session_id": "sess-123",
                        "session_id": "sess-123",
                        "langfuse_user_id": "19950617",
                        "user_id": "19950617",
                    },
                },
            ),
        ):
            agent = QwenOmniAgent(
                api_key="test-key",
                base_url="https://example.com/v1",
                modalities=["text"],
                stream=False,
                session_id="sess-123",
                user_id=19950617,
            )
            result = agent.invoke(
                user_prompt="你好",
                extra_params={"metadata": {"custom_key": "custom_value"}},
            )

        self.assertEqual(result["text"], "ok")
        self.assertEqual(len(_FakeOpenAIClient.instances), 1)
        call = _FakeOpenAIClient.instances[0].calls[0]
        self.assertEqual(call["name"], "Qwen-generation")
        self.assertEqual(call["metadata"]["langfuse_session_id"], "sess-123")
        self.assertEqual(call["metadata"]["langfuse_user_id"], "19950617")
        self.assertEqual(call["metadata"]["custom_key"], "custom_value")
        self.assertEqual(call["messages"][0]["role"], "user")
        self.assertEqual(call["messages"][0]["content"], "你好")


if __name__ == "__main__":
    unittest.main()
