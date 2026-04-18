"""MemoryService 分发层单测。"""
from __future__ import annotations

import unittest
from unittest.mock import patch

from backend.service.memory import (
    MemoryAddInput,
    MemoryConsolidateInput,
    MemorySearchInput,
    MemoryService,
)


class MemoryServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.svc = MemoryService()

    def test_add_dispatches_to_storage_services(self) -> None:
        with patch("service.memory.memory_service.append_history_message") as mock_redis, \
            patch("service.memory.memory_service.create_chat_message") as mock_mysql, \
            patch("service.memory.memory_service.upsert_user_memory_doc") as mock_vector:
            result = self.svc.add(
                MemoryAddInput(
                    session_id="s1",
                    user_id=7,
                    role="assistant",
                    content="hello",
                    domain_id="tech",
                    task_id="run-1",
                    vector=[0.1, 0.2],
                    write_redis_history=True,
                    write_mysql_message=True,
                    write_vector_memory=True,
                )
            )

        self.assertTrue(result.success)
        self.assertEqual(result.writes.get("redis_history"), 1)
        self.assertEqual(result.writes.get("mysql_chat_messages"), 1)
        self.assertEqual(result.writes.get("vector_user_memory"), 1)
        mock_redis.assert_called_once()
        mock_mysql.assert_called_once()
        mock_vector.assert_called_once()

    def test_search_aggregates_vector_mysql_mongo(self) -> None:
        fake_msg = type(
            "Msg",
            (),
            {
                "role": "user",
                "content": "calc",
                "task_id": "run-1",
                "extra_info": {},
                "created_at": None,
            },
        )()
        with patch(
            "service.memory.memory_service.search_domain_knowledge_docs",
            return_value=[{"score": 0.91, "payload": {"text": "domain-doc"}}],
        ), patch(
            "service.memory.memory_service.search_user_memory_docs",
            return_value=[{"score": 0.87, "payload": {"text": "memory-doc"}}],
        ), patch(
            "service.memory.memory_service.list_chat_messages_by_session",
            return_value=[fake_msg],
        ), patch(
            "service.memory.memory_service.get_latest_task_step_run_doc",
            return_value={"task_id": "run-1", "run_status": "paused", "base_goal": "g"},
        ), patch(
            "service.memory.memory_service.get_task_step_rows",
            return_value=[{"step_id": "s1", "objective": "do", "task_status": "done", "result_summary": "ok"}],
        ):
            result = self.svc.search(
                MemorySearchInput(
                    session_id="s1",
                    user_id=7,
                    domain_id="tech",
                    query_vector=[0.1, 0.2],
                    limit=10,
                )
            )

        self.assertEqual(len(result.errors), 0)
        sources = [item.source for item in result.items]
        self.assertIn("vector_domain_knowledge", sources)
        self.assertIn("vector_user_memory", sources)
        self.assertIn("mysql_session_message", sources)
        self.assertIn("mongo_task_step", sources)

    def test_consolidate_writes_vector_memory(self) -> None:
        with patch("service.memory.memory_service.upsert_user_memory_doc") as mock_upsert:
            result = self.svc.consolidate(
                MemoryConsolidateInput(
                    session_id="s1",
                    user_id=7,
                    domain_id="tech",
                    vector=[0.1, 0.2],
                    text="summary",
                    source_run_id="run-1",
                    write_vector_memory=True,
                )
            )

        self.assertTrue(result.success)
        self.assertEqual(result.writes.get("vector_user_memory"), 1)
        mock_upsert.assert_called_once()


if __name__ == "__main__":
    unittest.main()

