"""Security: agent token verification and cross-tenant boundaries."""
import os
import pytest

os.environ.setdefault("AGENT_CORE_SECRET", "test-secret-at-least-32-chars-long!!")


def test_valid_token_accepted():
    from auth.jwt import verify_token
    from jose import jwt

    secret = os.environ["AGENT_CORE_SECRET"]
    token = jwt.encode(
        {
            "userId": "u1",
            "role": "SUPPORT_AGENT",
            "organizationId": "org1",
            "iss": "supportpilot-web",
            "aud": "supportpilot-agent-core",
        },
        secret,
        algorithm="HS256",
    )
    p = verify_token(f"Bearer {token}")
    assert p.userId == "u1"
    assert p.organizationId == "org1"


def test_forged_token_rejected():
    from auth.jwt import verify_token
    from jose import jwt

    token = jwt.encode(
        {"userId": "u1", "role": "ADMIN", "iss": "evil", "aud": "supportpilot-agent-core"},
        "wrong-secret",
        algorithm="HS256",
    )
    with pytest.raises(ValueError):
        verify_token(token)


def test_expired_token_rejected():
    from auth.jwt import verify_token
    from jose import jwt
    from datetime import datetime, timedelta

    secret = os.environ["AGENT_CORE_SECRET"]
    token = jwt.encode(
        {
            "userId": "u1",
            "role": "SUPPORT_AGENT",
            "iss": "supportpilot-web",
            "aud": "supportpilot-agent-core",
            "exp": datetime.utcnow() - timedelta(minutes=1),
        },
        secret,
        algorithm="HS256",
    )
    with pytest.raises(ValueError):
        verify_token(token)


def test_wrong_audience_rejected():
    from auth.jwt import verify_token
    from jose import jwt

    secret = os.environ["AGENT_CORE_SECRET"]
    token = jwt.encode(
        {"userId": "u1", "role": "SUPPORT_AGENT", "iss": "supportpilot-web", "aud": "other"},
        secret,
        algorithm="HS256",
    )
    with pytest.raises(ValueError):
        verify_token(token)
