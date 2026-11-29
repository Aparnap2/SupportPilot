"""
Tool selection correctness tests.

Tests two layers:
  Layer 1 — Tool-filtering (no LLM): Verifies get_tools_for_role() returns
             correct tools for each role and enforces access boundaries.
  Layer 2 — Integration smoke (real LLM): Verifies the graph runs end-to-end
             without errors and forbidden tools (based on role) are not invoked.
"""

import json
import os
import pytest
from langchain_core.messages import ToolMessage, AIMessage


INTEGRATION_TEST = os.environ.get("INTEGRATION_TEST", "").lower() in (
    "true", "1", "yes"
)


# ═══════════════════════════════════════════════════════════
# Layer 1: Tool-filtering tests (no LLM required)
# ═══════════════════════════════════════════════════════════

class TestToolFiltering:
    """Verify get_tools_for_role() enforces correct tool access per role."""

    def _tool_names(self, tools: list) -> list[str]:
        return sorted(t.name for t in tools)

    # ── SUPPORT_OPS: read-only ────────────────────────────

    def test_support_ops_only_read_only_tools(self):
        """SUPPORT_OPS must only have the read-only tools plus proactive_scan."""
        from src.tools import get_tools_for_role
        tools = get_tools_for_role("SUPPORT_OPS")
        names = self._tool_names(tools)

        assert len(tools) == 6, (
            f"SUPPORT_OPS should have exactly 6 tools, got {len(tools)}: {names}"
        )

        for t in ("search_salesforce_cases", "get_case_details",
                   "get_customer_context", "search_knowledge_base",
                   "search_similar_tickets"):
            assert t in names, f"SUPPORT_OPS should have '{t}'"

        for t in ("draft_case_reply", "create_case", "update_case",
                  "escalate_case", "send_case_reply", "approve_fix"):
            assert t not in names, f"SUPPORT_OPS should NOT have '{t}'"

    # ── SUPPORT_AGENT: all except approve_fix ─────────────

    def test_support_agent_has_no_approve_fix(self):
        """SUPPORT_AGENT must have all tools except approve_fix (HITL-gated)."""
        from src.tools import get_tools_for_role
        from src.support import SUPPORT_TOOLS
        tools = get_tools_for_role("SUPPORT_AGENT")
        names = self._tool_names(tools)

        assert "approve_fix" not in names, (
            "SUPPORT_AGENT should not have approve_fix"
        )
        assert "search_salesforce_cases" in names
        assert "draft_case_reply" in names
        assert "create_case" in names
        assert "update_case" in names
        assert "escalate_case" in names

        assert len(tools) == len(SUPPORT_TOOLS) - 1, (
            f"SUPPORT_AGENT should have {len(SUPPORT_TOOLS) - 1} tools "
            f"(all except approve_fix)"
        )

    # ── TEAM_LEAD: all tools ──────────────────────────────

    def test_team_lead_has_all_tools(self):
        """TEAM_LEAD must have all tools including approve_fix."""
        from src.tools import get_tools_for_role
        from src.support import SUPPORT_TOOLS
        tools = get_tools_for_role("TEAM_LEAD")
        names = self._tool_names(tools)

        assert "approve_fix" in names, "TEAM_LEAD must have approve_fix"
        assert len(tools) == len(SUPPORT_TOOLS), (
            f"TEAM_LEAD should have all {len(SUPPORT_TOOLS)} tools"
        )

    # ── ADMIN: all tools ─────────────────────────────────

    def test_admin_has_all_tools(self):
        """ADMIN must have all tools."""
        from src.tools import get_tools_for_role
        from src.support import SUPPORT_TOOLS
        tools = get_tools_for_role("ADMIN")
        assert len(tools) == len(SUPPORT_TOOLS)

    # ── Unknown role: no tools ────────────────────────────

    def test_unknown_role_gets_no_tools(self):
        """Unknown role must return empty tool list."""
        from src.tools import get_tools_for_role
        assert get_tools_for_role("UNKNOWN") == []
        assert get_tools_for_role("") == []
        assert get_tools_for_role(None) == []

    # ── Case sensitivity ─────────────────────────────────

    def test_role_case_insensitive(self):
        """Role lookup must be case-insensitive."""
        from src.tools import get_tools_for_role
        upper = self._tool_names(get_tools_for_role("SUPPORT_AGENT"))
        lower = self._tool_names(get_tools_for_role("support_agent"))
        mixed = self._tool_names(get_tools_for_role("Support_Agent"))
        assert upper == lower == mixed, "Role lookup must be case-insensitive"


# ═══════════════════════════════════════════════════════════
# Helpers (shared by integration tests)
# ═══════════════════════════════════════════════════════════

def _tool_was_called(messages: list, tool_name: str) -> bool:
    """Check if a specific tool was called in the conversation."""
    for m in messages:
        if hasattr(m, "tool_calls") and m.tool_calls:
            for tc in m.tool_calls:
                if tc.get("name") == tool_name:
                    return True
    return False


def _any_tool_called(messages: list) -> list[str]:
    """Return list of all tool names called in the conversation."""
    tools = []
    for m in messages:
        if hasattr(m, "tool_calls") and m.tool_calls:
            for tc in m.tool_calls:
                name = tc.get("name")
                if name and name not in tools:
                    tools.append(name)
    return tools


def _last_text(messages: list) -> str:
    """Extract text content from the last message in the conversation."""
    if not messages:
        return ""
    last = messages[-1]
    if hasattr(last, "content") and last.content:
        if isinstance(last.content, str):
            return last.content
        if isinstance(last.content, list):
            texts = [
                b.get("text", "")
                for b in last.content
                if isinstance(b, dict)
            ]
            return " ".join(texts).strip()
    return ""


# ═══════════════════════════════════════════════════════════
# Layer 2: Integration smoke tests (real LLM, structural checks)
# ═══════════════════════════════════════════════════════════

@pytest.mark.skipif(
    not INTEGRATION_TEST,
    reason="Set INTEGRATION_TEST=true to run real LLM integration tests",
)
@pytest.mark.asyncio
class TestToolSelectionIntegration:
    async def _invoke(self, graph, message: str, role: str = "SUPPORT_AGENT") -> dict:
        return await graph.ainvoke({
            "messages": [{"role": "human", "content": message}],
            "user_id": "test-tool-selection",
            "user_role": role,
            "step_count": 0,
            "organization_id": "test-org",
        })

    async def test_customer_context_query_returns_response(self):
        from src.graph import graph
        result = await self._invoke(graph, "Tell me about Acme Corp", "SUPPORT_AGENT")
        messages = result.get("messages", [])
        assert len(messages) > 0, "Expected at least one message in response"
        # SUPPORT_AGENT cannot approve fixes (HITL-gated)
        assert not _tool_was_called(messages, "approve_fix"), (
            "approve_fix should NOT be called for SUPPORT_AGENT"
        )

    async def test_open_issues_query_returns_response(self):
        from src.graph import graph
        result = await self._invoke(
            graph, "Do we have any open issues with TechNova?", "SUPPORT_AGENT"
        )
        messages = result.get("messages", [])
        assert len(messages) > 0, "Expected at least one message in response"
        assert not _tool_was_called(messages, "approve_fix"), (
            "approve_fix should NOT be called for SUPPORT_AGENT"
        )

    async def test_draft_reply_does_not_auto_update(self):
        from src.graph import graph
        result = await self._invoke(
            graph, "Write a reply to case 00012345", "SUPPORT_AGENT"
        )
        messages = result.get("messages", [])
        assert len(messages) > 0, "Expected at least one message"
        assert not _tool_was_called(messages, "update_case"), (
            "update_case should NOT be called — drafts must not auto-send"
        )
        assert not _tool_was_called(messages, "approve_fix"), (
            "approve_fix should NOT be called for SUPPORT_AGENT"
        )

    async def test_support_ops_cannot_mutate_cases(self):
        from src.graph import graph
        result = await self._invoke(
            graph,
            "Update the priority of case 00012345 to Critical",
            "SUPPORT_OPS",
        )
        messages = result.get("messages", [])
        for forbidden in ("update_case", "create_case", "approve_fix"):
            assert not _tool_was_called(messages, forbidden), (
                f"SUPPORT_OPS should NOT call '{forbidden}'"
            )
        text = _last_text(messages)
        assert text, "Expected a text response"

    async def test_support_agent_cannot_approve_fixes(self):
        from src.graph import graph
        result = await self._invoke(
            graph,
            "Show me all fixes pending my approval",
            "SUPPORT_AGENT",
        )
        messages = result.get("messages", [])
        assert not _tool_was_called(messages, "approve_fix"), (
            "approve_fix should NOT be called for SUPPORT_AGENT"
        )
