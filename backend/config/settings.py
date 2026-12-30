"""Application settings using Pydantic BaseSettings for configuration management."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, AliasChoices, field_validator
from pydantic_settings import BaseSettings

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


class AppSettings(BaseSettings):
    """Central configuration for the PONDO application.

    Values can be overridden via environment variables prefixed with ``ESTATEIQ_``.
    Defaults are tuned for local / demo mode. Setting ``auth_required=True``
    turns on session-backed authentication and workspace isolation; leaving it
    ``False`` preserves the original demo behaviour.
    """

    app_name: str = "EstateIQ"
    version: str = "0.1.0"
    environment: str = "development"
    debug: bool = True
    default_tenant_id: str = "demo-tenant-001"
    api_prefix: str = "/api"

    # Explicit origin allowlist. Wildcards are unsafe with credentialed cookies.
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------
    # Empty string disables the database layer (pure in-memory demo mode).
    database_url: str = "sqlite:///./pondo.db"
    database_echo: bool = False

    # ------------------------------------------------------------------
    # Authentication / sessions
    # ------------------------------------------------------------------
    auth_required: bool = False
    jwt_secret: str = ""
    encryption_key: str = ""
    setup_bootstrap_token: str = ""
    public_base_url: str = ""
    allow_mock_whatsapp: bool = False
    platform_operator_emails: str = ""
    jwt_issuer: str = "pondo"
    jwt_audience: str = "pondo-app"
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    cookie_secure: bool = False
    cookie_domain: str | None = None

    # ------------------------------------------------------------------
    # Rate limiting (auth endpoints, in-process sliding window)
    # ------------------------------------------------------------------
    login_rate_limit_per_ip: int = 20
    login_rate_limit_per_email: int = 8
    login_rate_window_seconds: int = 300

    # ------------------------------------------------------------------
    # Transactional email / verification codes
    # ------------------------------------------------------------------
    # Empty provider disables delivery. Supported: "brevo" (production
    # default) and "smtp" (any standards-compliant relay). Codes are never
    # logged or returned by the API.
    email_provider: str = ""
    email_from: str = "PONDO <no-reply@localhost>"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
    # Only for private relays that authenticate by IP allowlist. Keep false
    # for Brevo and every public provider.
    smtp_allow_anonymous: bool = False
    email_timeout_seconds: int = 15
    email_code_ttl_minutes: int = 10
    email_code_max_attempts: int = 5
    # Falls back to jwt_secret when empty. Never exposed to clients.
    email_code_secret: str = ""
    invitation_ttl_days: int = 7
    resend_rate_limit_per_email: int = 5
    # Minimum gap between two messages for the same address/purpose. Enforced
    # server-side in addition to the UI countdown.
    resend_cooldown_seconds: int = 30
    # Escape hatch for tiny single-instance deployments. PostgreSQL is
    # strongly recommended; production validation rejects SQLite by default.
    allow_sqlite_in_production: bool = False

    # ------------------------------------------------------------------
    # WhatsApp Business Cloud Connector (Meta)
    # ------------------------------------------------------------------
    whatsapp_access_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_waba_id: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_meta_app_id: str = ""
    whatsapp_embedded_signup_config_id: str = ""
    whatsapp_webhook_rate_limit_per_ip: int = 120
    # Optional WhatsApp Web Bridge (Option 2: QR / 8-digit pairing code for personal numbers)
    whatsapp_bridge_url: str = "http://127.0.0.1:8787"
    whatsapp_bridge_secret: str = Field(default="", validation_alias=AliasChoices(
        "ESTATEIQ_WHATSAPP_BRIDGE_SECRET", "ESTATEIQ_WA_BRIDGE_SECRET", "whatsapp_bridge_secret"))
    # DEMO / DISPOSABLE SIM ONLY — NEVER CONNECT PRIMARY BUSINESS NUMBER
    run_background_workers: bool = True
    trust_proxy_headers: bool = False
    trusted_proxies: str = "127.0.0.1/32,::1/128"
    knowledge_review_days: int = Field(30, ge=1, le=3650)
    whatsapp_debounce_seconds: float = Field(3.5, ge=0, le=30)
    feature_advanced_studio: bool = False
    whatsapp_bridge_autostart: bool = True

    # ------------------------------------------------------------------
    # Google Gemini AI Provider
    # ------------------------------------------------------------------
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_timeout_seconds: int = 20
    # Per-process budgets. Divide provider capacity among deployed workers.
    gemini_turn_seconds: float = Field(default=12, gt=0, le=120)
    gemini_max_concurrent: int = Field(default=4, ge=1, le=64)
    gemini_generation_rpm: int = Field(default=12, ge=1)
    gemini_embedding_rpm: int = Field(default=60, ge=1)
    rag_embedding_model: str = "gemini-embedding-001"

    @field_validator("database_url",mode="before")
    @classmethod
    def postgres_driver(cls,value):
        if isinstance(value,str) and value.startswith(("postgres://","postgresql://")):
            return "postgresql+psycopg://"+value.split("://",1)[1]
        return value

    model_config = {
        "env_prefix": "ESTATEIQ_",
        "env_file": (_PROJECT_ROOT / ".env", _PROJECT_ROOT / "backend" / ".env"),
        "extra": "ignore",
    }

    @property
    def is_production(self) -> bool:
        return (self.environment or "").strip().lower() in {"production", "prod"}


# Singleton instance used across the application
settings = AppSettings()
