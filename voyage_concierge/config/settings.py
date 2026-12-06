"""Typed application settings loaded from environment variables (never hardcoded secrets)."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for the Voyage Concierge Agent."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    google_cloud_project: str = Field(
        default="demo-voyage-concierge",
        alias="GOOGLE_CLOUD_PROJECT",
        description="GCP project ID used for Vertex AI, Firestore, DLP, Trace, and Secret Manager.",
    )
    google_cloud_location: str = Field(
        default="global",
        alias="GOOGLE_CLOUD_LOCATION",
        description="Vertex AI location for Gemini model inference.",
    )
    agent_runtime_location: str = Field(
        default="us-central1",
        alias="AGENT_RUNTIME_LOCATION",
        description="Region for Vertex AI Agent Engine / Agent Runtime deployments.",
    )
    fast_model: str = Field(
        default="gemini-3-flash-preview",
        alias="VOYAGE_FAST_MODEL",
        description="Low-latency Gemini model for routing, extraction, and search tool calls.",
    )
    reasoning_model: str = Field(
        default="gemini-3-pro-preview",
        alias="VOYAGE_REASONING_MODEL",
        description="High-reasoning Gemini model for multi-constraint itinerary planning and self-eval.",
    )
    session_backend: Literal["memory", "firestore", "vertex"] = Field(
        default="memory",
        alias="VOYAGE_SESSION_BACKEND",
        description="Persistent session backend: 'firestore', 'vertex', or 'memory' for local tests.",
    )
    firestore_database: str = Field(
        default="(default)",
        alias="FIRESTORE_DATABASE",
        description="Firestore Native database name.",
    )
    enable_cloud_dlp: bool = Field(
        default=False,
        alias="ENABLE_CLOUD_DLP",
        description="When true, delegates PII scrubbing to Google Cloud Sensitive Data Protection (DLP).",
    )
    enable_cloud_trace: bool = Field(
        default=False,
        alias="ENABLE_CLOUD_TRACE",
        description="When true, exports OpenTelemetry spans to Google Cloud Trace.",
    )
    enable_model_armor: bool = Field(
        default=False,
        alias="ENABLE_MODEL_ARMOR",
        description="When true, evaluates prompts and responses with Google Cloud Model Armor.",
    )
    model_armor_template_id: str = Field(
        default="",
        alias="MODEL_ARMOR_TEMPLATE_ID",
        description="Optional Model Armor template resource name.",
    )
    secret_manager_enabled: bool = Field(
        default=False,
        alias="SECRET_MANAGER_ENABLED",
        description="When true, resolves sensitive credentials from Google Cloud Secret Manager.",
    )
    booking_partner_api_secret_name: str = Field(
        default="voyage-booking-partner-api-key",
        alias="BOOKING_PARTNER_API_SECRET_NAME",
        description="Secret Manager secret ID for the synthetic booking partner API.",
    )
    max_policy_budget_usd: float = Field(
        default=5000.0,
        alias="MAX_POLICY_BUDGET_USD",
        description="Maximum single-itinerary budget allowed by the policy guardrail.",
    )
    compaction_interval: int = Field(
        default=6,
        alias="COMPACTION_INTERVAL",
        description="Number of conversation turns before triggering history compaction.",
    )
    compaction_overlap_size: int = Field(
        default=2,
        alias="COMPACTION_OVERLAP_SIZE",
        description="Number of recent turns preserved verbatim during compaction.",
    )
    log_level: str = Field(
        default="INFO",
        alias="LOG_LEVEL",
        description="Structured JSON log verbosity level.",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
