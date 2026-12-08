"""Security regression tests for the removed authentication bypasses.

Audit findings C1 (client-controlled test mode) and H1 (run ownership) are
covered here. These tests must stay in the PR gate: if the bypass ever comes
back, CI goes red.
"""

import os

os.environ.setdefault("LANGFUSE_PUBLIC_KEY", "pk-test-key")
os.environ.setdefault("LANGFUSE_SECRET_KEY", "sk-test-key")
os.environ.setdefault("LANGFUSE_BASE_URL", "http://localhost:3001")

import pytest
from httpx import AsyncClient, ASGITransport


BYPASS_HEADERS = [
    {"x-test-mode": "true"},
    {"x-user-id": "test-user-id"},
    {"x-test-mode": "true", "x-user-id": "test-user-id"},
]


@pytest.fixture
async def client():
    from main import app

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


def _chat_payload() -> dict:
    return {
        "messages": [{"role": "user", "content": "Find open cases"}],
        "user_id": "attacker@example.com",
        "role": "ADMIN",
        "organization_id": "victim-org",
    }


def _stream_payload() -> dict:
    return {
        "messages": [{"role": "human", "content": "Find open cases"}],
        "user_id": "attacker@example.com",
        "role": "ADMIN",
        "organization_id": "victim-org",
        "thread_id": "thread-attack",
    }


class TestChatBypassRejected:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("headers", BYPASS_HEADERS)
    async def test_agent_chat_rejects_bypass_headers(self, client, headers):
        resp = await client.post("/agent/chat", json=_chat_payload(), headers=headers)
        assert resp.status_code == 401, (
            f"bypass headers must not authenticate /agent/chat: "
            f"{headers} -> {resp.status_code}"
        )

    @pytest.mark.asyncio
    @pytest.mark.parametrize("headers", BYPASS_HEADERS)
    async def test_agent_stream_rejects_bypass_headers(self, client, headers):
        resp = await client.post("/agent/stream", json=_chat_payload(), headers=headers)
        assert resp.status_code == 401

    @pytest.mark.asyncio
    @pytest.mark.parametrize("headers", BYPASS_HEADERS)
    async def test_stream_rejects_bypass_headers(self, client, headers):
        resp = await client.post("/stream", json=_stream_payload(), headers=headers)
        assert resp.status_code == 401

    @pytest.mark.asyncio
    async def test_body_identity_cannot_escalate_role(self, client, auth_headers):
        """A SUPPORT_AGENT token + body role ADMIN must not error and must
        not be rejected — but identity stays SUPPORT_AGENT (asserted by the
        graph state contract in test_llm_free_sse). Here we assert the
        request is not treated as unauthenticated and body identity is
        accepted only as ignored data.
        """
        resp = await client.post(
            "/agent/chat",
            json=_chat_payload(),
            headers=auth_headers(role="SUPPORT_AGENT"),
        )
        assert resp.status_code == 200


class TestResumeOwnership:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("headers", BYPASS_HEADERS)
    async def test_resume_rejects_bypass_headers(self, client, headers):
        resp = await client.post(
            "/resume",
            json={"thread_id": "t1", "decision": "APPROVED"},
            headers=headers,
        )
        assert resp.status_code == 401

    @pytest.mark.asyncio
    async def test_resume_unknown_thread_is_404(self, client, auth_headers, monkeypatch):
        import db.client

        async def fake_owner(thread_id):
            return None

        monkeypatch.setattr(db.client, "get_agent_run_owner", fake_owner)
        resp = await client.post(
            "/resume",
            json={"thread_id": "missing", "decision": "APPROVED"},
            headers=auth_headers(user_id="alice"),
        )
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_resume_other_users_thread_is_403(self, client, auth_headers, monkeypatch):
        import db.client

        async def fake_owner(thread_id):
            return {"user_id": "bob", "organization_id": "org-1"}

        monkeypatch.setattr(db.client, "get_agent_run_owner", fake_owner)
        resp = await client.post(
            "/resume",
            json={"thread_id": "t1", "decision": "APPROVED"},
            headers=auth_headers(user_id="alice", role="SUPPORT_AGENT", organization_id="org-1"),
        )
        assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_resume_other_users_thread_as_lead_reaches_pending_check(self, client, auth_headers, monkeypatch):
        """A same-tenant TEAM_LEAD who is not the run owner is a legitimate
        HITL approver: the ownership gate passes and the request is decided
        by the pending-interrupt check (409 here — no paused run in the
        in-memory checkpointer for this fake thread)."""
        import db.client

        async def fake_owner(thread_id):
            return {"user_id": "bob", "organization_id": "org-1"}

        monkeypatch.setattr(db.client, "get_agent_run_owner", fake_owner)
        resp = await client.post(
            "/resume",
            json={"thread_id": "t-nonexistent", "decision": "APPROVED"},
            headers=auth_headers(user_id="alice", role="TEAM_LEAD", organization_id="org-1"),
        )
        assert resp.status_code == 409

    @pytest.mark.asyncio
    async def test_resume_other_orgs_thread_is_403(self, client, auth_headers, monkeypatch):
        import db.client

        async def fake_owner(thread_id):
            return {"user_id": "alice", "organization_id": "org-2"}

        monkeypatch.setattr(db.client, "get_agent_run_owner", fake_owner)
        resp = await client.post(
            "/resume",
            json={"thread_id": "t1", "decision": "APPROVED"},
            headers=auth_headers(user_id="alice", organization_id="org-1"),
        )
        assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_resume_owner_lookup_failure_fails_closed(self, client, auth_headers, monkeypatch):
        import db.client

        async def boom(thread_id):
            raise RuntimeError("db down")

        monkeypatch.setattr(db.client, "get_agent_run_owner", boom)
        resp = await client.post(
            "/resume",
            json={"thread_id": "t1", "decision": "APPROVED"},
            headers=auth_headers(user_id="alice"),
        )
        assert resp.status_code == 503
