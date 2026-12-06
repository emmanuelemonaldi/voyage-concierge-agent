"""Flight search and policy inspection tools with strict schemas and guided error recovery."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from voyage_concierge.schemas import (
    FlightSearchInput,
    FlightSearchResult,
    ToolErrorResponse,
)
from voyage_concierge.tools.catalog import SUPPORTED_IATA_CODES, SYNTHETIC_FLIGHTS


def search_available_flights(
    origin_iata: str,
    destination_iata: str,
    departure_date: str,
    cabin_class: str = "economy",
    max_price_usd: float = 2500.0,
    nonstop_only: bool = False,
) -> dict[str, Any]:
    """Search synthetic flight inventory matching route, date, cabin class, and budget.

    Use this tool whenever the traveler asks for flight availability, fares, or schedules.
    All parameters are strictly validated via `FlightSearchInput` before querying inventory.

    Args:
        origin_iata: 3-letter IATA departure airport code (e.g., 'FCO', 'MXP', 'JFK').
        destination_iata: 3-letter IATA arrival airport code (e.g., 'CDG', 'NRT', 'LHR', 'BCN').
        departure_date: Departure date in strict ISO-8601 format (YYYY-MM-DD).
        cabin_class: Cabin tier; one of 'economy', 'premium_economy', or 'business'.
        max_price_usd: Maximum acceptable one-way fare in USD (must be > 0 and <= 10000).
        nonstop_only: When True, excludes connecting flights with 1 or more stops.

    Returns:
        A JSON-serializable dict matching `FlightSearchResult` on success, or
        `ToolErrorResponse` with explicit recovery instructions if parameters are invalid
        or no flights match the given constraints.
    """
    try:
        query = FlightSearchInput(
            origin_iata=origin_iata,
            destination_iata=destination_iata,
            departure_date=departure_date,
            cabin_class=cabin_class,  # type: ignore[arg-type]
            max_price_usd=max_price_usd,
            nonstop_only=nonstop_only,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_FLIGHT_SEARCH_INPUT",
            message=f"Flight search parameters failed schema validation: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Verify that origin_iata and destination_iata are 3-letter IATA codes, "
                "departure_date uses YYYY-MM-DD format, cabin_class is one of "
                "'economy', 'premium_economy', or 'business', and max_price_usd is positive."
            ),
            suggested_alternatives=sorted(SUPPORTED_IATA_CODES),
        ).model_dump()

    if query.origin_iata == query.destination_iata:
        return ToolErrorResponse(
            error_code="SAME_ORIGIN_AND_DESTINATION",
            message=f"Origin ({query.origin_iata}) and destination cannot be identical.",
            recovery_instructions="Ask the traveler to clarify their destination airport code.",
        ).model_dump()

    if (
        query.origin_iata not in SUPPORTED_IATA_CODES
        or query.destination_iata not in SUPPORTED_IATA_CODES
    ):
        return ToolErrorResponse(
            error_code="UNSUPPORTED_AIRPORT_CODE",
            message=(
                f"Route {query.origin_iata}->{query.destination_iata} is outside the "
                "synthetic demo network."
            ),
            recovery_instructions=(
                "Inform the traveler which demo airports are available and offer to search "
                "one of the supported routes instead."
            ),
            suggested_alternatives=sorted(SUPPORTED_IATA_CODES),
        ).model_dump()

    matches = [
        f
        for f in SYNTHETIC_FLIGHTS
        if f.origin_iata == query.origin_iata
        and f.destination_iata == query.destination_iata
        and f.cabin_class == query.cabin_class
        and f.price_usd <= query.max_price_usd
        and (not query.nonstop_only or f.stops == 0)
        and f.seats_remaining > 0
    ]

    if not matches:
        route_flights = [
            f
            for f in SYNTHETIC_FLIGHTS
            if f.origin_iata == query.origin_iata
            and f.destination_iata == query.destination_iata
        ]
        alternatives = [
            f"{f.flight_id} ({f.cabin_class}, ${f.price_usd:.0f}, date {f.departure_date})"
            for f in route_flights
        ]
        return ToolErrorResponse(
            error_code="NO_MATCHING_FLIGHTS",
            message=(
                f"No {query.cabin_class} flights found for {query.origin_iata}->{query.destination_iata} "
                f"under ${query.max_price_usd:.0f}."
            ),
            recovery_instructions=(
                "Retry search_available_flights with a higher max_price_usd or a different "
                "cabin_class from suggested_alternatives, or ask the traveler to adjust budget."
            ),
            suggested_alternatives=alternatives,
        ).model_dump()

    return FlightSearchResult(
        query_summary=(
            f"{query.origin_iata}->{query.destination_iata} on {query.departure_date} "
            f"({query.cabin_class}, <= ${query.max_price_usd:.0f})"
        ),
        total_matches=len(matches),
        flights=matches,
    ).model_dump()


def check_flight_cancellation_policy(flight_id: str) -> dict[str, Any]:
    """Retrieve refundability and cancellation fee rules for a specific flight ID.

    Always invoke this tool before proposing a high-value flight booking so the traveler
    receives accurate refundability terms during Human-in-the-Loop confirmation.

    Args:
        flight_id: Exact flight identifier returned by `search_available_flights`
            (e.g., 'FLT-FCO-CDG-101').

    Returns:
        A dict detailing refundability, cancellation fee, and change rules, or a
        `ToolErrorResponse` with recovery instructions if `flight_id` is unknown.
    """
    flight = next((f for f in SYNTHETIC_FLIGHTS if f.flight_id == flight_id), None)
    if flight is None:
        return ToolErrorResponse(
            error_code="FLIGHT_NOT_FOUND",
            message=f"Flight ID '{flight_id}' does not exist in inventory.",
            recovery_instructions=(
                "Call search_available_flights first and pass an exact flight_id "
                "from the returned results."
            ),
            suggested_alternatives=[f.flight_id for f in SYNTHETIC_FLIGHTS[:4]],
        ).model_dump()

    return {
        "status": "ok",
        "flight_id": flight.flight_id,
        "carrier": flight.carrier,
        "refundable": flight.refundable,
        "cancellation_fee_usd": 0.0 if flight.refundable else round(flight.price_usd * 0.25, 2),
        "policy_summary": (
            "Full refund available up to 24 hours before departure."
            if flight.refundable
            else "Non-refundable fare; 25% cancellation fee applies after booking confirmation."
        ),
    }
