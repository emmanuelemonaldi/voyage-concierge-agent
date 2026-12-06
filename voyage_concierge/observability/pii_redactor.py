"""Active PII redaction pipeline using Google Cloud DLP with deterministic regex fallback."""

from __future__ import annotations

import re
from typing import Any

from voyage_concierge.config.settings import Settings, get_settings

# Deterministic high-precision scrubbing patterns for local execution & defense-in-depth.
_PII_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Credit card numbers (13-19 digits with optional spaces or hyphens)
    (re.compile(r"\b(?:\d[ -]*?){13,19}\b"), "[REDACTED_CREDIT_CARD]"),
    # US SSN pattern
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    # Passport numbers (explicit label + alphanumeric 6-9 chars)
    (
        re.compile(r"(?i)\b(passport(?:\s*(?:no|num|number|#))?\s*[:=]?\s*)([A-Z0-9]{6,9})\b"),
        r"\1[REDACTED_PASSPORT]",
    ),
    # Email addresses
    (
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    # International / local phone numbers
    (
        re.compile(r"(?<!\w)(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{2,4}\)?[-.\s]?){2,3}\d{3,4}(?!\w)"),
        "[REDACTED_PHONE]",
    ),
]


class PIIRedactor:
    """Scrubs sensitive traveler PII before writing to Cloud Logging or persistent memory."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def redact_text(self, text: str) -> str:
        """Redact PII from a string via Cloud DLP (when enabled) plus deterministic regex."""
        if not text:
            return text

        cleaned = text
        if self._settings.enable_cloud_dlp:
            cleaned = self._redact_with_cloud_dlp(cleaned)

        for pattern, replacement in _PII_PATTERNS:
            cleaned = pattern.sub(replacement, cleaned)
        return cleaned

    def redact_payload(self, data: Any) -> Any:
        """Recursively redact PII across nested dicts, lists, and strings."""
        if isinstance(data, str):
            return self.redact_text(data)
        if isinstance(data, dict):
            return {k: self.redact_payload(v) for k, v in data.items()}
        if isinstance(data, list):
            return [self.redact_payload(item) for item in data]
        return data

    def _redact_with_cloud_dlp(self, text: str) -> str:
        """Invoke Google Cloud Sensitive Data Protection (DLP) deidentify_content API."""
        try:
            from google.cloud import dlp_v2

            client = dlp_v2.DlpServiceClient()
            parent = f"projects/{self._settings.google_cloud_project}/locations/global"
            inspect_config = {
                "info_types": [
                    {"name": "CREDIT_CARD_NUMBER"},
                    {"name": "EMAIL_ADDRESS"},
                    {"name": "PHONE_NUMBER"},
                    {"name": "PASSPORT"},
                    {"name": "US_SOCIAL_SECURITY_NUMBER"},
                ]
            }
            deidentify_config = {
                "info_type_transformations": {
                    "transformations": [
                        {
                            "primitive_transformation": {
                                "replace_with_info_type_config": {}
                            }
                        }
                    ]
                }
            }
            response = client.deidentify_content(
                request={
                    "parent": parent,
                    "inspect_config": inspect_config,
                    "deidentify_config": deidentify_config,
                    "item": {"value": text},
                }
            )
            return response.item.value
        except Exception:
            # Always fail-safe to deterministic regex redaction so PII never leaks.
            return text
