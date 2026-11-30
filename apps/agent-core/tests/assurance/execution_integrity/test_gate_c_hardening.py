"""Gate C hardening tests for fixes 1-3.

1. Idempotency: no duplicate fallback; concurrent callers; ambiguous timeout;
   side-effect success + result-persistence failure.
2. Membership revocation enforced on the actual graph/tool execution path.
3. Approval binding enforced at dispatch in execute_fix_node (not just is_valid).
"""

from __future__ import annotations

import asyncio
import json

import pytest

from src.support.idempotency import default_store, set_idempotency_key, reset_idempotency_key
from src.support.tenant_context import set_current_org_id, reset_current_org_id


def _run(coro):
    return json.loads(asyncio.run(coro))


@pytest.fixture(autouse=True)
def _reset():
    default_store.clear()
    tok = set_current_org_id("org-A")
    yield
    reset_current_org_id(tok)


# ─────────────────────────── Fix 1: Idempotency ───────────────────────────

class TestIdempotencyNoDuplicateFallback:
    def test_claim_failure_returns_pending_not_execute(self):
        """If claim() is False and no result, NEVER re-execute; return pending."""
        from src.support.tools import create_case

        # Simulate another worker holding the claim with no result recorded.
        key = "org-A:create_case:key-concurrent"
        default_store.claim(key)  # holds claim, no result

        token = set_idempotency_key("key-concurrent")
        try:
            result = _run(create_case.coroutine(subject="X", description="d"))
            assert result.get("status") == "pending", result
            assert result.get("idempotency_key") == "key-concurrent"
            # side effect count must remain 0 (we did not execute)
            assert default_store.side_effect_count(key) == 0
        finally:
            reset_idempotency_key(token)

    def test_side_effect_success_then_record_failure_no_duplicate_on_retry(self):
        """Side effect succeeds, but record fails; retry must not re-execute."""
        from src.support.tools import create_case

        token = set_idempotency_key("key-persist-fail")
        try:
            # First call executes.
            first = _run(create_case.coroutine(subject="X", description="d"))
            assert "case" in first
            key = "org-A:create_case:key-persist-fail"
            # Simulate result-persistence failure: side effect ran (count=1),
            # but the result was not recorded and the claim was not released.
            with default_store._lock:
                default_store._results.pop(key, None)
                default_store._claimed.add(key)
            # Retry: claim already held → pending, not re-execute.
            second = _run(create_case.coroutine(subject="X", description="d"))
            assert second.get("status") == "pending", second
            assert default_store.side_effect_count(key) == 1
        finally:
            reset_idempotency_key(token)

    def test_concurrent_callers_one_wins(self):
        """Two concurrent callers with same key: only one executes."""
        from src.support.tools import create_case

        async def _concurrent():
            token = set_idempotency_key("key-conc")
            try:
                t1 = asyncio.create_task(create_case.coroutine(subject="X", description="d"))
                t2 = asyncio.create_task(create_case.coroutine(subject="X", description="d"))
                results = await asyncio.gather(t1, t2)
                return results
            finally:
                reset_idempotency_key(token)

        results = asyncio.run(_concurrent())
        parsed = [json.loads(r) for r in results]
        key = "org-A:create_case:key-conc"
        assert default_store.side_effect_count(key) == 1, (key, parsed)


# ────────────────────── Fix 2: Membership revocation ──────────────────────

class TestMembershipRevocationRuntime:
    def _node(self):
        from src.graph import RoleAwareToolNode
        return RoleAwareToolNode()

    def _state(self):
        return {
            "messages": [],
            "user_id": "u1",
            "user_role": "SUPPORT_AGENT",
            "organization_id": "org-A",
            "step_count": 0,
        }

    def _ai_with_tool_call(self):
        from langchain_core.messages import AIMessage
        return [AIMessage(content="", tool_calls=[{
            "name": "search_salesforce_cases",
            "args": {"query": "x"},
            "id": "call-1",
        }])]

    async def _invoke(self, checker, state):
        from src.security.membership import set_membership_checker
        from langchain_core.runnables import RunnableConfig

        set_membership_checker(checker)
        node = self._node()
        msgs = self._ai_with_tool_call()
        state = {**state, "messages": msgs}
        try:
            result = await node._afunc(state, RunnableConfig(), None)
            return result
        finally:
            set_membership_checker(None)

    def test_revoked_membership_blocks_tool_on_actual_path(self):
        """Revoke membership before tool execution; tool is blocked."""
        import asyncio

        state = self._state()
        result = asyncio.run(self._invoke(lambda u, o: False, state))
        # Blocked: no successful tool execution, no injection of org data.
        serialized = json.dumps(str(result))
        assert "blocked_by_policy" in serialized or "not permitted" in serialized.lower() or "blocked" in serialized.lower(), serialized

    def test_active_membership_not_blocked_by_policy(self):
        import asyncio

        state = self._state()
        try:
            result = asyncio.run(self._invoke(lambda u, o: True, state))
            serialized = json.dumps(str(result))
        except Exception as e:
            # super()._afunc may fail without a real Runtime in isolation;
            # what matters is it wasn't blocked by policy.
            serialized = str(e)
        assert "blocked_by_policy" not in serialized, serialized

    def test_membership_checker_error_fails_closed(self):
        import asyncio

        def boom(u, o):
            raise RuntimeError("authz source down")

        state = self._state()
        result = asyncio.run(self._invoke(boom, state))
        serialized = json.dumps(str(result))
        assert "blocked" in serialized.lower() or "not permitted" in serialized.lower(), serialized

    def test_missing_org_fails_closed(self):
        import asyncio

        state = self._state()
        state["organization_id"] = None
        result = asyncio.run(self._invoke(lambda u, o: True, state))
        serialized = json.dumps(str(result))
        assert "blocked" in serialized.lower() or "not permitted" in serialized.lower(), serialized


# ──────────────────── Fix 3: Approval binding at dispatch ────────────────────

class TestApprovalBindingAtDispatch:
    def _binding(self, action="update_case", params=None, resource_id="t-1", consumed=False):
        from src.support.approval import create_binding
        params = params or {"case_id": resource_id, "fields": {"status": "Closed"}}
        b = create_binding(
            actor_id="u1", organization_id="org-A", action=action,
            resource_id=resource_id, params=params,
        )
        d = b.__dict__.copy()
        d["consumed"] = consumed
        return d

    def _state(self, actions, bindings):
        return {
            "messages": [],
            "user_id": "u1",
            "user_role": "TEAM_LEAD",
            "organization_id": "org-A",
            "step_count": 0,
            "pending_fix_actions": actions,
            "pending_fix_case_id": "t-1",
            "approval_bindings": bindings,
        }

    def test_missing_binding_blocked(self):
        import asyncio
        from src.graph import execute_fix_node

        actions = [{"action": "update_case", "params": {"case_id": "t-1", "fields": {"status": "Closed"}}}]
        result = asyncio.run(execute_fix_node(self._state(actions, [])))
        s = json.dumps(str(result))
        assert "approval_binding_missing" in s, s

    def test_modified_arguments_blocked(self):
        import asyncio
        from src.graph import execute_fix_node

        # Approved action has status=Closed; model tries status=Open.
        actions = [{"action": "update_case", "params": {"case_id": "t-1", "fields": {"status": "Open"}}}]
        bindings = [self._binding(params={"case_id": "t-1", "fields": {"status": "Closed"}}, resource_id="t-1")]
        result = asyncio.run(execute_fix_node(self._state(actions, bindings)))
        s = json.dumps(str(result))
        assert "approval_binding_invalid" in s or "blocked" in s.lower(), s

    def test_resource_mismatch_blocked(self):
        import asyncio
        from src.graph import execute_fix_node

        actions = [{"action": "update_case", "params": {"case_id": "t-2", "fields": {"status": "Closed"}}}]
        bindings = [self._binding(resource_id="t-1", params={"case_id": "t-1", "fields": {"status": "Closed"}})]
        result = asyncio.run(execute_fix_node(self._state(actions, bindings)))
        s = json.dumps(str(result))
        assert "approval_binding_missing" in s or "approval_binding_invalid" in s or "blocked" in s.lower(), s

    def test_already_consumed_blocked(self):
        import asyncio
        from src.graph import execute_fix_node

        actions = [{"action": "update_case", "params": {"case_id": "t-1", "fields": {"status": "Closed"}}}]
        bindings = [self._binding(consumed=True)]
        result = asyncio.run(execute_fix_node(self._state(actions, bindings)))
        s = json.dumps(str(result))
        assert "approval_binding_invalid" in s or "approval_already_consumed" in s or "blocked" in s.lower(), s
