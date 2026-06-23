"""
Janus — configuration.
All numeric thresholds are Decimal or int. No floats.
"""
from decimal import Decimal
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="JANUS_", env_file=".env")

    # Environment
    env: str = "development"

    # Database
    database_url: str = "postgresql+asyncpg://janus:janus_dev@localhost:5432/janus"

    # LLM backend — "gemini" | "claude" | "ollama"
    llm_backend: str = "ollama"
    ollama_model: str = "hermes3:8b"
    ollama_base_url: str = "http://localhost:11434"
    anthropic_api_key: str = ""
    gemini_api_key: str = ""

    # Auth — Clerk
    clerk_secret_key: str = ""
    clerk_publishable_key: str = ""
    clerk_webhook_secret: str = ""

    # Telemetry — PostHog
    posthog_key: str = ""
    posthog_host: str = "https://app.posthog.com"

    # Payments
    mercadopago_access_token: str = ""
    stripe_secret_key: str = ""

    # Scoring thresholds — Decimal, never float
    # Minimum behavioral deviation to flag as notable in report
    deviation_notable_threshold: Decimal = Decimal("0.20")
    # Minimum cohort size for aggregate HR report
    cohort_min_size: int = 5

    # Cases
    cases_dir: str = "/cases"

    # Event validation mode — "strict" | "soft"
    # strict: unknown event types return 422
    # soft: unknown event types are dropped silently and counted in invalid_event_count
    event_validation_mode: str = "soft"


settings = Settings()
