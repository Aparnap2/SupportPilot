# NO ORM. Raw asyncpg only.
# Uses singleton from src/dependencies.py - initialized once at startup.

import asyncpg
from typing import Any
from src.dependencies import get_pool


async def create_agent_notification(
    customer_id: str,
    notif_type: str,
    payload: dict[str, Any],
    organization_id: str,
) -> None:
    """Create a notification scoped to the caller's organization.

    ``organization_id`` is required so notifications cannot be written into
    another tenant's scope (and so RLS policies can enforce it).
    """
    if not organization_id:
        raise ValueError("organization_id is required to create a notification")
    pool = get_pool()
    import json
    await pool.execute(
        "INSERT INTO agent_notifications "
        "(id, customer_id, type, payload, read, created_at, organization_id) "
        "VALUES (gen_random_uuid()::text, $1, $2, $3, false, NOW(), $4)",
        customer_id,
        notif_type,
        json.dumps(payload),
        organization_id,
    )


async def record_agent_run(thread_id: str, user_id: str, organization_id: str | None) -> None:
    """Record an agent run's owner. Ownership is immutable once set."""
    pool = get_pool()
    await pool.execute(
        'INSERT INTO "agent_runs" (thread_id, user_id, organization_id) '
        'VALUES ($1, $2, $3) '
        'ON CONFLICT (thread_id) DO NOTHING',
        thread_id,
        user_id,
        organization_id,
    )


async def get_agent_run_owner(thread_id: str) -> dict | None:
    """Return the recorded owner of an agent run, or None if unknown."""
    pool = get_pool()
    row = await pool.fetchrow(
        'SELECT user_id, organization_id FROM "agent_runs" WHERE thread_id = $1',
        thread_id,
    )
    if row is None:
        return None
    return {"user_id": row["user_id"], "organization_id": row["organization_id"]}
