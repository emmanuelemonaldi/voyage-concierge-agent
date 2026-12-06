"""Secure Secret Management backed by Google Cloud Secret Manager (zero hardcoded keys)."""

from __future__ import annotations

import os
from functools import lru_cache

from voyage_concierge.config.settings import Settings, get_settings


class SecretRetrievalError(RuntimeError):
    """Raised when a required secret cannot be resolved safely."""


class SecretManagerClient:
    """Fetches secrets from Google Cloud Secret Manager with safe local dev fallback.

    Production deployments MUST enable Secret Manager (`SECRET_MANAGER_ENABLED=true`)
    and grant the agent's least-privilege Service Account `roles/secretmanager.secretAccessor`.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._cache: dict[str, str] = {}

    def get_secret(
        self,
        secret_id: str,
        *,
        version: str = "latest",
        env_fallback: str | None = None,
        allow_synthetic_default: bool = False,
    ) -> str:
        """Resolve a secret by ID without ever logging or hardcoding its value."""
        cache_key = f"{secret_id}:{version}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        if self._settings.secret_manager_enabled:
            value = self._fetch_from_gcp_secret_manager(secret_id, version)
            self._cache[cache_key] = value
            return value

        env_name = env_fallback or secret_id.upper().replace("-", "_")
        env_value = os.getenv(env_name)
        if env_value:
            self._cache[cache_key] = env_value
            return env_value

        if allow_synthetic_default:
            synthetic_value = f"synthetic-local-token-{secret_id}"
            self._cache[cache_key] = synthetic_value
            return synthetic_value

        raise SecretRetrievalError(
            f"Secret '{secret_id}' not found. Enable SECRET_MANAGER_ENABLED=true "
            f"or inject '{env_name}' via runtime environment configuration."
        )

    def _fetch_from_gcp_secret_manager(self, secret_id: str, version: str) -> str:
        """Invoke Google Cloud Secret Manager API."""
        try:
            from google.cloud import secretmanager
        except ImportError as exc:
            raise SecretRetrievalError(
                "google-cloud-secret-manager package is required when SECRET_MANAGER_ENABLED=true."
            ) from exc

        client = secretmanager.SecretManagerServiceClient()
        resource_name = (
            f"projects/{self._settings.google_cloud_project}"
            f"/secrets/{secret_id}/versions/{version}"
        )
        response = client.access_secret_version(request={"name": resource_name})
        return response.payload.data.decode("utf-8").strip()


@lru_cache(maxsize=1)
def get_secret_manager() -> SecretManagerClient:
    """Return a cached SecretManagerClient."""
    return SecretManagerClient()
