"""In-process audit trail for support actions.

This is a portfolio-grade, single-process audit sink. It records the
security-relevant lifecycle of an agent run so the demo (and tests) can
*observe* what actually happened rather than inferring it from a response:

    APPROVAL_REQUIRED -> APPROVAL_GRANTED / APPROVAL_DENIED
    TOOL_BLOCKED
    EXECUTION_ATTEMPTED -> EXECUTED / EXECUTION_UNKNOWN / EXECUTION_BLOCKED

It is intentionally simple and explicitly NOT durable across processes.
A production deployment would write these events to an append-only table
with a transactional outbox; that is out of scope for this milestone and is
documented as a limitation.
"""

from __future__ import annotations

import json
import os
import threading
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Optional

_lock = threading.Lock()
_events: dict[str, list[dict[str, Any]]] = defaultdict(list)

_AUDIT_LOG = os.environ.get("SUPPORTPILOT_AUDIT_LOG", "/tmp/supportpilot_audit.jsonl")


def record(thread_id: Optional[str], event_type: str, **data: Any) -> dict[str, Any]:
    """Append one audit event for a run and return it."""
    key = thread_id or "unknown"
    event: dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "thread_id": key,
        "event": event_type,
        **data,
    }
    with _lock:
        _events[key].append(event)
        try:
            with open(_AUDIT_LOG, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(event) + "\n")
        except OSError:
            # Audit must never crash a run; the in-memory trail still holds it.
            pass
    return event


def get_events(thread_id: Optional[str]) -> list[dict[str, Any]]:
    with _lock:
        return list(_events.get(thread_id or "unknown", []))


def count(thread_id: Optional[str], event_type: str) -> int:
    return sum(1 for e in get_events(thread_id) if e.get("event") == event_type)


def reset() -> None:
    """Clear the in-memory trail (tests only)."""
    with _lock:
        _events.clear()
