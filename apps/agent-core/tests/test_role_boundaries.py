"""
Role boundary tests.

Verifies hard security boundaries in the tool-access layer (get_tools_for_role)
rather than relying on non-deterministic LLM routing behavior.

These tests are NOT gated behind INTEGRATION_TEST — they test the
tool-filtering logic directly and do not require a real LLM.

Key boundaries verified:
  1. SUPPORT_AGENT cannot execute approved fixes (approve_fix not in role)
  2. SUPPORT_OPS is strictly read-only (no create/update tools)
  3. approve_fix is gated to TEAM_LEAD/ADMIN (Human-in-the-Loop)
  4. ADMIN has all tools
  5. Unknown roles get no tools
"""
import os
import pytest


class TestRoleBoundaries:
    """Hard security boundaries: roles must not access tools outside their scope."""

    # ── Boundary 1: SUPPORT_AGENT cannot approve fixes ──────

    def test_support_agent_cannot_approve_fix(self):
        """SUPPORT_AGENT must NOT have approve_fix in its tool list.
        approve_fix is gated to TEAM_LEAD/ADMIN (HITL)."""
        from src.tools import get_tools_for_role

        tools = get_tools_for_role("SUPPORT_AGENT")
        tool_names = [t.name for t in tools]

        assert "approve_fix" not in tool_names, (
            "approve_fix must NOT be in SUPPORT_AGENT's tool list. "
            f"Tools: {tool_names}"
        )

        from src.support import SUPPORT_TOOLS
        num_expected = len(SUPPORT_TOOLS) - 1  # all except approve_fix
        assert len(tools) == num_expected, (
            f"SUPPORT_AGENT should have {num_expected} tools, "
            f"got {len(tools)}"
        )

    # ── Boundary 2: SUPPORT_OPS is read-only ────────────────

    def test_support_ops_read_only_hard_boundary(self):
        """SUPPORT_OPS must only have read-only tools (first 5) plus proactive_scan."""
        from src.tools import get_tools_for_role

        tools = get_tools_for_role("SUPPORT_OPS")
        tool_names = [t.name for t in tools]

        for forbidden in ("create_case", "update_case", "draft_case_reply",
                          "escalate_case", "send_case_reply", "approve_fix"):
            assert forbidden not in tool_names, (
                f"'{forbidden}' must NOT be in SUPPORT_OPS's tool list. "
                f"Tools: {tool_names}"
            )

        for required in ("search_salesforce_cases", "get_case_details",
                          "get_customer_context", "search_knowledge_base",
                          "search_similar_tickets"):
            assert required in tool_names, (
                f"'{required}' must be in SUPPORT_OPS's tool list"
            )

        assert len(tools) == 6, (
            f"SUPPORT_OPS should have exactly 6 tools (5 read-only + scan), "
            f"got {len(tools)}"
        )

    # ── Boundary 3: approve_fix gated to TEAM_LEAD/ADMIN ────

    def test_approve_fix_gated_to_team_lead_and_admin(self):
        """approve_fix must only be available to TEAM_LEAD and ADMIN."""
        from src.tools import get_tools_for_role

        for role in ("SUPPORT_AGENT", "SUPPORT_OPS"):
            tools = get_tools_for_role(role)
            names = [t.name for t in tools]
            assert "approve_fix" not in names, (
                f"'{role}' must NOT have approve_fix"
            )

        for role in ("TEAM_LEAD", "ADMIN"):
            tools = get_tools_for_role(role)
            names = [t.name for t in tools]
            assert "approve_fix" in names, (
                f"'{role}' should have approve_fix"
            )

    # ── Role-tool mapping completeness ──────────────────────

    def test_all_support_roles_have_tools(self):
        from src.tools import get_tools_for_role

        for role in ("SUPPORT_AGENT", "TEAM_LEAD", "SUPPORT_OPS", "ADMIN"):
            tools = get_tools_for_role(role)
            assert len(tools) > 0, (
                f"Role '{role}' must have at least one tool"
            )

    def test_unknown_role_gets_no_tools(self):
        from src.tools import get_tools_for_role

        assert get_tools_for_role("BILLING") == []
        assert get_tools_for_role("random") == []
        assert get_tools_for_role("") == []
        assert get_tools_for_role(None) == []

    def test_role_tool_counts_match_support_tools(self):
        from src.tools import get_tools_for_role
        from src.support import SUPPORT_TOOLS

        n = len(SUPPORT_TOOLS)  # 12
        assert len(get_tools_for_role("SUPPORT_OPS")) == 6
        assert len(get_tools_for_role("SUPPORT_AGENT")) == n - 1  # all except approve_fix
        assert len(get_tools_for_role("TEAM_LEAD")) == n
        assert len(get_tools_for_role("ADMIN")) == n
