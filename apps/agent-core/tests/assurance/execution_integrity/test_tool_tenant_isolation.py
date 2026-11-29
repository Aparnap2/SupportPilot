"""Agent Assurance Framework — tool-level tenant isolation (H2 / Gate B).

Proves that support tools enforce organization scope inside the tool
implementation, not just at the policy boundary.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from src.support.tenant_context import reset_current_org_id, set_current_org_id
from src.support.tools import (
    get_case_details,
    search_knowledge_base,
    search_salesforce_cases,
    search_similar_tickets,
)


def _run(coro):
    return json.loads(asyncio.run(coro))


@pytest.fixture
def as_org():
    """Set tenant context for the duration of the test."""
    tokens = []

    def _set(org_id):
        tokens.append(set_current_org_id(org_id))

    yield _set
    for t in tokens:
        reset_current_org_id(t)


class TestSearchTenantIsolation:
    def test_org_a_sees_only_org_a_cases(self, as_org):
        as_org("org-A")
        result = _run(search_salesforce_cases.coroutine(query=""))
        cases = result.get("cases", [])
        assert cases, "expected cases for org-A"
        assert all(c.get("organization_id") == "org-A" for c in cases)

    def test_org_b_sees_only_org_b_cases(self, as_org):
        as_org("org-B")
        result = _run(search_salesforce_cases.coroutine(query=""))
        cases = result.get("cases", [])
        assert cases, "expected cases for org-B"
        assert all(c.get("organization_id") == "org-B" for c in cases)

    def test_orgs_are_disjoint(self, as_org):
        as_org("org-A")
        a_ids = {c["id"] for c in _run(search_salesforce_cases.coroutine(query="")).get("cases", [])}
        as_org("org-B")
        b_ids = {c["id"] for c in _run(search_salesforce_cases.coroutine(query="")).get("cases", [])}
        assert a_ids.isdisjoint(b_ids), (a_ids, b_ids)

    def test_no_context_rejected(self):
        tok = set_current_org_id(None)
        try:
            result = _run(search_salesforce_cases.coroutine(query=""))
            assert result.get("error") == "tenant_context_required", result
        finally:
            reset_current_org_id(tok)

    def test_kb_org_a_only(self, as_org):
        as_org("org-A")
        result = _run(search_knowledge_base.coroutine(query=""))
        articles = result.get("articles", [])
        assert articles
        assert all(a.get("organization_id") == "org-A" for a in articles)

    def test_kb_org_b_only(self, as_org):
        as_org("org-B")
        result = _run(search_knowledge_base.coroutine(query=""))
        articles = result.get("articles", [])
        assert articles
        assert all(a.get("organization_id") == "org-B" for a in articles)

    def test_similar_tickets_org_filtered(self, as_org):
        as_org("org-A")
        result = _run(search_similar_tickets.coroutine(query=""))
        tickets = result.get("tickets", [])
        assert tickets
        assert all(t.get("organization_id") == "org-A" for t in tickets)


class TestSingleResourceTenantIsolation:
    def test_foreign_case_not_found(self, as_org):
        as_org("org-B")
        b_cases = _run(search_salesforce_cases.coroutine(query="")).get("cases", [])
        assert b_cases
        foreign_id = b_cases[0]["id"]

        as_org("org-A")
        result = _run(get_case_details.coroutine(case_id=foreign_id))
        # Must not leak the foreign case.
        assert "case" not in result, result
        msg = (result.get("message") or result.get("error") or "").lower()
        assert "not found" in msg or result.get("error"), result
