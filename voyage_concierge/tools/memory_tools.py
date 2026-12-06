"""Async traveler memory tools wired to PersistentSessionStore and AsyncMemoryConsolidator."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from voyage_concierge.memory.async_memory import AsyncMemoryConsolidator
from voyage_concierge.memory.session_store import PersistentSessionStore
from voyage_concierge.schemas import ToolErrorResponse, TravelerPreferenceInput

DEFAULT_SESSION_STORE = PersistentSessionStore()
DEFAULT_MEMORY_CONSOLIDATOR = AsyncMemoryConsolidator(store=DEFAULT_SESSION_STORE)


async def save_traveler_preference_async(
    traveler_id: str,
    seat_preference: str | None = None,
    dietary_requirements: list[str] | None = None,
    preferred_cabin: str | None = None,
    max_flight_budget_usd: float | None = None,
    notes: str | None = None,
    session_id: str = "default-session",
) -> dict[str, Any]:
    """Schedule non-blocking background persistence of traveler preferences.

    Use this tool whenever the traveler reveals durable preferences (e.g., vegetarian diet,
    window seat, preferred cabin, or budget ceiling). Persistence and PII scrubbing execute
    asynchronously so the user-facing response is never blocked.

    Args:
        traveler_id: Pseudonymous traveler identifier.
        seat_preference: Optional seat choice ('window', 'aisle', or 'no_preference').
        dietary_requirements: Optional list of dietary constraints.
        preferred_cabin: Optional preferred cabin ('economy', 'premium_economy', 'business').
        max_flight_budget_usd: Optional maximum flight budget in USD.
        notes: Optional free-text preference note (automatically PII-redacted before storage).
        session_id: Active conversation session identifier for tracing.

    Returns:
        Immediate acknowledgement dict confirming the background task was scheduled, or
        `ToolErrorResponse` if inputs fail schema validation.
    """
    try:
        validated = TravelerPreferenceInput(
            traveler_id=traveler_id,
            seat_preference=seat_preference,  # type: ignore[arg-type]
            dietary_requirements=dietary_requirements or [],
            preferred_cabin=preferred_cabin,  # type: ignore[arg-type]
            max_flight_budget_usd=max_flight_budget_usd,
            notes=notes,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_PREFERENCE_INPUT",
            message=f"Traveler preference failed validation: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Ensure seat_preference is 'window'/'aisle'/'no_preference' and "
                "preferred_cabin is 'economy'/'premium_economy'/'business'."
            ),
        ).model_dump()

    DEFAULT_MEMORY_CONSOLIDATOR.enqueue_consolidation(
        traveler_id=validated.traveler_id,
        session_id=session_id,
        preferences=validated.model_dump(exclude_none=True),
    )
    return {
        "status": "scheduled_async",
        "traveler_id": validated.traveler_id,
        "message": "Traveler preferences queued for background PII-redacted persistence.",
    }


async def retrieve_traveler_profile(traveler_id: str) -> dict[str, Any]:
    """Retrieve persisted long-term traveler preferences from Firestore / session store.

    Call this tool at the start of trip planning to personalize flight and dining filters
    automatically without asking the traveler to repeat preferences.

    Args:
        traveler_id: Pseudonymous traveler identifier.

    Returns:
        A dict with `status="ok"` and the stored `profile` (empty dict if first visit).
    """
    profile = await DEFAULT_SESSION_STORE.get_traveler_profile(traveler_id)
    return {
        "status": "ok",
        "traveler_id": traveler_id,
        "profile": profile,
    }
