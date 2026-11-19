"""Request-time actor resolution for the connector catalogue.

Mirrors the Agent Builder dependency: authenticated identity comes from the
token-verified middleware state; demo mode (auth disabled) exposes the demo
workspace for exploration without pretending there is a security boundary.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from fastapi import HTTPException, Request, status

from auth.permissions import has_permission
from config.settings import settings
from domains.real_estate.mock_data import DEMO_TENANT_ID


@dataclass
class ConnectorActor:
    workspace_id: str
    user_id: Optional[str]
    role: str


def require_connector_permission(permission: str) -> Callable[..., ConnectorActor]:
    def dependency(request: Request) -> ConnectorActor:
        if not settings.auth_required:
            return ConnectorActor(
                workspace_id=str(DEMO_TENANT_ID),
                user_id=None,
                role="owner",
            )

        identity = getattr(request.state, "request_identity", None)
        if identity is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "missing_token", "message": "Sign in to continue."},
                headers={"WWW-Authenticate": "Bearer"},
            )

        if not has_permission(identity.role, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "permission_denied",
                    "message": (
                        f"Your role ({identity.role}) cannot perform this action."
                    ),
                    "required_permission": permission,
                },
            )

        return ConnectorActor(
            workspace_id=identity.workspace_id,
            user_id=identity.user_id,
            role=identity.role,
        )

    return dependency
