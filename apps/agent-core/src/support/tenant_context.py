"""Tenant context for support tools.

The verified organization id travels from the authenticated request → graph
state → this contextvar, set by the RoleAwareToolNode before a tool runs.
Tools MUST read it via get_current_org_id() and refuse to execute when it is
missing. The LLM can never supply or override it.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Optional

_current_org_id: ContextVar[Optional[str]] = ContextVar("current_org_id", default=None)


def get_current_org_id() -> Optional[str]:
    return _current_org_id.get()


def set_current_org_id(org_id: Optional[str]):
    return _current_org_id.set(org_id)


def reset_current_org_id(token) -> None:
    _current_org_id.reset(token)


class tenant_scope:
    """Context manager for setting the tenant for a block of tool calls."""

    def __init__(self, org_id: Optional[str]):
        self._org_id = org_id
        self._token = None

    def __enter__(self):
        self._token = _current_org_id.set(self._org_id)
        return self

    def __exit__(self, *exc):
        if self._token is not None:
            _current_org_id.reset(self._token)
        return False
