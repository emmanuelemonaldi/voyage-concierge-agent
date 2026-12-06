"""Curated restaurant search tool with strict dietary filtering and guided errors."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from voyage_concierge.schemas import (
    RestaurantSearchInput,
    RestaurantSearchResult,
    ToolErrorResponse,
)
from voyage_concierge.tools.catalog import SYNTHETIC_RESTAURANTS


def search_curated_restaurants(
    city: str,
    cuisine: str | None = None,
    dietary_requirements: list[str] | None = None,
    party_size: int = 2,
    max_price_per_person_usd: float = 150.0,
) -> dict[str, Any]:
    """Search curated dining venues by city, cuisine, dietary needs, and per-person budget.

    Use this tool when recommending or booking dinner reservations at the traveler's
    destination. Dietary filters are applied strictly (all requested dietary flags must
    be supported by the venue).

    Args:
        city: Destination city name (e.g., 'Paris', 'Tokyo', 'London', 'Barcelona').
        cuisine: Optional cuisine style filter (e.g., 'French', 'Japanese', 'Mediterranean').
        dietary_requirements: Optional list of dietary needs chosen from
            ['vegetarian', 'vegan', 'gluten_free', 'halal', 'nut_free'].
        party_size: Number of guests in the dining party (integer from 1 to 12).
        max_price_per_person_usd: Maximum average cost per guest in USD (> 10 and <= 1000).

    Returns:
        A JSON-serializable dict matching `RestaurantSearchResult` on success, or
        `ToolErrorResponse` with recovery instructions if inputs fail validation or
        no venues satisfy all filters.
    """
    try:
        query = RestaurantSearchInput(
            city=city,
            cuisine=cuisine,
            dietary_requirements=dietary_requirements or [],  # type: ignore[arg-type]
            party_size=party_size,
            max_price_per_person_usd=max_price_per_person_usd,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_RESTAURANT_SEARCH_INPUT",
            message=f"Restaurant search failed validation: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Ensure party_size is between 1 and 12, max_price_per_person_usd is > 10, "
                "and dietary_requirements only uses: vegetarian, vegan, gluten_free, halal, nut_free."
            ),
        ).model_dump()

    available_cities = sorted({r.city for r in SYNTHETIC_RESTAURANTS})
    city_matches = [
        r for r in SYNTHETIC_RESTAURANTS if r.city.lower() == query.city.strip().lower()
    ]
    if not city_matches:
        return ToolErrorResponse(
            error_code="CITY_NOT_COVERED",
            message=f"No curated restaurants found for city '{query.city}'.",
            recovery_instructions=(
                "Inform the traveler that the synthetic dining guide covers the cities listed "
                "in suggested_alternatives and offer to search one of them."
            ),
            suggested_alternatives=available_cities,
        ).model_dump()

    filtered = [
        r
        for r in city_matches
        if (query.cuisine is None or r.cuisine.lower() == query.cuisine.strip().lower())
        and r.avg_price_per_person_usd <= query.max_price_per_person_usd
        and all(req in r.dietary_options for req in query.dietary_requirements)
    ]

    if not filtered:
        alternatives = [
            f"{r.name} ({r.cuisine}, ${r.avg_price_per_person_usd:.0f}/pp, options={r.dietary_options})"
            for r in city_matches
        ]
        return ToolErrorResponse(
            error_code="NO_MATCHING_RESTAURANTS",
            message=(
                f"No venues in {query.city} matched cuisine={query.cuisine}, "
                f"budget<=${query.max_price_per_person_usd:.0f}/pp, dietary={query.dietary_requirements}."
            ),
            recovery_instructions=(
                "Relax either the cuisine filter or increase max_price_per_person_usd and "
                "retry search_curated_restaurants, or present the closest venues from suggested_alternatives."
            ),
            suggested_alternatives=alternatives,
        ).model_dump()

    return RestaurantSearchResult(
        city=city_matches[0].city,
        total_matches=len(filtered),
        restaurants=filtered,
    ).model_dump()
