"""Strategic Model Routing: maps task complexity to the optimal Gemini model tier."""

from dataclasses import dataclass
from enum import Enum

from voyage_concierge.config.settings import Settings, get_settings


class TaskComplexity(str, Enum):
    """Task complexity tiers driving model selection."""

    ROUTING_AND_TRIAGE = "routing_and_triage"
    TOOL_EXTRACTION_SEARCH = "tool_extraction_search"
    COMPLEX_PLANNING = "complex_planning"
    POLICY_SELF_EVAL = "policy_self_eval"
    BOOKING_EXECUTION = "booking_execution"


@dataclass(frozen=True)
class ModelRouteDecision:
    """Auditable model selection decision for observability and cost control."""

    task_complexity: TaskComplexity
    model_name: str
    rationale: str


class ModelRouter:
    """Routes agent workloads between fast (Flash) and deep-reasoning (Pro) Gemini models."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def select_model(self, complexity: TaskComplexity) -> ModelRouteDecision:
        """Return the optimal Gemini model and rationale for a given task complexity."""
        if complexity in (
            TaskComplexity.ROUTING_AND_TRIAGE,
            TaskComplexity.TOOL_EXTRACTION_SEARCH,
            TaskComplexity.BOOKING_EXECUTION,
        ):
            return ModelRouteDecision(
                task_complexity=complexity,
                model_name=self._settings.fast_model,
                rationale=(
                    "Low-latency Flash tier selected for deterministic routing, "
                    "structured tool calling, or schema-bound booking execution."
                ),
            )

        return ModelRouteDecision(
            task_complexity=complexity,
            model_name=self._settings.reasoning_model,
            rationale=(
                "High-reasoning Pro tier selected for multi-constraint itinerary "
                "synthesis, budget trade-offs, and policy self-evaluation."
            ),
        )
