"""
SupportPilot - Role-based tool filtering tests.

Tests for get_tools_for_role() which only handles support roles.
"""
import pytest
from src.tools import get_tools_for_role, ALL_TOOLS


SUPPORT_TOOL_NAMES = [
    "search_salesforce_cases",
    "get_case_details",
    "get_customer_context",
    "search_knowledge_base",
    "search_similar_tickets",
    "draft_case_reply",
    "create_case",
    "update_case",
    "escalate_case",
    "send_case_reply",
    "proactive_scan",
    "approve_fix",
]

READ_ONLY_TOOLS = SUPPORT_TOOL_NAMES[:5]
MUTATING_TOOLS = [
    "draft_case_reply",
    "create_case",
    "update_case",
    "escalate_case",
    "send_case_reply",
    "approve_fix",
]


class TestGetToolsForRole:
    """Test role-based tool filtering for support roles."""

    def test_support_agent_gets_all_but_approve_fix(self):
        """SUPPORT_AGENT can propose fixes but not execute approvals."""
        tools = get_tools_for_role("SUPPORT_AGENT")
        tool_names = [t.name for t in tools]

        assert len(tool_names) == len(SUPPORT_TOOL_NAMES) - 1
        assert "approve_fix" not in tool_names
        for name in SUPPORT_TOOL_NAMES[:-1]:
            assert name in tool_names, f"SUPPORT_AGENT should have {name}"

    def test_team_lead_gets_all_tools(self):
        """TEAM_LEAD gets the full support toolset, including approvals."""
        tools = get_tools_for_role("TEAM_LEAD")
        tool_names = [t.name for t in tools]

        assert len(tool_names) == len(SUPPORT_TOOL_NAMES)
        for name in SUPPORT_TOOL_NAMES:
            assert name in tool_names, f"TEAM_LEAD should have {name}"

    def test_support_ops_gets_read_only_plus_scan(self):
        """SUPPORT_OPS gets read-only tools plus proactive_scan, no mutations."""
        tools = get_tools_for_role("SUPPORT_OPS")
        tool_names = [t.name for t in tools]

        assert len(tool_names) == len(READ_ONLY_TOOLS) + 1
        for name in READ_ONLY_TOOLS:
            assert name in tool_names, f"SUPPORT_OPS should have {name}"
        assert "proactive_scan" in tool_names
        for name in MUTATING_TOOLS:
            assert name not in tool_names, f"SUPPORT_OPS should NOT have {name}"

    def test_admin_gets_all_support_tools(self):
        """ADMIN role gets the full support toolset."""
        tools = get_tools_for_role("ADMIN")
        tool_names = [t.name for t in tools]

        assert len(tool_names) == len(ALL_TOOLS)
        for name in SUPPORT_TOOL_NAMES:
            assert name in tool_names

    def test_unknown_role_gets_empty(self):
        """Unknown role should get empty tool list (security)."""
        assert get_tools_for_role("UNKNOWN") == []

    def test_case_insensitive_role(self):
        """Role matching should be case-insensitive."""
        names_upper = [t.name for t in get_tools_for_role("SUPPORT_AGENT")]
        names_lower = [t.name for t in get_tools_for_role("support_agent")]
        names_mixed = [t.name for t in get_tools_for_role("Support_Agent")]

        assert names_upper == names_lower
        assert names_lower == names_mixed

    def test_procurement_roles_return_empty(self):
        """Old procurement roles (EMPLOYEE, MANAGER, FINANCE) get no tools."""
        for role in ("EMPLOYEE", "MANAGER", "FINANCE"):
            assert get_tools_for_role(role) == [], f"{role} should get no tools"
