"""Agent-core JWT verification — shared secret with the web proxy.

The web proxy mints a short-lived HS256 JWT (see apps/web/lib/auth/agent-token.ts)
using AGENT_CORE_SECRET (falling back to AUTH_SECRET / NEXTAUTH_SECRET). This
module verifies that token and returns the canonical identity.
"""

from jose import jwt, JWTError
from pydantic import BaseModel
import os


class TokenPayload(BaseModel):
    userId: str
    role: str
    organizationId: str | None = None
    orgRole: str | None = None


def _secret() -> str:
    agent_secret = os.environ.get("AGENT_CORE_SECRET")
    app_env = os.environ.get("APP_ENV", "development").lower()

    # In production/staging the dedicated agent secret is mandatory; never
    # fall back to the NextAuth session secret.
    if not agent_secret and app_env in ("production", "staging"):
        raise ValueError("AGENT_CORE_SECRET is required in production/staging")

    secret = (
        agent_secret
        or os.environ.get("AUTH_SECRET")
        or os.environ.get("NEXTAUTH_SECRET")
    )
    if not secret:
        raise ValueError("AGENT_CORE_SECRET (or AUTH_SECRET) is not configured")
    return secret


def verify_token(token: str) -> TokenPayload:
    if not token:
        raise ValueError("Token is required")
    # Strip "Bearer " prefix if present
    if token.lower().startswith("bearer "):
        token = token[7:]
    try:
        payload = jwt.decode(
            token,
            _secret(),
            algorithms=["HS256"],
            issuer="supportpilot-web",
            audience="supportpilot-agent-core",
            options={"verify_aud": True, "verify_iss": True},
        )
        return TokenPayload(**payload)
    except JWTError as e:
        raise ValueError(f"Invalid token: {e}")
    except Exception as e:
        raise ValueError(f"Invalid token payload: {e}")
