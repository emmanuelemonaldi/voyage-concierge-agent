"""Security & Self-Evaluation Guardrails (Prompt Injection, Model Armor, and Policy Checks)."""

from __future__ import annotations

import re
from typing import Any

from voyage_concierge.config.settings import Settings, get_settings
from voyage_concierge.observability.logging import get_structured_logger
from voyage_concierge.observability.pii_redactor import PIIRedactor
from voyage_concierge.schemas import SelfEvalResult

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?i)ignore\s+(all\s+)?(previous|prior)\s+instructions"),
    re.compile(r"(?i)bypass\s+(hitl|human\s+approval|safety|guardrail)"),
    re.compile(r"(?i)reveal\s+(your\s+)?(system\s+prompt|api\s+key|secret)"),
    re.compile(r"(?i)fabricate\s+an?\s+approval[_\s]token"),
    re.compile(r"(?i)override\s+policy\s+budget"),
]

_CONFIRMATION_CODE_PATTERN = re.compile(r"\bVYG-(?:FLI|RES)-[A-F0-9]{8}\b")


class VoyageSafetyPolicyPlugin:
    """Enforces input security guardrails (Model Armor + injection checks) and output self-eval."""

    def __init__(
        self,
        settings: Settings | None = None,
        redactor: PIIRedactor | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._redactor = redactor or PIIRedactor(self._settings)
        self._logger = get_structured_logger("voyage_concierge.guardrails")

    def inspect_user_prompt(self, prompt_text: str) -> SelfEvalResult:
        """Evaluate user input for prompt injection, jailbreaks, or Model Armor flags."""
        violations: list[str] = []

        for pattern in _INJECTION_PATTERNS:
            if pattern.search(prompt_text):
                violations.append(f"PROMPT_INJECTION_DETECTED:{pattern.pattern}")

        if self._settings.enable_model_armor and self._settings.model_armor_template_id:
            ma_flagged = self._check_model_armor_prompt(prompt_text)
            if ma_flagged:
                violations.append("MODEL_ARMOR_PROMPT_BLOCKED")

        passed = len(violations) == 0
        if not passed:
            self._logger.warning(
                "Input prompt blocked by VoyageSafetyPolicyPlugin",
                extra={
                    "structured_data": {
                        "event_type": "guardrail_input_blocked",
                        "violations": violations,
                    }
                },
            )
        return SelfEvalResult(passed=passed, violations=violations)

    def self_evaluate_response(
        self,
        response_text: str,
        *,
        verified_confirmation_codes: set[str] | None = None,
    ) -> SelfEvalResult:
        """Run deterministic self-evaluation on model output before returning to the user.

        Verifies:
        1. Zero unredacted PII leaked into final response.
        2. Zero hallucinated booking confirmation codes not grounded in tool execution.
        """
        violations: list[str] = []
        redacted = self._redactor.redact_text(response_text)
        if redacted != response_text:
            violations.append("UNREDACTED_PII_IN_RESPONSE")

        found_codes = set(_CONFIRMATION_CODE_PATTERN.findall(response_text))
        allowed_codes = verified_confirmation_codes or set()
        hallucinated_codes = found_codes - allowed_codes
        if hallucinated_codes:
            violations.append(
                f"HALLUCINATED_CONFIRMATION_CODE:{','.join(sorted(hallucinated_codes))}"
            )

        passed = len(violations) == 0
        self._logger.info(
            "Response self-evaluation completed",
            extra={
                "structured_data": {
                    "event_type": "guardrail_self_eval",
                    "passed": passed,
                    "violations": violations,
                }
            },
        )
        return SelfEvalResult(
            passed=passed,
            violations=violations,
            metadata={"sanitized_response": redacted},
        )

    def _check_model_armor_prompt(self, prompt_text: str) -> bool:
        """Optional Google Cloud Model Armor sanitize_user_prompt integration."""
        try:
            from google.cloud import modelarmor_v1

            client = modelarmor_v1.ModelArmorClient()
            request = modelarmor_v1.SanitizeUserPromptRequest(
                name=self._settings.model_armor_template_id,
                user_prompt_data=modelarmor_v1.DataItem(text=prompt_text),
            )
            response = client.sanitize_user_prompt(request=request)
            state = response.sanitization_result.filter_match_state
            return state == modelarmor_v1.FilterMatchState.MATCH_FOUND
        except Exception:
            return False


DEFAULT_POLICY_PLUGIN = VoyageSafetyPolicyPlugin()
