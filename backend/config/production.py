"""Fail-fast checks for production deployments.

Development defaults are intentionally convenient. Production must not start
with an ephemeral JWT secret, insecure cookies, a wildcard CORS policy, SQLite,
or an email transport that cannot deliver verification codes. This module
turns those defaults into an explicit startup failure with actionable text.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from config.settings import settings


class ProductionConfigError(RuntimeError):
    """Raised when a production deployment is missing required hardening."""


_PLACEHOLDER_MARKERS = (
    "changeme",
    "change-me",
    "replace-me",
    "replace_me",
    "your-",
    "your_",
    "placeholder",
    "example",
    "secret",
    "password",
)


def _is_placeholder(value: str) -> bool:
    lowered = (value or "").strip().lower()
    return not lowered or any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


def production_configuration_problems() -> list[str]:
    """Return production problems without ever echoing a secret value."""
    from auth.email import production_email_problems

    problems: list[str] = []

    if settings.debug:
        problems.append("ESTATEIQ_DEBUG must be false in production.")
    if not settings.auth_required:
        problems.append(
            "ESTATEIQ_AUTH_REQUIRED must be true so API routes are protected."
        )

    jwt_secret = (settings.jwt_secret or "").strip()
    if len(jwt_secret) < 32 or _is_placeholder(jwt_secret):
        problems.append(
            "ESTATEIQ_JWT_SECRET must be a random value of at least 32 characters."
        )
    if (settings.email_code_secret or "").strip():
        if len((settings.email_code_secret or "").strip()) < 32:
            problems.append(
                "ESTATEIQ_EMAIL_CODE_SECRET must be at least 32 characters when set."
            )
    enc_key = (settings.encryption_key or "").strip()
    if enc_key and (len(enc_key) < 32 or _is_placeholder(enc_key)):
        problems.append(
            "ESTATEIQ_ENCRYPTION_KEY must be a random value of at least 32 characters when set."
        )

    if not settings.cookie_secure:
        problems.append(
            "ESTATEIQ_COOKIE_SECURE must be true; serve the API over HTTPS."
        )

    origins = [origin.strip() for origin in settings.cors_origins if origin.strip()]
    if not origins:
        problems.append("ESTATEIQ_CORS_ORIGINS must list the frontend origin.")
    if any("*" in origin for origin in origins):
        problems.append("Wildcard CORS origins are not allowed in production.")
    for origin in origins:
        try:
            parsed = urlsplit(origin)
            if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                    or parsed.path or parsed.query or parsed.fragment or parsed.port == 0):
                raise ValueError
        except ValueError:
            problems.append("Production CORS origins must be HTTPS origins without paths or credentials.")
            break

    if not settings.database_url.strip():
        problems.append("ESTATEIQ_DATABASE_URL must point to a persistent database.")
    elif settings.database_url.strip().lower().startswith("sqlite"):
        if not settings.allow_sqlite_in_production:
            problems.append(
                "Use PostgreSQL in production (ESTATEIQ_DATABASE_URL). SQLite is "
                "single-writer and unsafe for concurrent auth traffic."
            )

    elif not settings.database_url.startswith(("postgresql+psycopg://","postgresql://")):
        problems.append("Production requires PostgreSQL with the psycopg driver.")
    if settings.allow_mock_whatsapp:
        problems.append("Disable ESTATEIQ_ALLOW_MOCK_WHATSAPP in production.")
    if settings.access_token_minutes < 5 or settings.access_token_minutes > 60:
        problems.append("ESTATEIQ_ACCESS_TOKEN_MINUTES must be between 5 and 60.")
    if settings.refresh_token_days < 1 or settings.refresh_token_days > 90:
        problems.append("ESTATEIQ_REFRESH_TOKEN_DAYS must be between 1 and 90.")
    if settings.email_code_ttl_minutes < 5 or settings.email_code_ttl_minutes > 15:
        problems.append("ESTATEIQ_EMAIL_CODE_TTL_MINUTES must be between 5 and 15.")
    if settings.email_code_max_attempts < 3 or settings.email_code_max_attempts > 10:
        problems.append("ESTATEIQ_EMAIL_CODE_MAX_ATTEMPTS must be between 3 and 10.")
    if settings.resend_cooldown_seconds < 30:
        problems.append(
            "ESTATEIQ_RESEND_COOLDOWN_SECONDS must be at least 30 in production."
        )

    bridge_secret = (settings.whatsapp_bridge_secret or "").strip()
    bridge_url = (settings.whatsapp_bridge_url or "").strip()
    if bridge_secret and (len(bridge_secret) < 24 or _is_placeholder(bridge_secret)):
        problems.append(
            "ESTATEIQ_WHATSAPP_BRIDGE_SECRET must be a random value of at least 24 characters."
        )
    elif (settings.whatsapp_bridge_autostart or bridge_url) and not bridge_secret:
        problems.append(
            "ESTATEIQ_WHATSAPP_BRIDGE_SECRET must be set when the WhatsApp Web bridge is enabled in production."
        )
    if bridge_url:
        try:
            bp = urlsplit(bridge_url)
            is_loopback = (bp.hostname or "").lower() in {"127.0.0.1", "localhost", "::1"}
            if bp.scheme not in {"https", "http"} or not bp.hostname or (bp.scheme == "http" and not is_loopback):
                raise ValueError
        except ValueError:
            problems.append(
                "ESTATEIQ_WHATSAPP_BRIDGE_URL must use https:// (or loopback http://) in production."
            )
    if (settings.whatsapp_access_token or "").strip() and not (settings.whatsapp_app_secret or "").strip():
        problems.append(
            "ESTATEIQ_WHATSAPP_APP_SECRET must be set when ESTATEIQ_WHATSAPP_ACCESS_TOKEN is configured in production."
        )

    problems.extend(production_email_problems())
    return problems


def validate_production_settings() -> None:
    """Raise :class:`ProductionConfigError` if any production rule is unmet."""
    problems = production_configuration_problems()
    if not problems:
        return
    bullet_list = "\n".join(f"  - {problem}" for problem in problems)
    raise ProductionConfigError(
        "Production configuration is incomplete:\n" + bullet_list
    )
