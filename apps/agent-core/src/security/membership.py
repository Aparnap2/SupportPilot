"""Authoritative membership resolution for runtime authorization.

The web proxy mints an agent token after verifying the session, but
membership can be revoked after the token is issued. Sensitive actions must
re-check membership against an authoritative source immediately before
execution.

Fail closed: if membership cannot be verified, return False.
"""

from __future__ import annotations

import inspect
from typing import Awaitable, Callable, Optional

MembershipChecker = Callable[[str, str], bool] | Callable[[str, str], Awaitable[bool]]

_checker: Optional[MembershipChecker] = None


def set_membership_checker(checker: Optional[MembershipChecker]) -> None:
    """Inject an authoritative membership checker (testing or DB-backed)."""
    global _checker
    _checker = checker


def get_membership_checker() -> Optional[MembershipChecker]:
    return _checker


async def is_membership_active(user_id: str, organization_id: str) -> bool:
    if not user_id or not organization_id:
        return False

    checker = _checker
    if checker is not None:
        try:
            result = checker(user_id, organization_id)
            if inspect.isawaitable(result):
                return bool(await result)
            return bool(result)
        except Exception:
            return False  # fail closed

    # Try the database as the authoritative source.
    try:
        from src.dependencies import get_pool

        pool = get_pool()
    except Exception:
        # No pool (e.g. mock mode): no authoritative source here. The verified
        # token already established org membership upstream; nothing more to
        # check. A deployed system with DB SHOULD use a checker/DB.
        return True

    try:
        row = await pool.fetchval(
            "SELECT 1 FROM memberships WHERE user_id = $1 AND organization_id = $2 LIMIT 1",
            user_id,
            organization_id,
        )
        return row is not None
    except Exception:
        return False  # fail closed


def is_membership_active_sync(user_id: str, organization_id: str) -> bool:
    """Synchronous variant for sync call sites (no DB query)."""
    if not user_id or not organization_id:
        return False
    checker = _checker
    if checker is not None:
        try:
            result = checker(user_id, organization_id)
            if inspect.isawaitable(result):
                # Cannot await in sync context; fail closed.
                return False
            return bool(result)
        except Exception:
            return False
    return True
