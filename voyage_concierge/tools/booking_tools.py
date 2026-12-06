"""Booking proposal & HITL-gated execution tools backed by Secret Manager credentials."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

from pydantic import ValidationError

from voyage_concierge.config.secrets import get_secret_manager
from voyage_concierge.config.settings import get_settings
from voyage_concierge.schemas import (
    BookingProposalInput,
    BookingProposalResult,
    ConfirmedBookingInput,
    ConfirmedBookingResult,
    ToolErrorResponse,
)
from voyage_concierge.tools.catalog import SYNTHETIC_FLIGHTS, SYNTHETIC_RESTAURANTS

# In-memory synthetic proposal ledger (production deployments persist via FirestoreSessionStore).
_PROPOSAL_STORE: dict[str, dict[str, Any]] = {}


def get_staged_proposal(proposal_id: str) -> dict[str, Any] | None:
    """Look up a staged booking proposal by ID."""
    return _PROPOSAL_STORE.get(proposal_id)


def create_pending_booking_proposal(
    traveler_id: str,
    flight_id: str | None = None,
    restaurant_id: str | None = None,
    reservation_time: str | None = None,
    party_size: int = 2,
) -> dict[str, Any]:
    """Stage a non-binding flight and/or restaurant booking proposal for human review.

    This tool NEVER charges a payment method or commits a reservation. Always call it
    before asking the human traveler for explicit confirmation, then pass the resulting
    `proposal_id` along with the human-provided `approval_token` to the execution tool.

    Args:
        traveler_id: Pseudonymous traveler identifier (never pass raw passport/SSN).
        flight_id: Optional synthetic flight ID from `search_available_flights`.
        restaurant_id: Optional synthetic restaurant ID from `search_curated_restaurants`.
        reservation_time: Optional dining time (e.g., '20:00') required if `restaurant_id` is set.
        party_size: Number of dining guests (1 to 12).

    Returns:
        A `BookingProposalResult` dict containing `proposal_id`, `estimated_total_usd`,
        and `cancellation_summary`, or a `ToolErrorResponse` with recovery guidance.
    """
    try:
        req = BookingProposalInput(
            traveler_id=traveler_id,
            flight_id=flight_id,
            restaurant_id=restaurant_id,
            reservation_time=reservation_time,
            party_size=party_size,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_PROPOSAL_INPUT",
            message=f"Booking proposal parameters are invalid: {exc.errors()[0]['msg']}",
            recovery_instructions="Check traveler_id and party_size (1-12) and retry.",
        ).model_dump()

    if not req.flight_id and not req.restaurant_id:
        return ToolErrorResponse(
            error_code="EMPTY_PROPOSAL",
            message="At least one of flight_id or restaurant_id must be provided.",
            recovery_instructions=(
                "Search for flights or restaurants first, then pass at least one valid ID."
            ),
        ).model_dump()

    total_usd = 0.0
    cancellation_notes: list[str] = []
    flight_obj = None
    restaurant_obj = None

    if req.flight_id:
        flight_obj = next((f for f in SYNTHETIC_FLIGHTS if f.flight_id == req.flight_id), None)
        if flight_obj is None:
            return ToolErrorResponse(
                error_code="UNKNOWN_FLIGHT_ID",
                message=f"Flight '{req.flight_id}' was not found.",
                recovery_instructions="Invoke search_available_flights to obtain a valid flight_id.",
            ).model_dump()
        total_usd += flight_obj.price_usd
        cancellation_notes.append(
            f"Flight {flight_obj.flight_id}: {'Refundable' if flight_obj.refundable else 'Non-refundable (25% fee)'}"
        )

    if req.restaurant_id:
        restaurant_obj = next(
            (r for r in SYNTHETIC_RESTAURANTS if r.restaurant_id == req.restaurant_id), None
        )
        if restaurant_obj is None:
            return ToolErrorResponse(
                error_code="UNKNOWN_RESTAURANT_ID",
                message=f"Restaurant '{req.restaurant_id}' was not found.",
                recovery_instructions="Invoke search_curated_restaurants to obtain a valid restaurant_id.",
            ).model_dump()
        if req.reservation_time and req.reservation_time not in restaurant_obj.available_times:
            return ToolErrorResponse(
                error_code="TIME_SLOT_UNAVAILABLE",
                message=(
                    f"Time '{req.reservation_time}' is unavailable at {restaurant_obj.name}."
                ),
                recovery_instructions="Choose one of the available times in suggested_alternatives.",
                suggested_alternatives=restaurant_obj.available_times,
            ).model_dump()
        total_usd += restaurant_obj.avg_price_per_person_usd * req.party_size
        cancellation_notes.append(
            f"Restaurant {restaurant_obj.name}: ${restaurant_obj.cancellation_fee_usd:.0f} late-cancel fee"
        )

    settings = get_settings()
    if total_usd > settings.max_policy_budget_usd:
        return ToolErrorResponse(
            error_code="POLICY_BUDGET_EXCEEDED",
            message=(
                f"Estimated total ${total_usd:.2f} exceeds maximum policy cap "
                f"${settings.max_policy_budget_usd:.2f}."
            ),
            recovery_instructions=(
                "Propose a lower-cost cabin class or dining venue to stay within policy budget, "
                "or inform the traveler that executive escalation is required."
            ),
        ).model_dump()

    proposal_id = f"PROP-{uuid.uuid4().hex[:8].upper()}"
    _PROPOSAL_STORE[proposal_id] = {
        "proposal_id": proposal_id,
        "traveler_id": req.traveler_id,
        "flight_id": req.flight_id,
        "restaurant_id": req.restaurant_id,
        "reservation_time": req.reservation_time or (
            restaurant_obj.available_times[0] if restaurant_obj else None
        ),
        "party_size": req.party_size,
        "estimated_total_usd": round(total_usd, 2),
        "cancellation_summary": "; ".join(cancellation_notes),
    }

    return BookingProposalResult(
        proposal_id=proposal_id,
        estimated_total_usd=round(total_usd, 2),
        cancellation_summary="; ".join(cancellation_notes),
        next_action=(
            "Present the total cost and cancellation terms to the human traveler and ask for "
            "explicit approval before calling execute_confirmed_flight_booking or "
            "execute_confirmed_restaurant_reservation."
        ),
    ).model_dump()


def execute_confirmed_flight_booking(
    proposal_id: str,
    traveler_id: str,
    approval_token: str | None = None,
) -> dict[str, Any]:
    """Commit a staged flight booking ONLY after explicit Human-in-the-Loop approval.

    HIGH-STAKES ACTION: Protected by the HITL runtime hook (`enforce_hitl_confirmation`).
    Never fabricate or guess `approval_token`; wait until the human confirms the proposal.

    Args:
        proposal_id: Staged proposal identifier created by `create_pending_booking_proposal`.
        traveler_id: Pseudonymous traveler identifier matching the proposal.
        approval_token: Human-issued approval token authorizing the financial charge.

    Returns:
        A `ConfirmedBookingResult` receipt on success, or a `ToolErrorResponse` explaining
        why execution was halted and how to recover.
    """
    return _execute_confirmed_booking(
        proposal_id=proposal_id,
        traveler_id=traveler_id,
        approval_token=approval_token,
        booking_kind="flight",
    )


def execute_confirmed_restaurant_reservation(
    proposal_id: str,
    traveler_id: str,
    approval_token: str | None = None,
) -> dict[str, Any]:
    """Commit a staged restaurant table reservation ONLY after explicit HITL approval.

    HIGH-STAKES ACTION: Protected by the HITL runtime hook (`enforce_hitl_confirmation`)
    because venues may apply cancellation penalties.

    Args:
        proposal_id: Staged proposal identifier created by `create_pending_booking_proposal`.
        traveler_id: Pseudonymous traveler identifier matching the proposal.
        approval_token: Human-issued approval token authorizing the reservation.

    Returns:
        A `ConfirmedBookingResult` receipt on success, or a `ToolErrorResponse` with
        recovery instructions.
    """
    return _execute_confirmed_booking(
        proposal_id=proposal_id,
        traveler_id=traveler_id,
        approval_token=approval_token,
        booking_kind="restaurant",
    )


def _execute_confirmed_booking(
    *,
    proposal_id: str,
    traveler_id: str,
    approval_token: str | None,
    booking_kind: str,
) -> dict[str, Any]:
    """Shared execution logic using Secret Manager credentials (never hardcoded keys)."""
    try:
        req = ConfirmedBookingInput(
            proposal_id=proposal_id,
            traveler_id=traveler_id,
            approval_token=approval_token,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_BOOKING_INPUT",
            message=f"Booking confirmation input invalid: {exc.errors()[0]['msg']}",
            recovery_instructions="Provide valid proposal_id and traveler_id from the staged proposal.",
        ).model_dump()

    proposal = _PROPOSAL_STORE.get(req.proposal_id)
    if proposal is None:
        return ToolErrorResponse(
            error_code="PROPOSAL_NOT_FOUND",
            message=f"Proposal '{req.proposal_id}' does not exist or has expired.",
            recovery_instructions=(
                "Call create_pending_booking_proposal first and present the new proposal to the user."
            ),
        ).model_dump()

    if not req.approval_token:
        return ToolErrorResponse(
            error_code="HITL_APPROVAL_REQUIRED",
            message="Booking execution blocked: missing human approval token.",
            recovery_instructions=(
                "STOP and ask the human traveler to explicitly approve this booking. "
                "Do not retry until a valid approval_token is supplied by the user."
            ),
        ).model_dump()

    # Resolve partner API credential securely via Secret Manager (never hardcoded).
    settings = get_settings()
    partner_key = get_secret_manager().get_secret(
        settings.booking_partner_api_secret_name,
        allow_synthetic_default=not settings.secret_manager_enabled,
    )
    digest = hashlib.sha256(
        f"{req.proposal_id}:{req.approval_token}:{len(partner_key)}".encode()
    ).hexdigest()[:8].upper()

    return ConfirmedBookingResult(
        confirmation_code=f"VYG-{booking_kind[:3].upper()}-{digest}",
        proposal_id=req.proposal_id,
        charged_total_usd=proposal["estimated_total_usd"],
        summary=(
            f"Confirmed {booking_kind} booking for proposal {req.proposal_id} "
            f"(total ${proposal['estimated_total_usd']:.2f})."
        ),
    ).model_dump()
