"""Structured JSON logging with PII scrubbing and explicit Intent vs. Outcome capture."""

from __future__ import annotations

import json
import logging
import sys
import uuid
from datetime import datetime, timezone
from typing import Any

from voyage_concierge.config.settings import get_settings
from voyage_concierge.observability.pii_redactor import PIIRedactor
from voyage_concierge.observability.tracing import current_trace_ids


class CloudStructuredJsonFormatter(logging.Formatter):
    """Formats every log record as Google Cloud Logging-compatible JSON with PII redaction."""

    def __init__(self, redactor: PIIRedactor | None = None) -> None:
        super().__init__()
        self._redactor = redactor or PIIRedactor()

    def format(self, record: logging.LogRecord) -> str:
        trace_id, span_id = current_trace_ids()
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "message": self._redactor.redact_text(record.getMessage()),
            "trace_id": trace_id,
            "span_id": span_id,
        }
        structured_extra = getattr(record, "structured_data", None)
        if isinstance(structured_extra, dict):
            payload.update(self._redactor.redact_payload(structured_extra))

        if record.exc_info:
            payload["exception"] = self._redactor.redact_text(
                self.formatException(record.exc_info)
            )

        return json.dumps(payload, default=str)


def get_structured_logger(name: str = "voyage_concierge") -> logging.Logger:
    """Return a logger configured with CloudStructuredJsonFormatter (never uses print)."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(CloudStructuredJsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(getattr(logging, get_settings().log_level.upper(), logging.INFO))
        logger.propagate = False
    return logger


def log_agent_intent(
    *,
    agent_name: str,
    intended_action: str,
    tool_name: str,
    arguments: dict[str, Any],
    session_id: str = "unknown",
    correlation_id: str | None = None,
) -> str:
    """Explicitly record the agent's INTENDED action before tool execution."""
    corr_id = correlation_id or uuid.uuid4().hex[:12]
    logger = get_structured_logger()
    logger.info(
        f"Agent intent recorded for {tool_name}",
        extra={
            "structured_data": {
                "event_type": "agent_intent",
                "correlation_id": corr_id,
                "agent_name": agent_name,
                "session_id": session_id,
                "intended_action": intended_action,
                "tool_name": tool_name,
                "intended_arguments": arguments,
            }
        },
    )
    return corr_id


def log_agent_outcome(
    *,
    correlation_id: str,
    agent_name: str,
    tool_name: str,
    actual_status: str,
    outcome_summary: Any,
    latency_ms: float,
    intent_matched: bool,
    session_id: str = "unknown",
) -> None:
    """Explicitly record the ACTUAL outcome after tool execution and compare against intent."""
    logger = get_structured_logger()
    level = logging.INFO if actual_status in ("ok", "confirmed", "pending_human_approval") else logging.WARNING
    logger.log(
        level,
        f"Agent outcome recorded for {tool_name} ({actual_status})",
        extra={
            "structured_data": {
                "event_type": "agent_outcome",
                "correlation_id": correlation_id,
                "agent_name": agent_name,
                "session_id": session_id,
                "tool_name": tool_name,
                "actual_status": actual_status,
                "outcome_summary": outcome_summary,
                "latency_ms": round(latency_ms, 2),
                "intent_matched": intent_matched,
            }
        },
    )
