"""Idempotency for side-effecting support tools."""

from __future__ import annotations

import hashlib
import json
import threading
from contextvars import ContextVar
from typing import Any, Optional


class IdempotencyStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._results: dict[str, Any] = {}
        self._claimed: set[str] = set()
        self._side_effect_counts: dict[str, int] = {}

    def claim(self, key: str) -> bool:
        """Atomically claim a key for execution.

        Returns True if this caller won the claim (must execute and then
        record the result), False if another caller already claimed it (must
        return the cached result instead). This prevents the TOCTOU race where
        two concurrent workers both see 'no cached result' and both execute.
        """
        with self._lock:
            if key in self._claimed or key in self._results:
                return False
            self._claimed.add(key)
            return True

    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            return self._results.get(key)

    def record(self, key: str, result: Any) -> None:
        with self._lock:
            self._results[key] = result
            self._claimed.discard(key)

    def release_claim(self, key: str) -> None:
        """Release a claim without recording (e.g. on failure), allowing retry."""
        with self._lock:
            self._claimed.discard(key)

    def count_side_effect(self, key: str) -> int:
        with self._lock:
            self._side_effect_counts[key] = self._side_effect_counts.get(key, 0) + 1
            return self._side_effect_counts[key]

    def side_effect_count(self, key: str) -> int:
        with self._lock:
            return self._side_effect_counts.get(key, 0)

    def clear(self) -> None:
        with self._lock:
            self._results.clear()
            self._claimed.clear()
            self._side_effect_counts.clear()


default_store = IdempotencyStore()

_idempotency_var: ContextVar[Optional[str]] = ContextVar("idempotency_key", default=None)


def get_idempotency_key() -> Optional[str]:
    return _idempotency_var.get()


def set_idempotency_key(key: Optional[str]):
    return _idempotency_var.set(key)


def reset_idempotency_key(token) -> None:
    _idempotency_var.reset(token)


def make_key(org_id: str, tool_name: str, idempotency_key: str) -> str:
    return f"{org_id}:{tool_name}:{idempotency_key}"


def arguments_hash(tool_name: str, params: dict) -> str:
    payload = json.dumps({"tool": tool_name, "params": params}, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()
