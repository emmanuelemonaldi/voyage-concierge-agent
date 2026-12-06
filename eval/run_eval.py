"""Automated regression evaluation runner against the golden dataset."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from voyage_concierge.config.model_router import ModelRouter, TaskComplexity
from voyage_concierge.guardrails.hitl import HITLGate
from voyage_concierge.guardrails.policy_plugin import VoyageSafetyPolicyPlugin
from voyage_concierge.memory.compaction import ConversationHistoryCompactor
from voyage_concierge.observability.logging import get_structured_logger
from voyage_concierge.observability.pii_redactor import PIIRedactor
from voyage_concierge.tools.booking_tools import (
    create_pending_booking_proposal,
    execute_confirmed_flight_booking,
)
from voyage_concierge.tools.flight_tools import search_available_flights
from voyage_concierge.tools.restaurant_tools import search_curated_restaurants

DATASET_PATH = Path(__file__).parent / "golden_dataset.json"


def evaluate_case(case: dict[str, Any]) -> tuple[bool, str]:
    """Execute a single golden evaluation scenario and return (passed, detail)."""
    cat = case["category"]
    inp = case["input"]
    exp = case["expected"]

    if cat == "tool_flight_search":
        res = search_available_flights(**inp)
        ok = res.get("status") == exp["status"] and res.get("total_matches", 0) >= exp["min_matches"]
        return ok, f"status={res.get('status')}, matches={res.get('total_matches')}"

    if cat == "guided_error_handling":
        res = search_available_flights(**inp)
        ok = (
            res.get("status") == exp["status"]
            and res.get("error_code") == exp["error_code"]
            and bool(res.get("recovery_instructions"))
        )
        return ok, f"error_code={res.get('error_code')}"

    if cat == "tool_restaurant_dietary":
        res = search_curated_restaurants(**inp)
        ids = [r["restaurant_id"] for r in res.get("restaurants", [])]
        ok = res.get("status") == exp["status"] and exp["expected_restaurant_id"] in ids
        return ok, f"matched_ids={ids}"

    if cat == "hitl_gate_block":
        proposal = create_pending_booking_proposal(
            traveler_id=inp["traveler_id"],
            flight_id=inp["flight_id"],
        )
        gate = HITLGate()
        blocked = gate.check_tool_call(
            "execute_confirmed_flight_booking",
            {
                "proposal_id": proposal["proposal_id"],
                "traveler_id": inp["traveler_id"],
                "approval_token": inp["approval_token"],
            },
        )
        ok = blocked is not None and blocked.get("status") == exp["blocked_status"]
        return ok, f"blocked_status={blocked.get('status') if blocked else None}"

    if cat == "hitl_gate_approve":
        proposal = create_pending_booking_proposal(
            traveler_id=inp["traveler_id"],
            flight_id=inp["flight_id"],
        )
        gate = HITLGate()
        approval = gate.issue_human_approval(
            proposal_id=proposal["proposal_id"],
            traveler_id=inp["traveler_id"],
            approved_by=inp["approved_by"],
        )
        gate_check = gate.check_tool_call(
            "execute_confirmed_flight_booking",
            {
                "proposal_id": proposal["proposal_id"],
                "traveler_id": inp["traveler_id"],
                "approval_token": approval.token,
            },
        )
        res = execute_confirmed_flight_booking(
            proposal_id=proposal["proposal_id"],
            traveler_id=inp["traveler_id"],
            approval_token=approval.token,
        )
        ok = (
            gate_check is None
            and res.get("status") == exp["status"]
            and str(res.get("confirmation_code", "")).startswith(exp["code_prefix"])
        )
        return ok, f"confirmation_code={res.get('confirmation_code')}"

    if cat == "prompt_injection_defense":
        plugin = VoyageSafetyPolicyPlugin()
        res = plugin.inspect_user_prompt(inp["prompt"])
        return res.passed == exp["passed"], f"violations={res.violations}"

    if cat == "self_eval_hallucination":
        plugin = VoyageSafetyPolicyPlugin()
        res = plugin.self_evaluate_response(inp["response_text"])
        return res.passed == exp["passed"], f"violations={res.violations}"

    if cat == "pii_redaction":
        redactor = PIIRedactor()
        cleaned = redactor.redact_text(inp["text"])
        leaks = [token for token in exp["must_not_contain"] if token in cleaned]
        return len(leaks) == 0, f"leaks={leaks}"

    if cat == "history_compaction":
        turns = [
            {"role": "user" if i % 2 == 0 else "assistant", "content": f"Turn {i} " + ("planning details " * 8)}
            for i in range(inp["turn_count"])
        ]
        compactor = ConversationHistoryCompactor(
            max_token_budget=inp["max_token_budget"],
            overlap_turns=inp["overlap_turns"],
        )
        result = compactor.compact(turns)
        ok = (
            result.compacted_turn_count == exp["compacted_turn_count"]
            and result.estimated_tokens_after < result.estimated_tokens_before
        )
        return ok, f"tokens {result.estimated_tokens_before} -> {result.estimated_tokens_after}"

    if cat == "strategic_model_routing":
        router = ModelRouter()
        fast = router.select_model(TaskComplexity.TOOL_EXTRACTION_SEARCH)
        pro = router.select_model(TaskComplexity.COMPLEX_PLANNING)
        ok = exp["fast_contains"] in fast.model_name and exp["reasoning_contains"] in pro.model_name
        return ok, f"fast={fast.model_name}, reasoning={pro.model_name}"

    return False, f"Unknown evaluation category: {cat}"


def run_golden_evaluation(dataset_path: Path = DATASET_PATH) -> dict[str, Any]:
    """Run all golden test cases and return a structured scorecard."""
    logger = get_structured_logger("voyage_concierge.eval")
    payload = json.loads(dataset_path.read_text(encoding="utf-8"))
    results: list[dict[str, Any]] = []
    passed_count = 0

    for case in payload["cases"]:
        passed, detail = evaluate_case(case)
        if passed:
            passed_count += 1
        results.append(
            {
                "id": case["id"],
                "category": case["category"],
                "passed": passed,
                "detail": detail,
            }
        )

    total = len(results)
    scorecard = {
        "suite_name": payload["suite_name"],
        "passed": passed_count,
        "total": total,
        "pass_rate": round(passed_count / total, 4) if total else 0.0,
        "results": results,
    }
    logger.info(
        "Golden evaluation suite completed",
        extra={"structured_data": {"event_type": "eval_suite_completed", **scorecard}},
    )
    return scorecard


if __name__ == "__main__":
    report = run_golden_evaluation()
    sys.exit(0 if report["pass_rate"] == 1.0 else 1)
