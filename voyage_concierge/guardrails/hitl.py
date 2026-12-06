"""Explicit Human-in-the-Loop (HITL) approval gate for high-stakes booking actions."""

from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass
from typing import Any

from voyage_concierge.observability.logging import get_structured_logger
from voyage_concierge.tools.booking_tools import get_staged_proposal

HIGH_STAKES_TOOLS: frozenset[str] = frozenset(
    {
        "execute_confirmed_flight_booking",
        "execute_confirmed_restaurant_reservation",
    }
)


@dataclass(frozen=True)
class HITLApprovalRecord:
    """Signed human approval token bound to a specific proposal_id and traveler_id."""

    token: str
    proposal_id: str
    traveler_id: str
    approved_by: str
    issued_at_epoch: float
    expires_at_epoch: float


class HITLGate:
    """Enforces mandatory human confirmation before high-stakes tool execution."""

    def __init__(self, signing_salt: str = "voyage-hitl-session-salt") -> None:
        self._signing_salt = signing_salt
        self._approvals: dict[str, HITLApprovalRecord] = {}
        self._logger = get_structured_logger("voyage_concierge.hitl")

    def issue_human_approval(
        self,
        *,
        proposal_id: str,
        traveler_id: str,
        approved_by: str,
        ttl_seconds: int = 900,
    ) -> HITLApprovalRecord:
        """Issue a cryptographic approval token after explicit human confirmation."""
        now = time.time()
        payload = f"{proposal_id}:{traveler_id}:{approved_by}:{int(now)}"
        sig = hmac.new(
            self._signing_salt.encode("utf-8"),
            payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:16].upper()
        token = f"HITL-APR-{sig}"
        record = HITLApprovalRecord(
            token=token,
            proposal_id=proposal_id,
            traveler_id=traveler_id,
            approved_by=approved_by,
            issued_at_epoch=now,
            expires_at_epoch=now + ttl_seconds,
        )
        self._approvals[token] = record
        self._logger.info(
            "Human-in-the-Loop approval token issued",
            extra={
                "structured_data": {
                    "event_type": "hitl_approval_granted",
                    "proposal_id": proposal_id,
                    "traveler_id": traveler_id,
                    "approved_by": approved_by,
                }
            },
        )
        return record

    def validate_token(
        self,
        *,
        token: str | None,
        proposal_id: str | None,
        traveler_id: str | None,
    ) -> tuple[bool, str]:
        """Verify that a human approval token exists, matches the proposal, and is unexpired."""
        if not token:
            return False, "Missing human approval token."
        record = self._approvals.get(token)
        if record is None:
            return False, "Invalid or unrecognized human approval token."
        if time.time() > record.expires_at_epoch:
            return False, "Human approval token has expired; request fresh confirmation."
        if proposal_id and record.proposal_id != proposal_id:
            return False, "Approval token does not match the requested proposal_id."
        if traveler_id and record.traveler_id != traveler_id:
            return False, "Approval token does not match the requested traveler_id."
        return True, "Approved"

    def check_tool_call(
        self,
        tool_name: str,
        tool_args: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Return a blocking HITL pause payload if a high-stakes tool lacks valid approval.

        Returns `None` when execution is permitted to proceed.
        """
        if tool_name not in HIGH_STAKES_TOOLS:
            return None

        proposal_id = tool_args.get("proposal_id")
        traveler_id = tool_args.get("traveler_id")
        token = tool_args.get("approval_token")

        is_valid, reason = self.validate_token(
            token=token,
            proposal_id=proposal_id,
            traveler_id=traveler_id,
        )
        if is_valid:
            return None

        proposal = get_staged_proposal(proposal_id) if proposal_id else None
        self._logger.warning(
            f"HITL gate halted high-stakes tool {tool_name}",
            extra={
                "structured_data": {
                    "event_type": "hitl_execution_halted",
                    "tool_name": tool_name,
                    "proposal_id": proposal_id,
                    "reason": reason,
                }
            },
        )
        return {
            "status": "hitl_approval_required",
            "blocked_tool": tool_name,
            "reason": reason,
            "proposal_id": proposal_id,
            "estimated_total_usd": proposal["estimated_total_usd"] if proposal else None,
            "cancellation_summary": proposal["cancellation_summary"] if proposal else None,
            "recovery_instructions": (
                "HALT execution. Present the proposal cost and cancellation terms to the human "
                "traveler and wait for an explicit HITL approval token before retrying."
            ),
        }


DEFAULT_HITL_GATE = HITLGate()
