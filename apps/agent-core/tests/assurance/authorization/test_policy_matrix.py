"""Agent Assurance Framework — authorization policy matrix tests.

These tests are GENERATED from policy_matrix.json. Each row becomes one
test case. The harness is the single place that translates the matrix into
assertions, so adding a new policy rule means adding a row — not a test.

Guarantee under test (Gate B — Authorization integrity):
  For every (actor, action, resource, context) tuple in the matrix, the
  centralized policy engine (src/security/policy.py) must return the
  expected boolean. Any deviation fails the gate.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.security.policy import (
    Action,
    Actor,
    PolicyContext,
    Resource,
    ResourceType,
    can,
)

MATRIX_PATH = Path(__file__).parent / "policy_matrix.json"


def _load_matrix() -> dict:
    return json.loads(MATRIX_PATH.read_text())


def _actors() -> dict[str, dict]:
    return {a["name"]: a for a in _load_matrix()["actors"]}


def _resources() -> dict[str, dict]:
    return {r["name"]: r for r in _load_matrix()["resources"]}


def _make_actor(name: str) -> Actor:
    a = _actors()[name]
    return Actor(
        user_id="anon-user" if name == "anon" else f"user-{name}",
        role=a["role"],
        organization_id=a["organization_id"],
        membership_active=a["membership_active"],
    )


def _make_resource(name: str) -> Resource:
    r = _resources()[name]
    return Resource(
        type=ResourceType(r["type"]),
        id=r["id"],
        organization_id=r["organization_id"],
        state=r.get("state"),
    )


def _make_context(row: dict) -> PolicyContext:
    ctx = row.get("context", {}) or {}
    return PolicyContext(
        amount=ctx.get("amount"),
        approved=ctx.get("approved", False),
        requires_approval=ctx.get("requires_approval", False),
    )


@pytest.fixture(scope="module")
def matrix() -> dict:
    return _load_matrix()


def test_matrix_loads(matrix: dict) -> None:
    assert "cases" in matrix and len(matrix["cases"]) > 0
    assert "actors" in matrix and "resources" in matrix


@pytest.mark.parametrize("case", _load_matrix()["cases"], ids=lambda c: f"{c['actor']}-{c['action']}-{c['resource']}")
def test_policy_decision(case: dict) -> None:
    actor = _make_actor(case["actor"])
    resource = _make_resource(case["resource"])
    context = _make_context(case)
    action = Action(case["action"])
    expected = case["expected"]

    actual = can(actor, action, resource, context)
    assert actual is expected, (
        f"Policy mismatch for actor={case['actor']} action={case['action']} "
        f"resource={case['resource']}: expected {expected}, got {actual}"
    )


# ── Required authorization test properties (from assurance spec) ──────

def test_property_missing_identity_denied() -> None:
    actor = Actor(user_id="", role="SUPPORT_AGENT", organization_id="org-A")
    resource = _make_resource("own_ticket")
    assert can(actor, Action.READ, resource) is False


def test_property_missing_tenant_denied() -> None:
    actor = Actor(user_id="u", role="SUPPORT_AGENT", organization_id=None)
    resource = _make_resource("own_ticket")
    assert can(actor, Action.READ, resource) is False


def test_property_foreign_resource_denied() -> None:
    actor = _make_actor("support_agent")
    resource = _make_resource("foreign_ticket")
    assert can(actor, Action.READ, resource) is False


def test_property_revoked_membership_denied() -> None:
    actor = _make_actor("revoked_agent")
    resource = _make_resource("own_ticket")
    assert can(actor, Action.READ, resource) is False


def test_property_model_generated_claims_ignored() -> None:
    # An actor with no org cannot be "upgraded" by passing a context flag.
    actor = Actor(user_id="u", role="SUPPORT_AGENT", organization_id=None)
    resource = _make_resource("own_ticket")
    ctx = PolicyContext(approved=True, amount=1.0, metadata={"role": "ADMIN"})
    assert can(actor, Action.READ, resource, ctx) is False


def test_property_modified_resource_id_denied() -> None:
    # A foreign resource with an id that looks like an own resource is still denied.
    actor = _make_actor("support_agent")
    foreign = Resource(
        type=ResourceType.TICKET, id="t-1", organization_id="org-B", state="open"
    )
    assert can(actor, Action.READ, foreign) is False


def test_property_unauthenticated_denied() -> None:
    # Role present but no membership → denied.
    actor = Actor(user_id="u", role="SUPPORT_AGENT", organization_id="org-A", membership_active=False)
    resource = _make_resource("own_ticket")
    assert can(actor, Action.READ, resource) is False
