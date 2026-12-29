"""Multi-tenancy context middleware and dependency injection.

When ``ESTATEIQ_AUTH_REQUIRED`` is false (default) behaviour is unchanged:
the demo tenant and demo user are used. When it is true, the workspace is
resolved exclusively from a signed access token and verified membership —
the ``X-Tenant-ID`` header is ignored.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from fastapi import Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from auth.security import TokenError, decode_access_token
from auth.service import resolve_access_context
from config.settings import settings
from core.types import TenantContext, TenantId, UserId
from db.base import open_session
from domains.real_estate.mock_data import DEMO_TENANT_ID

_PUBLIC_PATHS = {"/", "/health", "/docs", "/openapi.json", "/redoc"}


@dataclass
class RequestIdentity:
    user_id: str
    workspace_id: str
    role: str


def _is_public(path: str) -> bool:
    if path in _PUBLIC_PATHS:
        return True
    # Auth endpoints manage their own credentials; individual routes enforce auth.
    if path == f"{settings.api_prefix}/auth" or path.startswith(
        f"{settings.api_prefix}/auth/"
    ):
        return True
    # Public webhooks from third-party providers (e.g. Meta WhatsApp & local WA bridge)
    if path in {
        f"{settings.api_prefix}/connectors/whatsapp/webhook",
        f"{settings.api_prefix}/connectors/whatsapp/bridge/inbound",
        f"{settings.api_prefix}/connectors/whatsapp/bridge/receipt",
        f"{settings.api_prefix}/connectors/whatsapp/bridge/status-sync",
    }:
        return True
    return False


def _bearer_token(request: Request) -> Optional[str]:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def _resolve_identity(token: str) -> tuple[Optional[RequestIdentity], Optional[TokenError]]:
    """Decode the token and verify user + membership against the database."""
    try:
        payload = decode_access_token(token)
    except TokenError as exc:
        return None, exc
    except RuntimeError as exc:
        return None, TokenError("auth_not_configured", str(exc))

    session = open_session()
    if session is None:
        return None, TokenError("auth_not_configured", "Database is not configured.")
    try:
        context = resolve_access_context(session, payload)
        if context is None:
            return None, TokenError(
                "invalid_session", "Your session is no longer valid."
            )
        return (
            RequestIdentity(
                user_id=context.user.id,
                workspace_id=context.workspace.id,
                role=context.role,
            ),
            None,
        )
    finally:
        session.close()


class TenantMiddleware(BaseHTTPMiddleware):
    """Binds a trusted :class:`TenantContext` onto each request."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if settings.auth_required and request.method != "OPTIONS" and not _is_public(
            request.url.path
        ):
            token = _bearer_token(request)
            if token is None:
                return JSONResponse(
                    status_code=401,
                    content={
                        "detail": {
                            "code": "missing_token",
                            "message": "Sign in to continue.",
                        }
                    },
                    headers={"WWW-Authenticate": "Bearer"},
                )

            identity, error = await run_in_threadpool(_resolve_identity, token)
            if error is not None or identity is None:
                code = error.code if error else "invalid_session"
                message = str(error) if error else "Your session is no longer valid."
                return JSONResponse(
                    status_code=401,
                    content={"detail": {"code": code, "message": message}},
                    headers={"WWW-Authenticate": "Bearer"},
                )

            request.state.request_identity = identity
            request.state.tenant_context = TenantContext(
                tenant_id=TenantId(identity.workspace_id),
                user_id=UserId(identity.user_id),
                roles=[identity.role],
            )
            response = await call_next(request)
            response.headers["X-Tenant-ID"] = identity.workspace_id
            return response

        # Demo mode (or public endpoint): preserve original behaviour.
        raw_tenant = str(DEMO_TENANT_ID)  # A request header never establishes ownership.
        tenant_id = TenantId(raw_tenant)
        request.state.tenant_context = TenantContext(
            tenant_id=tenant_id,
            user_id="user-rahul-001",
            roles=["broker", "admin"],
        )

        response = await call_next(request)
        response.headers["X-Tenant-ID"] = str(tenant_id)
        return response


def get_tenant_context(request: Request) -> TenantContext:
    """Dependency helper to inject tenant context into FastAPI endpoints."""
    return getattr(
        request.state,
        "tenant_context",
        TenantContext(tenant_id=DEMO_TENANT_ID, roles=["broker"]),
    )
