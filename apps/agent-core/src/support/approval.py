"""Approval binding for sensitive (HITL) actions.

A manager's approval is bound to the EXACT action and validated arguments.
If the model mutates the arguments after approval, the approval is invalid.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

from src.support.idempotency import arguments_hash


@dataclass
class ApprovalBinding:
    actor_id: str
    organization_id: str
    action: str
    resource_id: str
    arguments_hash: str
    amount: Optional[float] = None
    expires_at: float = field(default_factory=lambda: time.time() + 300)
    policy_version: str = "1.0"
    consumed: bool = False

    def consume(self) -> bool:
        """Mark this approval as consumed. Returns False if already consumed."""
        if self.consumed:
            return False
        self.consumed = True
        return True


def create_binding(actor_id, organization_id, action, resource_id, params, amount=None, ttl=300, policy_version="1.0"):
    return ApprovalBinding(
        actor_id=actor_id,
        organization_id=organization_id,
        action=action,
        resource_id=resource_id,
        arguments_hash=arguments_hash(action, params),
        amount=amount,
        expires_at=time.time() + ttl,
        policy_version=policy_version,
    )


def is_valid(binding: ApprovalBinding, actor_id, organization_id, action, resource_id, params, amount=None, policy_version="1.0") -> bool:
    if binding is None:
        return False
    if binding.consumed:
        return False
    if time.time() > binding.expires_at:
        return False
    if binding.actor_id != actor_id:
        return False
    if binding.organization_id != organization_id:
        return False
    if binding.action != action:
        return False
    if binding.resource_id != resource_id:
        return False
    if binding.arguments_hash != arguments_hash(action, params):
        return False
    if amount is not None and binding.amount != amount:
        return False
    if binding.policy_version != policy_version:
        return False
    return True
