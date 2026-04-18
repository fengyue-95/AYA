"""Tests for AgentDomainsDAO."""
from __future__ import annotations

from backend.service.storage.mysql_dao.agent_domains_dao import AgentDomainsDAO
from test.mysql.mysql_test_base import MySQLDaoTestCase


class TestAgentDomainsDAO(MySQLDaoTestCase):
    def setUp(self) -> None:
        self.session = self.Session()
        self.dao = AgentDomainsDAO()

    def tearDown(self) -> None:
        self.session.rollback()
        self.session.close()

    def test_create_domain(self) -> None:
        self.require_write()
        created = self.dao.create(
            self.session,
            domain_id="finance",
            domain_name="Finance",
            description="Finance domain",
            routing_config={"collection": "finance"},
            default_prompt_version="v1.0.0",
            is_active=True,
            priority=10,
        )
        self.session.commit()

        self.assertIsNotNone(created.id)

    def test_read_domain(self) -> None:
        self.require_write()
        self.dao.create(
            self.session,
            domain_id="finance",
            domain_name="Finance",
            description="Finance domain",
            routing_config={"collection": "finance"},
            default_prompt_version="v1.0.0",
            is_active=True,
            priority=10,
        )
        self.session.commit()

        fetched = self.dao.get_by_domain_id(self.session, "finance")
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.domain_name, "Finance")
        self.assertEqual(fetched.default_prompt_version, "v1.0.0")
        self.assertEqual(fetched.routing_config["collection"], "finance")

    def test_update_domain(self) -> None:
        self.require_write()
        self.dao.create(
            self.session,
            domain_id="finance",
            domain_name="Finance",
            description=None,
            routing_config=None,
            default_prompt_version=None,
            is_active=True,
            priority=10,
        )
        self.session.commit()

        updated_count = self.dao.update_by_domain_id(
            self.session,
            "finance",
            domain_name="FinOps",
            priority=5,
            default_prompt_version="v2.0.0",
        )
        self.session.commit()
        self.assertEqual(updated_count, 1)

        fetched = self.dao.get_by_domain_id(self.session, "finance")
        self.assertEqual(fetched.domain_name, "FinOps")
        self.assertEqual(fetched.priority, 5)
        self.assertEqual(fetched.default_prompt_version, "v2.0.0")

    def test_update_domain_description(self) -> None:
        self.require_write()
        self.dao.create(
            self.session,
            domain_id="finance",
            domain_name="Finance",
            description="Old description",
            routing_config=None,
            default_prompt_version="v1.0.0",
            is_active=True,
            priority=1,
        )
        self.session.commit()

        updated_count = self.dao.update_by_domain_id(
            self.session,
            "finance",
            description="New description for finance domain",
        )
        self.session.commit()
        self.assertEqual(updated_count, 1)

        fetched = self.dao.get_by_domain_id(self.session, "finance")
        self.assertEqual(fetched.description, "New description for finance domain")

    def test_delete_domain(self) -> None:
        self.require_write()
        self.dao.create(
            self.session,
            domain_id="finance",
            domain_name="Finance",
            description=None,
            routing_config=None,
            default_prompt_version=None,
            is_active=True,
            priority=10,
        )
        self.session.commit()

        deleted_count = self.dao.delete_by_domain_id(self.session, "finance")
        self.session.commit()
        self.assertEqual(deleted_count, 1)
        self.assertIsNone(self.dao.get_by_domain_id(self.session, "finance"))

    def test_batch_query_domains(self) -> None:
        self.require_write()
        self.dao.create(
            self.session,
            domain_id="finance",
            domain_name="Finance",
            description="Finance domain",
            routing_config={"collection": "finance"},
            default_prompt_version="v1.0.0",
            is_active=True,
            priority=10,
        )
        self.dao.create(
            self.session,
            domain_id="it_support",
            domain_name="IT Support",
            description="IT domain",
            routing_config={"collection": "it_support"},
            default_prompt_version="v1.0.0",
            is_active=False,
            priority=1,
        )
        self.session.commit()

        batch = self.dao.list_by_domain_ids(self.session, ["finance", "it_support"])
        self.assertEqual({item.domain_id for item in batch}, {"finance", "it_support"})
