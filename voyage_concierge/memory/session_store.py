"""Persistent session state & traveler profile store backed by Google Cloud Firestore."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from voyage_concierge.config.settings import Settings, get_settings
from voyage_concierge.observability.pii_redactor import PIIRedactor


class PersistentSessionStore:
    """Manages persistent conversational state and traveler profiles across turns.

    Uses Google Cloud Firestore (`VOYAGE_SESSION_BACKEND=firestore`) in production
    and an isolated in-memory store (`VOYAGE_SESSION_BACKEND=memory`) for offline tests.
    All stored payloads are scrubbed through `PIIRedactor` before persistence.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        redactor: PIIRedactor | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._redactor = redactor or PIIRedactor(self._settings)
        self._local_sessions: dict[str, dict[str, Any]] = {}
        self._local_profiles: dict[str, dict[str, Any]] = {}
        self._firestore_client: Any = None

    def _get_firestore_client(self) -> Any:
        if self._firestore_client is None:
            from google.cloud import firestore

            self._firestore_client = firestore.AsyncClient(
                project=self._settings.google_cloud_project,
                database=self._settings.firestore_database,
            )
        return self._firestore_client

    async def save_session_state(self, session_id: str, state: dict[str, Any]) -> None:
        """Persist PII-redacted session state to Firestore or local fallback."""
        sanitized = self._redactor.redact_payload(state)
        record = {
            **sanitized,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if self._settings.session_backend == "firestore":
            client = self._get_firestore_client()
            await client.collection("voyage_sessions").document(session_id).set(record, merge=True)
            return
        self._local_sessions[session_id] = {**self._local_sessions.get(session_id, {}), **record}

    async def load_session_state(self, session_id: str) -> dict[str, Any]:
        """Load persistent session state across turns."""
        if self._settings.session_backend == "firestore":
            client = self._get_firestore_client()
            doc = await client.collection("voyage_sessions").document(session_id).get()
            return doc.to_dict() if doc.exists else {}
        return dict(self._local_sessions.get(session_id, {}))

    async def upsert_traveler_profile(
        self,
        traveler_id: str,
        preferences: dict[str, Any],
    ) -> dict[str, Any]:
        """Merge and persist PII-redacted long-term traveler preferences."""
        sanitized = self._redactor.redact_payload(preferences)
        existing = await self.get_traveler_profile(traveler_id)

        merged_dietary = sorted(
            set(existing.get("dietary_requirements", []))
            | set(sanitized.get("dietary_requirements", []))
        )
        merged = {
            **existing,
            **{k: v for k, v in sanitized.items() if v is not None},
            "dietary_requirements": merged_dietary,
            "traveler_id": traveler_id,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        if self._settings.session_backend == "firestore":
            client = self._get_firestore_client()
            await (
                client.collection("voyage_traveler_profiles")
                .document(traveler_id)
                .set(merged, merge=True)
            )
            return merged

        self._local_profiles[traveler_id] = merged
        return merged

    async def get_traveler_profile(self, traveler_id: str) -> dict[str, Any]:
        """Retrieve a traveler's persisted long-term preferences."""
        if self._settings.session_backend == "firestore":
            client = self._get_firestore_client()
            doc = await client.collection("voyage_traveler_profiles").document(traveler_id).get()
            return doc.to_dict() if doc.exists else {}
        return dict(self._local_profiles.get(traveler_id, {}))
