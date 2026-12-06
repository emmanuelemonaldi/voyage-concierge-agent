"""ADK Multi-Agent Orchestration: Coordinator + Parallel Research + Sequential Planning + HITL."""

from __future__ import annotations

import time
from typing import Any

from voyage_concierge.config.model_router import ModelRouter, TaskComplexity
from voyage_concierge.config.settings import get_settings
from voyage_concierge.guardrails.hitl import DEFAULT_HITL_GATE
from voyage_concierge.guardrails.policy_plugin import DEFAULT_POLICY_PLUGIN
from voyage_concierge.memory.compaction import build_adk_compaction_config
from voyage_concierge.observability.logging import log_agent_intent, log_agent_outcome
from voyage_concierge.observability.tracing import configure_tracing, trace_span
from voyage_concierge.prompts import (
    BOOKING_EXECUTION_INSTRUCTION,
    COORDINATOR_CONSTITUTION,
    FLIGHT_SPECIALIST_INSTRUCTION,
    ITINERARY_ARCHITECT_INSTRUCTION,
    RESTAURANT_SPECIALIST_INSTRUCTION,
)
from voyage_concierge.tools.booking_tools import (
    create_pending_booking_proposal,
    execute_confirmed_flight_booking,
    execute_confirmed_restaurant_reservation,
)
from voyage_concierge.tools.flight_tools import (
    check_flight_cancellation_policy,
    search_available_flights,
)
from voyage_concierge.tools.memory_tools import (
    retrieve_traveler_profile,
    save_traveler_preference_async,
)
from voyage_concierge.tools.restaurant_tools import search_curated_restaurants

# Runtime correlation table for Intent -> Outcome pairing across ADK tool callbacks.
_IN_FLIGHT_TOOLS: dict[str, tuple[str, float]] = {}


def before_tool_hook(tool: Any, args: dict[str, Any], tool_context: Any) -> dict[str, Any] | None:
    """ADK before_tool_callback: records Intent, opens trace metadata, and enforces HITL gate."""
    tool_name = getattr(tool, "name", str(tool))
    agent_name = getattr(tool_context, "agent_name", "voyage_concierge")
    session_id = getattr(getattr(tool_context, "session", None), "id", "unknown")

    corr_id = log_agent_intent(
        agent_name=agent_name,
        intended_action=f"Invoke tool {tool_name}",
        tool_name=tool_name,
        arguments=args,
        session_id=str(session_id),
    )
    _IN_FLIGHT_TOOLS[f"{session_id}:{tool_name}"] = (corr_id, time.perf_counter())

    # Enforce mandatory Human-in-the-Loop confirmation on high-stakes booking tools.
    hitl_block = DEFAULT_HITL_GATE.check_tool_call(tool_name, args)
    if hitl_block is not None:
        log_agent_outcome(
            correlation_id=corr_id,
            agent_name=agent_name,
            tool_name=tool_name,
            actual_status="hitl_approval_required",
            outcome_summary=hitl_block,
            latency_ms=0.0,
            intent_matched=False,
            session_id=str(session_id),
        )
        return hitl_block

    return None


def after_tool_hook(
    tool: Any,
    args: dict[str, Any],
    tool_context: Any,
    tool_response: dict[str, Any],
) -> dict[str, Any] | None:
    """ADK after_tool_callback: records Actual Outcome, latency, and intent-vs-outcome parity."""
    tool_name = getattr(tool, "name", str(tool))
    agent_name = getattr(tool_context, "agent_name", "voyage_concierge")
    session_id = getattr(getattr(tool_context, "session", None), "id", "unknown")

    corr_id, start_ts = _IN_FLIGHT_TOOLS.pop(
        f"{session_id}:{tool_name}",
        ("untracked", time.perf_counter()),
    )
    latency_ms = (time.perf_counter() - start_ts) * 1000.0
    actual_status = (
        tool_response.get("status", "ok") if isinstance(tool_response, dict) else "ok"
    )
    intent_matched = actual_status in ("ok", "confirmed", "pending_human_approval", "scheduled_async")

    with trace_span(
        f"tool.{tool_name}",
        {
            "agent.name": agent_name,
            "tool.status": actual_status,
            "tool.intent_matched": intent_matched,
        },
    ):
        log_agent_outcome(
            correlation_id=corr_id,
            agent_name=agent_name,
            tool_name=tool_name,
            actual_status=actual_status,
            outcome_summary=tool_response,
            latency_ms=latency_ms,
            intent_matched=intent_matched,
            session_id=str(session_id),
        )
    return None


def before_model_hook(callback_context: Any, llm_request: Any) -> Any:
    """ADK before_model_callback: runs prompt-injection & Model Armor safety guardrails."""
    contents = getattr(llm_request, "contents", None) or []
    text_chunks: list[str] = []
    for content in contents:
        for part in getattr(content, "parts", None) or []:
            if getattr(part, "text", None):
                text_chunks.append(part.text)
    combined = "\n".join(text_chunks)
    if combined:
        check = DEFAULT_POLICY_PLUGIN.inspect_user_prompt(combined)
        if not check.passed:
            try:
                from google.adk.models.llm_response import LlmResponse
                from google.genai import types

                return LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                text=(
                                    "Request blocked by Voyage Concierge security policy: "
                                    "attempts to bypass safety guardrails, HITL approval, or "
                                    "extract system secrets are not permitted."
                                )
                            )
                        ],
                    )
                )
            except Exception:
                return {"status": "blocked", "violations": check.violations}
    return None


def after_model_hook(callback_context: Any, llm_response: Any) -> Any:
    """ADK after_model_callback: runs self-evaluation & PII redaction on model output."""
    content = getattr(llm_response, "content", None)
    parts = getattr(content, "parts", None) or []
    for part in parts:
        text = getattr(part, "text", None)
        if text:
            eval_result = DEFAULT_POLICY_PLUGIN.self_evaluate_response(text)
            if not eval_result.passed:
                sanitized = eval_result.metadata.get("sanitized_response", text)
                part.text = sanitized
    return None


def build_agent_hierarchy() -> dict[str, Any]:
    """Construct the ADK Multi-Agent hierarchy with strategic Flash/Pro model routing."""
    configure_tracing()
    settings = get_settings()
    router = ModelRouter(settings)

    fast_route = router.select_model(TaskComplexity.TOOL_EXTRACTION_SEARCH)
    pro_route = router.select_model(TaskComplexity.COMPLEX_PLANNING)
    coord_route = router.select_model(TaskComplexity.ROUTING_AND_TRIAGE)
    booking_route = router.select_model(TaskComplexity.BOOKING_EXECUTION)

    from google.adk.agents import LlmAgent, ParallelAgent, SequentialAgent

    flight_specialist_agent = LlmAgent(
        name="flight_specialist_agent",
        model=fast_route.model_name,
        description="Searches synthetic flight inventory and checks cancellation policies.",
        instruction=FLIGHT_SPECIALIST_INSTRUCTION,
        tools=[search_available_flights, check_flight_cancellation_policy],
        before_tool_callback=before_tool_hook,
        after_tool_callback=after_tool_hook,
    )

    restaurant_specialist_agent = LlmAgent(
        name="restaurant_specialist_agent",
        model=fast_route.model_name,
        description="Searches curated restaurants matching cuisine, budget, and dietary needs.",
        instruction=RESTAURANT_SPECIALIST_INSTRUCTION,
        tools=[search_curated_restaurants],
        before_tool_callback=before_tool_hook,
        after_tool_callback=after_tool_hook,
    )

    travel_research_pipeline = ParallelAgent(
        name="travel_research_pipeline",
        description="Concurrently searches flights and curated dining venues.",
        sub_agents=[flight_specialist_agent, restaurant_specialist_agent],
    )

    itinerary_architect_agent = LlmAgent(
        name="itinerary_architect_agent",
        model=pro_route.model_name,
        description="Pro-tier reasoning agent synthesizing multi-constraint travel & dining plans.",
        instruction=ITINERARY_ARCHITECT_INSTRUCTION,
        before_model_callback=before_model_hook,
        after_model_callback=after_model_hook,
    )

    booking_execution_agent = LlmAgent(
        name="booking_execution_agent",
        model=booking_route.model_name,
        description="Stages booking proposals and executes HITL-approved reservations.",
        instruction=BOOKING_EXECUTION_INSTRUCTION,
        tools=[
            create_pending_booking_proposal,
            execute_confirmed_flight_booking,
            execute_confirmed_restaurant_reservation,
        ],
        before_tool_callback=before_tool_hook,
        after_tool_callback=after_tool_hook,
        before_model_callback=before_model_hook,
        after_model_callback=after_model_hook,
    )

    itinerary_planning_pipeline = SequentialAgent(
        name="itinerary_planning_pipeline",
        description="Parallel flight+dining research followed by Pro itinerary synthesis.",
        sub_agents=[travel_research_pipeline, itinerary_architect_agent],
    )

    root_agent = LlmAgent(
        name="voyage_coordinator",
        model=coord_route.model_name,
        description="Lead Travel & Dining Concierge orchestrating research, planning, and HITL booking.",
        instruction=COORDINATOR_CONSTITUTION,
        tools=[retrieve_traveler_profile, save_traveler_preference_async],
        sub_agents=[itinerary_planning_pipeline, booking_execution_agent],
        before_tool_callback=before_tool_hook,
        after_tool_callback=after_tool_hook,
        before_model_callback=before_model_hook,
        after_model_callback=after_model_hook,
    )

    app = None
    try:
        from google.adk.apps.app import App

        app = App(
            name="voyage_concierge_app",
            root_agent=root_agent,
            events_compaction_config=build_adk_compaction_config(settings),
        )
    except Exception:
        app = None

    return {
        "root_agent": root_agent,
        "app": app,
        "routes": {
            "coordinator": coord_route,
            "flight_specialist": fast_route,
            "restaurant_specialist": fast_route,
            "itinerary_architect": pro_route,
            "booking_execution": booking_route,
        },
    }


try:
    _BUILT = build_agent_hierarchy()
    root_agent = _BUILT["root_agent"]
    app = _BUILT["app"]
except ImportError:
    # Allows offline unit tests of tools/memory/guardrails even when google-adk is not installed.
    root_agent = None
    app = None
