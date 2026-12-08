"""Fix 3 final: approval provenance on the ACTUAL approve_fix runtime path.

These tests exercise approve_fix + check_approval + approval_gate +
execute_fix_node, not just ApprovalBinding.is_valid.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from src.support.tenant_context import set_current_org_id, reset_current_org_id


@pytest.fixture(autouse=True)
def _org():
    tok = set_current_org_id("org-A")
    yield
    reset_current_org_id(tok)


def _run(coro):
    return json.loads(asyncio.run(coro))


ACTIONS = [{"step": 1, "action": "update_case", "tool": "update_case",
            "params": {"case_id": "t-1", "fields": {"status": "Closed"}}, "description": "x"}]


class TestApproveFixDoesNotExecute:
    def test_approve_fix_without_human_approval_no_side_effect(self):
        """LLM calls approve_fix directly -> NO side effect, only a proposal."""
        from src.support.tools import approve_fix
        result = _run(approve_fix.coroutine(case_id="t-1", actions=ACTIONS))
        assert result.get("status") == "approval_required"
        assert result.get("requiresApproval") is True
        assert result.get("pending_fix_actions"), result
        # It must NOT contain execution results.
        assert "actionsTaken" not in result
        assert "allSucceeded" not in result

    def test_approve_fix_is_not_a_dispatcher(self):
        from src.support.tools import approve_fix
        # Even with a perfectly-formed actions list, no executor is invoked.
        result = _run(approve_fix.coroutine(case_id="t-1", actions=ACTIONS))
        assert "actionsTaken" not in result


class TestSingleDispatchPath:
    def test_approve_fix_populates_pending_then_gate_builds_binding(self):
        from langchain_core.messages import AIMessage, ToolMessage
        from src.support.tools import approve_fix
        from src.graph import check_approval_node, approval_gate_node

        # 1. LLM calls approve_fix -> proposal (no execution)
        tool_result = _run(approve_fix.coroutine(case_id="t-1", actions=ACTIONS))

        # 2. check_approval picks it up
        state = {
            "messages": [
                AIMessage(content="", tool_calls=[{"name": "approve_fix", "args": {"case_id": "t-1", "actions": ACTIONS}, "id": "c1"}]),
                ToolMessage(content=json.dumps(tool_result), name="approve_fix", tool_call_id="c1"),
            ],
            "user_id": "agent-1",
            "user_role": "TEAM_LEAD",
            "organization_id": "org-A",
            "step_count": 0,
        }
        ca = check_approval_node(state)
        assert ca.get("requires_approval") is True
        assert ca.get("pending_fix_actions")

        # 3. approval_gate: simulate a verified human approval via resume.
        state2 = {**state, **ca}
        import src.graph as g
        original_interrupt = g.interrupt
        g.interrupt = lambda payload: {"decision": "APPROVED", "approver_id": "human-1", "comments": ""}
        try:
            out = approval_gate_node(state2)
        finally:
            g.interrupt = original_interrupt

        bindings = out.get("approval_bindings") or []
        assert bindings, out
        # binding tied to verified approver, exact action, org
        b = bindings[0]
        assert b["actor_id"] == "human-1"
        assert b["organization_id"] == "org-A"
        assert b["action"] == "update_case"
        assert b["resource_id"] == "t-1"
        assert b["arguments_hash"]

    def test_rejected_decision_builds_no_binding(self):
        from src.graph import approval_gate_node
        import src.graph as g
        state = {
            "messages": [], "user_id": "agent-1", "user_role": "TEAM_LEAD",
            "organization_id": "org-A", "step_count": 0,
            "pending_fix_actions": list(ACTIONS), "pending_fix_case_id": "t-1",
        }
        original = g.interrupt
        g.interrupt = lambda p: {"decision": "REJECTED", "approver_id": "human-1"}
        try:
            out = approval_gate_node(state)
        finally:
            g.interrupt = original
        assert not out.get("approval_bindings")


class TestExecuteFixRequiresBinding:
    def _state(self, actions, bindings):
        return {
            "messages": [], "user_id": "agent-1", "user_role": "TEAM_LEAD",
            "organization_id": "org-A", "step_count": 0,
            "pending_fix_actions": actions, "pending_fix_case_id": "t-1",
            "approval_bindings": bindings,
        }

    def test_missing_binding_blocked(self):
        from src.graph import execute_fix_node
        actions = [{"action": "update_case", "params": {"case_id": "t-1", "fields": {"status": "Closed"}}}]
        result = asyncio.run(execute_fix_node(self._state(actions, [])))
        assert "approval_binding_missing" in json.dumps(str(result))

    def test_modified_arguments_blocked(self):
        from src.graph import execute_fix_node
        from src.support.approval import create_binding
        b = create_binding(actor_id="human-1", organization_id="org-A", action="update_case",
                           resource_id="t-1", params={"case_id": "t-1", "fields": {"status": "Closed"}}).__dict__
        # model mutates args after approval
        actions = [{"action": "update_case", "params": {"case_id": "t-1", "fields": {"status": "Open"}}}]
        result = asyncio.run(execute_fix_node(self._state(actions, [b])))
        assert "approval_binding_invalid" in json.dumps(str(result)) or "blocked" in json.dumps(str(result)).lower()

    def test_resource_mismatch_blocked(self):
        from src.graph import execute_fix_node
        from src.support.approval import create_binding
        b = create_binding(actor_id="human-1", organization_id="org-A", action="update_case",
                           resource_id="t-1", params={"case_id": "t-1", "fields": {"status": "Closed"}}).__dict__
        actions = [{"action": "update_case", "params": {"case_id": "t-2", "fields": {"status": "Closed"}}}]
        result = asyncio.run(execute_fix_node(self._state(actions, [b])))
        s = json.dumps(str(result))
        assert "approval_binding_missing" in s or "approval_binding_invalid" in s or "blocked" in s.lower()

    def test_expired_binding_blocked(self):
        from src.graph import execute_fix_node
        from src.support.approval import create_binding
        b = create_binding(actor_id="human-1", organization_id="org-A", action="update_case",
                           resource_id="t-1", params={"case_id": "t-1", "fields": {"status": "Closed"}}, ttl=-1).__dict__
        actions = [{"action": "update_case", "params": {"case_id": "t-1", "fields": {"status": "Closed"}}}]
        result = asyncio.run(execute_fix_node(self._state(actions, [b])))
        assert "approval_binding_invalid" in json.dumps(str(result)) or "blocked" in json.dumps(str(result)).lower()

    def test_already_consumed_blocked(self):
        from src.graph import execute_fix_node
        from src.support.approval import create_binding
        b = create_binding(actor_id="human-1", organization_id="org-A", action="update_case",
                           resource_id="t-1", params={"case_id": "t-1", "fields": {"status": "Closed"}}).__dict__
        b["consumed"] = True
        actions = [{"action": "update_case", "params": {"case_id": "t-1", "fields": {"status": "Closed"}}}]
        result = asyncio.run(execute_fix_node(self._state(actions, [b])))
        s = json.dumps(str(result))
        assert "approval_binding_invalid" in s or "approval_already_consumed" in s or "blocked" in s.lower()


class TestApproverAuthorityOnResume:
    """Unauthorized or revoked approver -> no side effect on /resume."""

    def _make_client(self):
        from httpx import AsyncClient, ASGITransport
        from main import app
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

    async def _resume(self, monkeypatch, *, role, org_role, membership_active, decision="APPROVED"):
        import os, time
        from jose import jwt

        secret = os.environ["AGENT_CORE_SECRET"]
        now = int(time.time())
        token = jwt.encode({
            "userId": "approver-1", "role": role, "organizationId": "org-A",
            "orgRole": org_role, "iss": "supportpilot-web",
            "aud": "supportpilot-agent-core", "iat": now, "exp": now + 600,
        }, secret, algorithm="HS256")

        import db.client
        async def fake_owner(thread_id):
            return {"user_id": "approver-1", "organization_id": "org-A"}
        monkeypatch.setattr(db.client, "get_agent_run_owner", fake_owner)

        import src.security.membership as mem
        async def fake_active(u, o):
            return membership_active
        monkeypatch.setattr(mem, "is_membership_active", fake_active)

        invoked = {"called": False}
        async def fake_invoke(*a, **k):
            invoked["called"] = True
            return {"messages": []}

        class _Task:
            interrupts = (object(),)

        class _State:
            tasks = (_Task(),)

        class _FakeGraph:
            async def aget_state(self, *a, **k):
                return _State()

            async def ainvoke(self, *a, **k):
                return await fake_invoke(*a, **k)

        import main as main_module
        monkeypatch.setattr(main_module, "graph", _FakeGraph(), raising=False)

        async with self._make_client() as c:
            resp = await c.post(
                "/resume",
                json={"thread_id": "t1", "decision": decision},
                headers={"Authorization": f"Bearer {token}"},
            )
        return resp, invoked

    def test_unauthorized_approver_blocked(self, monkeypatch):
        resp, invoked = asyncio.run(self._resume(monkeypatch, role="SUPPORT_AGENT", org_role="SUPPORT_AGENT", membership_active=True))
        assert resp.status_code == 403, resp.text
        assert invoked["called"] is False

    def test_revoked_approver_blocked(self, monkeypatch):
        resp, invoked = asyncio.run(self._resume(monkeypatch, role="TEAM_LEAD", org_role="TEAM_LEAD", membership_active=False))
        assert resp.status_code == 403, resp.text
        assert invoked["called"] is False

    def test_admin_approver_allowed(self, monkeypatch):
        resp, invoked = asyncio.run(self._resume(monkeypatch, role="ADMIN", org_role="ADMIN", membership_active=True))
        assert resp.status_code == 200, resp.text
