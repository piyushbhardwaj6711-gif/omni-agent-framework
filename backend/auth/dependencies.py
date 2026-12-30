"""FastAPI dependencies for authenticated requests and permission checks."""

from __future__ import annotations

from typing import Callable, Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session as OrmSession

from auth.permissions import has_permission
from auth.security import TokenError, decode_access_token
from auth.service import AuthContext, resolve_access_context
from db.base import get_db

_bearer = HTTPBearer(auto_error=False, description="PONDO access token")


def client_ip(request: Request) -> Optional[str]:
    """Client IP as seen by the server. Do not trust proxy headers by default."""
    from config.settings import settings
    from ipaddress import ip_address, ip_network
    peer = request.client.host if request.client else None
    if not settings.trust_proxy_headers or not peer:
        return peer
    try:
        networks = [ip_network(x.strip()) for x in settings.trusted_proxies.split(",")]
        origin = ip_address(peer)
        for hop in reversed(request.headers.get("x-forwarded-for", "").split(",")):
            if not hop.strip() or not any(origin in n for n in networks):
                break
            origin = ip_address(hop.strip())
        return str(origin)
    except ValueError:
        return peer


def user_agent(request: Request) -> Optional[str]:
    value = request.headers.get("user-agent")
    return value[:300] if value else None


def _unauthorized(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": code, "message": message},
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_auth(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    db: OrmSession = Depends(get_db),
) -> AuthContext:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("missing_token", "Sign in to continue.")
    try:
        payload = decode_access_token(credentials.credentials)
    except TokenError as exc:
        raise _unauthorized(exc.code, str(exc)) from exc

    context = resolve_access_context(db, payload)
    if context is None:
        raise _unauthorized("invalid_session", "Your session is no longer valid.")
    return context


def require_permission(permission: str) -> Callable[..., AuthContext]:
    """Dependency factory enforcing a permission on the backend."""

    def dependency(auth: AuthContext = Depends(get_current_auth)) -> AuthContext:
        if not has_permission(auth.role, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "permission_denied",
                    "message": f"Your role ({auth.role}) cannot perform this action.",
                    "required_permission": permission,
                },
            )
        return auth

    return dependency
