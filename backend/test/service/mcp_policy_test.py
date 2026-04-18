"""Tests for MCP policy layer."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from backend.service.common.mcp_policy import MCPToolPolicy, evaluate_mcp_tool_policy


class MCPPolicyTest(unittest.TestCase):
    def test_low_risk_allowed_by_default(self) -> None:
        decision = evaluate_mcp_tool_policy(
            MCPToolPolicy(server_id="s1", tool_name="t1", risk_level="low", hitl_required=False)
        )
        self.assertTrue(decision.allowed)
        self.assertFalse(decision.requires_human)

    def test_high_risk_denied_when_gate_enabled(self) -> None:
        with patch.dict("os.environ", {"MCP_HITL_GATE_ENABLED": "1"}, clear=False):
            decision = evaluate_mcp_tool_policy(
                MCPToolPolicy(server_id="s1", tool_name="t1", risk_level="high", hitl_required=False)
            )
        self.assertFalse(decision.allowed)
        self.assertTrue(decision.requires_human)
        self.assertEqual(decision.reason_code, "DENY_HITL_REQUIRED")

    def test_high_risk_allowed_when_approved(self) -> None:
        with patch.dict(
            "os.environ",
            {"MCP_HITL_GATE_ENABLED": "1", "MCP_HITL_APPROVED_TOOLS": "s1:t1"},
            clear=False,
        ):
            decision = evaluate_mcp_tool_policy(
                MCPToolPolicy(server_id="s1", tool_name="t1", risk_level="high", hitl_required=False)
            )
        self.assertTrue(decision.allowed)
        self.assertTrue(decision.requires_human)
        self.assertEqual(decision.reason_code, "ALLOW_BY_APPROVAL_LIST")


if __name__ == "__main__":
    unittest.main()

