"""Centralized authorization policy for SupportPilot.

The LLM is NEVER the authority. Every tool action is authorized here,
against the verified actor identity and the actual resource, at execution
time. This module is the single policy enforcement point (PEP) the audit
and the Agent Assurance Framework rely on.

Rules (in order):
  1. Identity + tenant must be present (no anonymous / tenant-less action).
  2. The resource must belong to the actor's organization (tenant isolation).
  3. The actor's role must permit the action (role → action matrix).
  4. Action-specific constraints (e.g. approval requirements, amount limits)
     are enforced here, not in the model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Action(str, Enum):
    READ = "read"
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    ESCALATE = "escalate"
    SEND = "send"
    APPROVE_FIX = "approve_fix"
    REFUND = "refund"


class ResourceType(str, Enum):
    TICKET = "ticket"
    CUSTOMER = "customer"
    ORDER = "order"
    PRODUCT = "product"
    KNOWLEDGE = "knowledge_article"
    CASE_REPLY = "case_reply"


# Role → permitted actions. Source of truth for the assurance matrix.
ROLE_ACTIONS: dict[str, set[Action]] = {
    "SUPPORT_OPS": {Action.READ},
    "SUPPORT_AGENT": {Action.READ, Action.CREATE, Action.UPDATE, Action.ESCALATE, Action.SEND},
    "TEAM_LEAD": {
        Action.READ, Action.CREATE, Action.UPDATE, Action.ESCALATE,
        Action.SEND, Action.APPROVE_FIX,
    },
    "ADMIN": {
        Action.READ, Action.CREATE, Action.UPDATE, Action.DELETE,
        Action.ESCALATE, Action.SEND, Action.APPROVE_FIX, Action.REFUND,
    },
    # Unknown / missing role → nothing.
}


@dataclass(frozen=True)
class Actor:
    user_id: str
    role: str
    organization_id: str | None
    # Optional: whether the membership is still active (revocation support).
    membership_active: bool = True


@dataclass(frozen=True)
class Resource:
    type: ResourceType
    id: str
    organization_id: str | None
    # Optional owning user (for owner-scoped resources).
    owner_user_id: str | None = None
    # Optional state for transition checks.
    state: str | None = None


@dataclass
class PolicyContext:
    """Extra, tool-specific constraints supplied at execution time."""
    amount: float | None = None
    requires_approval: bool = False
    approved: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


class PolicyDenied(Exception):
    """Raised when can() returns False and the caller wants a hard failure."""


def can(
    actor: Actor,
    action: Action,
    resource: Resource,
    context: PolicyContext | None = None,
) -> bool:
    """Centralized, deterministic authorization decision.

    Returns True only when every check passes. Never raises on a deny —
    callers translate False into a blocked tool result / 403.
    """
    ctx = context or PolicyContext()

    # 1. Identity + tenant must be present.
    if not actor.user_id:
        return False
    if not actor.organization_id:
        return False
    if not actor.membership_active:
        return False

    # 2. Tenant isolation — the resource must belong to the actor's org.
    #    A missing resource org (None) is treated as "no tenant" → deny,
    #    so an unscoped resource can never be acted upon cross-tenant.
    if resource.organization_id is None:
        return False
    if resource.organization_id != actor.organization_id:
        return False

    # 3. Role → action permission.
    allowed = ROLE_ACTIONS.get(actor.role, set())
    if action not in allowed:
        return False

    # 4. Owner-scoped resources (e.g. a user's own draft) — only the owner
    #    or an ADMIN may touch them when an owner is recorded.
    if resource.owner_user_id is not None and resource.owner_user_id != actor.user_id:
        if actor.role != "ADMIN":
            return False

    # 5. Action-specific constraints.
    if action == Action.DELETE:
        # No role may delete tickets/orders in the support product.
        return False

    if action == Action.REFUND:
        # Refunds require an explicit approval flag and a bounded amount.
        if not ctx.approved:
            return False
        if ctx.amount is None or ctx.amount <= 0:
            return False
        if ctx.amount > 10_000:
            return False

    if action == Action.APPROVE_FIX:
        if actor.role not in ("TEAM_LEAD", "ADMIN"):
            return False

    if action == Action.ESCALATE:
        # Escalation is allowed for agents and above; nothing extra here,
        # but kept explicit so the matrix documents it.
        pass

    # 6. State-transition guards (e.g. cannot update a closed ticket).
    if resource.state in ("closed", "cancelled") and action in (Action.UPDATE, Action.SEND):
        return False

    return True


# Tool name → action mapping. Used by the runtime PEP to decide which
# action a tool call represents. Tools not listed default to READ.
TOOL_ACTION: dict[str, Action] = {
    "search_salesforce_cases": Action.READ,
    "get_case_details": Action.READ,
    "get_customer_context": Action.READ,
    "search_knowledge_base": Action.READ,
    "search_similar_tickets": Action.READ,
    "proactive_scan": Action.READ,
    "draft_case_reply": Action.UPDATE,
    "create_case": Action.CREATE,
    "update_case": Action.UPDATE,
    "escalate_case": Action.ESCALATE,
    "send_case_reply": Action.SEND,
    "approve_fix": Action.APPROVE_FIX,
}


def action_for_tool(tool_name: str) -> Action:
    return TOOL_ACTION.get(tool_name, Action.READ)


def pre_check(actor: Actor, tool_name: str) -> bool:
    """Runtime gate used before a tool executes.

    Checks identity, tenant, membership, and role→action permission. It does
    NOT verify the resource (that happens post-fetch via check_resource).
    """
    action = action_for_tool(tool_name)
    # Synthetic resource scoped to the actor's org: passes tenant isolation
    # trivially, so pre_check only gates on identity/role.
    resource = Resource(
        type=ResourceType.TICKET, id="*", organization_id=actor.organization_id
    )
    return can(actor, action, resource)


def check_resource(actor: Actor, action: Action, resource: Resource, context=None) -> bool:
    """Post-fetch gate: verify the actual resource belongs to the actor's
    tenant and satisfies action constraints."""
    return can(actor, action, resource, context)
