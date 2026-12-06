"""Asynchronous background memory consolidation to avoid blocking user-facing turns."""

from __future__ import annotations

import asyncio
from typing import Any

from voyage_concierge.memory.session_store import PersistentSessionStore
from voyage_concierge.observability.logging import get_structured_logger
from voyage_concierge.observability.pii_redactor import PIIRedactor
from voyage_concierge.observability.tracing import trace_span


class AsyncMemoryConsolidator:
    """Offloads expensive memory extraction, PII scrubbing, and persistence to async tasks.

    Calling `enqueue_consolidation(...)` schedules an `asyncio.Task` in the background so
    the conversational response returns immediately without blocking on database writes.
    """

    def __init__(
        self,
        store: PersistentSessionStore | None = None,
        redactor: PIIRedactor | None = None,
    ) -> None:
        self._store = store or PersistentSessionStore()
        self._redactor = redactor or PIIRedactor()
        self._pending_tasks: set[asyncio.Task[Any]] = set()
        self._logger = get_structured_logger("voyage_concierge.memory")

    def enqueue_consolidation(
        self,
        *,
        traveler_id: str,
        session_id: str,
        preferences: dict[str, Any],
    ) -> asyncio.Task[dict[str, Any]]:
        """Schedule non-blocking background consolidation of traveler preferences."""
        task = asyncio.create_task(
            self._consolidate_worker(
                traveler_id=traveler_id,
                session_id=session_id,
                preferences=preferences,
            ),
            name=f"memory-consolidate-{traveler_id}",
        )
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)
        return task

    async def flush(self) -> None:
        """Await all in-flight background memory tasks (useful for graceful shutdown & tests)."""
        if self._pending_tasks:
            await asyncio.gather(*list(self._pending_tasks), return_exceptions=False)

    async def _consolidate_worker(
        self,
        *,
        traveler_id: str,
        session_id: str,
        preferences: dict[str, Any],
    ) -> dict[str, Any]:
        """Background coroutine that scrubs PII and merges preferences into persistent store."""
        with trace_span(
            "memory.async_consolidate",
            {"traveler_id": traveler_id, "session_id": session_id},
        ):
            sanitized = self._redactor.redact_payload(preferences)
            merged = await self._store.upsert_traveler_profile(traveler_id, sanitized)
            self._logger.info(
                "Async memory consolidation completed",
                extra={
                    "structured_data": {
                        "event_type": "async_memory_consolidated",
                        "traveler_id": traveler_id,
                        "session_id": session_id,
                        "fields_updated": sorted(sanitized.keys()),
                    }
                },
            )
            return merged
