"""Request-time actor resolution and permission checks for the Agent Builder.

In authenticated mode, identity comes exclusively from the token-verified
middleware state. In demo mode (auth disabled) the demo workspace is used with
owner-level builder access so the feature remains explorable without pretending
there is a security boundary.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from fastapi import HTTPException, Request, status

from auth.permissions import has_permission, permissions_for
from config.settings import settings
from domains.real_estate.mock_data import DEMO_TENANT_ID


@dataclass
class AgentActor:
    workspace_id: str
    user_id: Optional[str]
    role: str


def _unauthorized(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "missing_token", "message": message},
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_agent_permission(permission: str) -> Callable[..., AgentActor]:
    def dependency(request: Request) -> AgentActor:
        if not settings.auth_required:
            # Demo mode: no auth boundary, full builder access to the demo
            # workspace. Never reached when authentication is enforced.
            return AgentActor(
                workspace_id=str(DEMO_TENANT_ID),
                user_id=None,
                role="owner",
            )

        identity = getattr(request.state, "request_identity", None)
        if identity is None:
            raise _unauthorized("Sign in to continue.")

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

        return AgentActor(
            workspace_id=identity.workspace_id,
            user_id=identity.user_id,
            role=identity.role,
        )

    return dependency


def actor_permissions(actor: AgentActor) -> list[str]:
    return sorted(permissions_for(actor.role))
