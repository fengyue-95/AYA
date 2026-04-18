"""Tests for PromptTemplatesDAO."""
from __future__ import annotations

from backend.service.storage.mysql_dao.agent_domains_dao import AgentDomainsDAO
from backend.service.storage.mysql_dao.prompt_templates_dao import PromptTemplatesDAO
from test.mysql.mysql_test_base import MySQLDaoTestCase


class TestPromptTemplatesDAO(MySQLDaoTestCase):
    def setUp(self) -> None:
        self.session = self.Session()
        self.domain_dao = AgentDomainsDAO()
        self.template_dao = PromptTemplatesDAO()
        self.domain_dao.create(
            self.session,
            domain_id="finance",
            domain_name="Finance",
            description="Finance domain",
            routing_config={"collection": "finance"},
            default_prompt_version="v1.0.0",
            is_active=True,
            priority=1,
        )
        self.session.commit()

    def tearDown(self) -> None:
        self.session.rollback()
        self.session.close()

    def test_create_template(self) -> None:
        self.require_write()
        created = self.template_dao.create(
            self.session,
            domain_id="finance",
            version="v1.0.0",
            template_name="default",
            status="active",
            is_default=True,
            system_prompt="You are a finance assistant.",
            user_template="Question: {{input}}",
            tools=["calculator", "web.search"],
            mcp_servers=["notion"],
            config_json={"temperature": 0.2, "top_p": 0.9},
        )
        self.session.commit()

        self.assertIsNotNone(created.id)
        self.assertEqual(created.tools, ["calculator", "web.search"])
        self.assertEqual(created.mcp_servers, ["notion"])

    def test_read_template(self) -> None:
        self.require_write()
        self.template_dao.create(
            self.session,
            domain_id="finance",
            version="v1.0.0",
            template_name="default",
            status="active",
            is_default=True,
            system_prompt="You are a finance assistant.",
            user_template="Question: {{input}}",
            config_json={"temperature": 0.2, "top_p": 0.9},
        )
        self.session.commit()

        fetched = self.template_dao.get_by_domain_version(
            self.session, "finance", "v1.0.0"
        )
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.system_prompt, "You are a finance assistant.")
        self.assertEqual(fetched.template_name, "default")
        self.assertTrue(fetched.is_default)
        self.assertEqual(fetched.config_json["temperature"], 0.2)

    def test_update_template(self) -> None:
        self.require_write()
        self.template_dao.create(
            self.session,
            domain_id="finance",
            version="v1.0.0",
            template_name="default",
            status="active",
            is_default=True,
            system_prompt="You are a finance assistant.",
            user_template="Question: {{input}}",
            config_json={"temperature": 0.2, "top_p": 0.9},
        )
        self.session.commit()

        updated_count = self.template_dao.update_by_domain_version(
            self.session,
            "finance",
            "v1.0.0",
            system_prompt="You are a helpful finance assistant.",
            status="deprecated",
            is_default=False,
        )
        self.session.commit()
        self.assertEqual(updated_count, 1)

        fetched = self.template_dao.get_by_domain_version(
            self.session, "finance", "v1.0.0"
        )
        self.assertEqual(fetched.system_prompt, "You are a helpful finance assistant.")
        self.assertEqual(fetched.status, "deprecated")
        self.assertFalse(fetched.is_default)

    def test_delete_template(self) -> None:
        self.require_write()
        self.template_dao.create(
            self.session,
            domain_id="finance",
            version="v1.0.0",
            template_name="default",
            status="active",
            is_default=True,
            system_prompt="You are a finance assistant.",
            user_template="Question: {{input}}",
            config_json={"temperature": 0.2, "top_p": 0.9},
        )
        self.session.commit()

        deleted_count = self.template_dao.delete_by_domain_version(
            self.session, "finance", "v1.0.0"
        )
        self.session.commit()
        self.assertEqual(deleted_count, 1)
        self.assertIsNone(
            self.template_dao.get_by_domain_version(self.session, "finance", "v1.0.0")
        )

    def test_batch_query_templates(self) -> None:
        self.require_write()
        self.template_dao.create(
            self.session,
            domain_id="finance",
            version="v1.0.0",
            template_name="default",
            status="active",
            is_default=True,
            system_prompt="You are a finance assistant.",
            user_template="Question: {{input}}",
            config_json={"temperature": 0.2, "top_p": 0.9},
        )
        self.domain_dao.create(
            self.session,
            domain_id="it_support",
            domain_name="IT Support",
            description="IT domain",
            routing_config={"collection": "it_support"},
            default_prompt_version="v1.0.0",
            is_active=True,
            priority=2,
        )
        self.template_dao.create(
            self.session,
            domain_id="it_support",
            version="v1.0.0",
            template_name="default",
            status="active",
            is_default=True,
            system_prompt="You are an IT assistant.",
            user_template="Help: {{input}}",
            config_json=None,
        )
        self.session.commit()

        batch = self.template_dao.list_by_domain_ids(
            self.session, ["finance", "it_support"]
        )
        self.assertEqual({item.domain_id for item in batch}, {"finance", "it_support"})
