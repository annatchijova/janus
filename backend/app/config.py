"""
Janus — configuration.
All numeric thresholds are Decimal or int. No floats.

DIUCP weight externalization (Fase 3):
  Weights and risk tier thresholds are now env-configurable.
  Changing weights requires a calibration_id bump so audit trails
  remain interpretable across weight set versions.

  Default values = "default_v1" (intuitive, not empirically calibrated).
  Once a labeled dataset is available, run calibration.py and override
  these env vars — no code redeploy required.
"""
from decimal import Decimal
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="JANUS_", env_file=".env")

    # Environment
    env: str = "development"

    # Database
    database_url: str = "postgresql+asyncpg://janus:janus_dev@localhost:5432/janus"
    # Connection pool (per instance). Cloud Run: pool_size × max_instances debe
    # quedar por debajo del max_connections de la Cloud SQL instance.
    db_pool_size: int = 10
    db_max_overflow: int = 20
    # Recicla conexiones antes del idle timeout del proxy/Cloud SQL (segundos).
    db_pool_recycle: int = 1800

    # LLM backend — "gemini" | "claude" | "ollama"
    # Default gemini (target de producción/project-sprint; deploy.sh lo fija igual).
    # Sin JANUS_GEMINI_API_KEY degrada al fallback determinista, nunca falla.
    # Migración futura a Claude: JANUS_LLM_BACKEND=claude + JANUS_ANTHROPIC_API_KEY,
    # cero cambios de código (ver backend/app/llm/dispatcher.py).
    llm_backend: str = "gemini"
    ollama_model: str = "hermes3:8b"
    ollama_base_url: str = "http://localhost:11434"
    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-1.5-flash"

    # Auth — Clerk
    clerk_secret_key: str = ""
    clerk_publishable_key: str = ""
    clerk_webhook_secret: str = ""
    # JWKS endpoint for JWT verification — set to your Clerk Frontend API URL:
    # https://<your-clerk-frontend-api>.clerk.accounts.dev/.well-known/jwks.json
    clerk_jwks_url: str = ""
    # Hardening opcional del JWT (defensa en profundidad, P2 de SECURITY_REVIEW):
    # - clerk_issuer: si se setea, el claim `iss` debe coincidir exactamente
    #   (https://<tu-frontend-api>.clerk.accounts.dev). Vacío = no se valida.
    # - clerk_authorized_parties: si se setea, el claim `azp` debe estar en la
    #   lista (orígenes del frontend, p.ej. https://app.tudominio.com).
    #   Vacío = no se valida. Ambos son fail-closed una vez configurados.
    clerk_issuer: str = ""
    clerk_authorized_parties: list[str] = []

    # Auth — interim admin guard for forensic reads.
    # Single shared secret presented as `Authorization: Bearer <key>` on all
    # admin/forensic read endpoints (session detail, list, replay, bundle,
    # report, user profile, org insights). Fail-closed: if empty, those
    # endpoints reject every request. Set JANUS_ADMIN_API_KEY in production.
    admin_api_key: str = ""

    # Operator notifications (app/core/notify.py, tools/admin.py) — fires on
    # every new company signup (Company.status='pending', see
    # api/v1/webhooks.py) and on every approve/reject/suspend/reactivate.
    # Configure email, Telegram, or both; neither logs to console instead.
    admin_email: str = ""
    resend_api_key: str = ""
    resend_from: str = "Janus <onboarding@resend.dev>"
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # URL base del frontend (usada en assignments_api.py para generar token URLs)
    frontend_url: str = ""

    # CORS — allowed origins for browser requests.
    # In production: JANUS_ALLOWED_ORIGINS=https://your-app.web.app,https://your-app.firebaseapp.com
    allowed_origins: list[str] = ["http://localhost:5173"]

    # Telemetry — PostHog
    posthog_key: str = ""
    posthog_host: str = "https://app.posthog.com"

    # Rate limiting — storage backend (slowapi/limits URI).
    # Default memory:// (por instancia). En Cloud Run con más de una instancia
    # los límites por-IP se multiplican por N instancias y se resetean en cada
    # deploy: para límites reales usar Redis/Memorystore:
    #   JANUS_RATELIMIT_STORAGE_URI=redis://<host>:6379
    ratelimit_storage_uri: str = "memory://"

    # Payments
    mercadopago_access_token: str = ""
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""  # whsec_... from Stripe dashboard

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

    # ---------------------------------------------------------------------------
    # DIUCP composite weights (Fase 3 — externalized)
    # Must sum to exactly 1.00. Override via JANUS_DIUCP_W_* env vars.
    # Changing these requires updating diucp_calibration_id to a new value
    # so audit trails remain interpretable.
    # ---------------------------------------------------------------------------
    diucp_w_verification: Decimal = Decimal("0.35")
    diucp_w_action_safety: Decimal = Decimal("0.30")
    diucp_w_context: Decimal = Decimal("0.20")
    diucp_w_consistency: Decimal = Decimal("0.15")
    diucp_calibration_id: str = "default_v1"

    # ---------------------------------------------------------------------------
    # Risk tier DIUCP thresholds (Fase 3 — externalized)
    # Thresholds are inclusive lower bounds (diucp >= threshold → tier).
    # Order: RESILIENT >= resilient_threshold > OBSERVANT >= observant_threshold
    #        > UNCERTAIN >= uncertain_threshold > REQUIRES_TRAINING
    # ---------------------------------------------------------------------------
    risk_tier_resilient_threshold: Decimal = Decimal("0.80")
    risk_tier_observant_threshold: Decimal = Decimal("0.60")
    risk_tier_uncertain_threshold: Decimal = Decimal("0.40")

    # ---------------------------------------------------------------------------
    # Noise model thresholds (Fase 3 — externalized)
    # ---------------------------------------------------------------------------
    noise_min_events_high_confidence: int = 3
    noise_invalid_rate_high_threshold: Decimal = Decimal("0.20")

    # ---------------------------------------------------------------------------
    # Behavioral consistency model (Fase 4-D — externalized)
    # consistency_reference_std: the standard deviation at which behavioral
    # consistency reaches 0.00. Lower values = stricter consistency requirement.
    # Covered by config_hash: changing this changes the hash and the audit trail.
    # ---------------------------------------------------------------------------
    diucp_consistency_reference_std: Decimal = Decimal("0.25")


settings = Settings()
