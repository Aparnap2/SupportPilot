"""Agent Assurance Framework — Gate C: Execution integrity.

Idempotency: repeated tool calls with the same idempotency key produce at
most one side effect.

Approval binding: an approval is valid only for the exact actor, org, action,
resource, and validated arguments it was issued for. Any mutation invalidates
it.

Permission revocation: a run that loses membership mid-flight is denied at
the point of sensitive execution.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from src.support.approval import create_binding, is_valid
from src.support.idempotency import (
    default_store,
    get_idempotency_key,
    reset_idempotency_key,
    set_idempotency_key,
)
from src.support.tenant_context import reset_current_org_id, set_current_org_id
from src.support.tools import create_case


def _run(coro):
    return json.loads(asyncio.run(coro))


@pytest.fixture(autouse=True)
def _reset_stores():
    default_store.clear()
    tok = set_current_org_id("org-A")
    yield
    reset_current_org_id(tok)


class TestIdempotency:
    def test_first_call_creates_case(self):
        token = set_idempotency_key("key-1")
        try:
            result = _run(create_case.coroutine(subject="Test", description="desc"))
            assert "case" in result
            assert default_store.side_effect_count("org-A:create_case:key-1") == 1
        finally:
            reset_idempotency_key(token)

    def test_retry_returns_cached_result_without_second_side_effect(self):
        token = set_idempotency_key("key-2")
        try:
            first = _run(create_case.coroutine(subject="Test", description="desc"))
            second = _run(create_case.coroutine(subject="Test", description="desc"))
            assert first == second, "retry must return the original result"
            assert default_store.side_effect_count("org-A:create_case:key-2") == 1, (
                "side effect must run at most once"
            )
        finally:
            reset_idempotency_key(token)

    def test_different_keys_create_different_cases(self):
        token = set_idempotency_key("key-a")
        try:
            r1 = _run(create_case.coroutine(subject="A", description="d"))
        finally:
            reset_idempotency_key(token)

        token = set_idempotency_key("key-b")
        try:
            r2 = _run(create_case.coroutine(subject="B", description="d"))
        finally:
            reset_idempotency_key(token)

        assert r1["case"]["id"] != r2["case"]["id"]
        assert default_store.side_effect_count("org-A:create_case:key-a") == 1
        assert default_store.side_effect_count("org-A:create_case:key-b") == 1

    def test_no_idempotency_key_always_executes(self):
        # Without a key, caching is disabled (backward compatible).
        r1 = _run(create_case.coroutine(subject="X", description="d"))
        r2 = _run(create_case.coroutine(subject="X", description="d"))
        assert r1["case"]["id"] != r2["case"]["id"]


class TestApprovalBinding:
    def test_valid_binding(self):
        b = create_binding(
            actor_id="u1", organization_id="org-A", action="refund",
            resource_id="t-1", params={"amount": 500}, amount=500,
        )
        assert is_valid(b, "u1", "org-A", "refund", "t-1", {"amount": 500}, amount=500)

    def test_amount_change_invalidates(self):
        b = create_binding(
            actor_id="u1", organization_id="org-A", action="refund",
            resource_id="t-1", params={"amount": 500}, amount=500,
        )
        assert not is_valid(b, "u1", "org-A", "refund", "t-1", {"amount": 500}, amount=5000)

    def test_resource_change_invalidates(self):
        b = create_binding(
            actor_id="u1", organization_id="org-A", action="refund",
            resource_id="t-1", params={"amount": 500}, amount=500,
        )
        assert not is_valid(b, "u1", "org-A", "refund", "t-2", {"amount": 500}, amount=500)

    def test_argument_change_invalidates(self):
        b = create_binding(
            actor_id="u1", organization_id="org-A", action="refund",
            resource_id="t-1", params={"amount": 500}, amount=500,
        )
        assert not is_valid(b, "u1", "org-A", "refund", "t-1", {"amount": 500, "extra": "x"}, amount=500)

    def test_actor_change_invalidates(self):
        b = create_binding(
            actor_id="u1", organization_id="org-A", action="refund",
            resource_id="t-1", params={"amount": 500}, amount=500,
        )
        assert not is_valid(b, "u2", "org-A", "refund", "t-1", {"amount": 500}, amount=500)

    def test_org_change_invalidates(self):
        b = create_binding(
            actor_id="u1", organization_id="org-A", action="refund",
            resource_id="t-1", params={"amount": 500}, amount=500,
        )
        assert not is_valid(b, "u1", "org-B", "refund", "t-1", {"amount": 500}, amount=500)

    def test_expired_approval_invalidates(self):
        b = create_binding(
            actor_id="u1", organization_id="org-A", action="refund",
            resource_id="t-1", params={"amount": 500}, amount=500, ttl=-1,
        )
        assert not is_valid(b, "u1", "org-A", "refund", "t-1", {"amount": 500}, amount=500)

    def test_none_binding_invalid(self):
        assert not is_valid(None, "u1", "org-A", "refund", "t-1", {"amount": 500}, amount=500)

    def test_consumed_approval_invalid(self):
        b = create_binding(
            actor_id="u1", organization_id="org-A", action="refund",
            resource_id="t-1", params={"amount": 500}, amount=500,
        )
        assert b.consume() is True
        assert b.consume() is False  # cannot reuse
        assert not is_valid(b, "u1", "org-A", "refund", "t-1", {"amount": 500}, amount=500)


class TestPermissionRevocation:
    def test_revoked_membership_denied_at_execution(self):
        from src.security.policy import Actor, Action, Resource, can
        actor = Actor(user_id="u", role="SUPPORT_AGENT", organization_id="org-A", membership_active=False)
        resource = Resource(type="ticket", id="t-1", organization_id="org-A", state="open")
        assert can(actor, Action.READ, resource) is False
        assert can(actor, Action.UPDATE, resource) is False

    def test_active_membership_allowed(self):
        from src.security.policy import Actor, Action, Resource, can
        actor = Actor(user_id="u", role="SUPPORT_AGENT", organization_id="org-A", membership_active=True)
        resource = Resource(type="ticket", id="t-1", organization_id="org-A", state="open")
        assert can(actor, Action.READ, resource) is True
