"""Strict Pydantic v2 JSON schemas constraining LLM tool inputs and outputs."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ToolErrorResponse(BaseModel):
    """Structured error payload returning actionable recovery instructions to the LLM."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["error"] = "error"
    error_code: str = Field(..., description="Machine-readable error code.")
    message: str = Field(..., description="Human-readable explanation of what failed.")
    recovery_instructions: str = Field(
        ...,
        description="Explicit step-by-step guidance telling the LLM how to recover or re-query.",
    )
    suggested_alternatives: list[str] = Field(
        default_factory=list,
        description="Optional alternative parameters, dates, or cities the agent can try.",
    )


class FlightSearchInput(BaseModel):
    """Strict input schema for searching synthetic flight inventory."""

    model_config = ConfigDict(extra="forbid")

    origin_iata: str = Field(
        ...,
        min_length=3,
        max_length=3,
        pattern=r"^[A-Za-z]{3}$",
        description="3-letter IATA departure airport code (e.g., 'FCO', 'MXP', 'LHR', 'JFK').",
    )
    destination_iata: str = Field(
        ...,
        min_length=3,
        max_length=3,
        pattern=r"^[A-Za-z]{3}$",
        description="3-letter IATA arrival airport code (e.g., 'CDG', 'NRT', 'LHR', 'BCN').",
    )
    departure_date: str = Field(
        ...,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="ISO-8601 departure date in YYYY-MM-DD format.",
    )
    cabin_class: Literal["economy", "premium_economy", "business"] = Field(
        default="economy",
        description="Desired cabin class.",
    )
    max_price_usd: float = Field(
        default=2500.0,
        gt=0.0,
        le=10000.0,
        description="Maximum acceptable one-way ticket price in USD.",
    )
    nonstop_only: bool = Field(
        default=False,
        description="If true, only return direct nonstop flights.",
    )

    @field_validator("origin_iata", "destination_iata")
    @classmethod
    def uppercase_iata(cls, v: str) -> str:
        return v.upper()

    @field_validator("departure_date")
    @classmethod
    def validate_iso_date(cls, v: str) -> str:
        date.fromisoformat(v)
        return v


class FlightOption(BaseModel):
    """Single flight option returned by the synthetic flight inventory."""

    model_config = ConfigDict(extra="forbid")

    flight_id: str = Field(..., description="Unique synthetic flight identifier.")
    carrier: str = Field(..., description="Synthetic airline carrier name.")
    origin_iata: str
    destination_iata: str
    departure_date: str
    departure_time_local: str
    arrival_time_local: str
    duration_minutes: int = Field(..., gt=0)
    stops: int = Field(..., ge=0)
    cabin_class: Literal["economy", "premium_economy", "business"]
    price_usd: float = Field(..., gt=0)
    refundable: bool
    seats_remaining: int = Field(..., ge=0)


class FlightSearchResult(BaseModel):
    """Structured output schema for flight searches."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    query_summary: str
    total_matches: int = Field(..., ge=0)
    flights: list[FlightOption]


class RestaurantSearchInput(BaseModel):
    """Strict input schema for searching curated restaurants."""

    model_config = ConfigDict(extra="forbid")

    city: str = Field(
        ...,
        min_length=2,
        max_length=60,
        description="Destination city name (e.g., 'Paris', 'Tokyo', 'London', 'Barcelona').",
    )
    cuisine: str | None = Field(
        default=None,
        max_length=40,
        description="Optional cuisine filter (e.g., 'French', 'Japanese', 'Italian', 'Mediterranean').",
    )
    dietary_requirements: list[
        Literal["vegetarian", "vegan", "gluten_free", "halal", "nut_free"]
    ] = Field(
        default_factory=list,
        description="List of mandatory dietary accommodations.",
    )
    party_size: int = Field(
        default=2,
        ge=1,
        le=12,
        description="Number of diners (1 to 12).",
    )
    max_price_per_person_usd: float = Field(
        default=150.0,
        gt=10.0,
        le=1000.0,
        description="Maximum average dinner price per guest in USD.",
    )


class RestaurantOption(BaseModel):
    """Single curated restaurant option."""

    model_config = ConfigDict(extra="forbid")

    restaurant_id: str
    name: str
    city: str
    neighborhood: str
    cuisine: str
    rating: float = Field(..., ge=1.0, le=5.0)
    avg_price_per_person_usd: float = Field(..., gt=0)
    dietary_options: list[str]
    cancellation_fee_usd: float = Field(..., ge=0)
    available_times: list[str]


class RestaurantSearchResult(BaseModel):
    """Structured output schema for restaurant searches."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    city: str
    total_matches: int = Field(..., ge=0)
    restaurants: list[RestaurantOption]


class BookingProposalInput(BaseModel):
    """Input schema for staging a non-binding booking proposal before HITL approval."""

    model_config = ConfigDict(extra="forbid")

    traveler_id: str = Field(..., min_length=2, max_length=64)
    flight_id: str | None = Field(default=None, description="Selected synthetic flight_id.")
    restaurant_id: str | None = Field(default=None, description="Selected synthetic restaurant_id.")
    reservation_time: str | None = Field(
        default=None,
        description="Requested dining time (e.g., '20:00').",
    )
    party_size: int = Field(default=2, ge=1, le=12)


class BookingProposalResult(BaseModel):
    """Non-binding proposal awaiting explicit human confirmation."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["pending_human_approval"] = "pending_human_approval"
    proposal_id: str
    estimated_total_usd: float = Field(..., ge=0)
    cancellation_summary: str
    requires_human_confirmation: Literal[True] = True
    next_action: str


class ConfirmedBookingInput(BaseModel):
    """High-stakes booking execution schema requiring an explicit HITL approval token."""

    model_config = ConfigDict(extra="forbid")

    proposal_id: str = Field(..., min_length=4, description="Staged proposal_id to commit.")
    traveler_id: str = Field(..., min_length=2, max_length=64)
    approval_token: str | None = Field(
        default=None,
        description=(
            "Human-signed confirmation token returned after explicit user approval. "
            "Must NEVER be fabricated by the LLM."
        ),
    )


class ConfirmedBookingResult(BaseModel):
    """Structured receipt for a human-approved booking."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["confirmed"] = "confirmed"
    confirmation_code: str
    proposal_id: str
    charged_total_usd: float = Field(..., ge=0)
    summary: str


class TravelerPreferenceInput(BaseModel):
    """Schema for asynchronous traveler preference persistence."""

    model_config = ConfigDict(extra="forbid")

    traveler_id: str = Field(..., min_length=2, max_length=64)
    seat_preference: Literal["window", "aisle", "no_preference"] | None = None
    dietary_requirements: list[str] = Field(default_factory=list)
    preferred_cabin: Literal["economy", "premium_economy", "business"] | None = None
    max_flight_budget_usd: float | None = Field(default=None, gt=0)
    notes: str | None = Field(default=None, max_length=500)


class ItineraryPlanOutput(BaseModel):
    """Structured final itinerary synthesized by the Pro reasoning agent."""

    model_config = ConfigDict(extra="forbid")

    destination_city: str
    recommended_flight_id: str | None = None
    recommended_restaurant_id: str | None = None
    estimated_total_usd: float = Field(..., ge=0)
    rationale: str
    warnings: list[str] = Field(default_factory=list)
    requires_human_approval: bool = True


class SelfEvalResult(BaseModel):
    """Output of the self-evaluation guardrail before returning a response."""

    model_config = ConfigDict(extra="forbid")

    passed: bool
    violations: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
