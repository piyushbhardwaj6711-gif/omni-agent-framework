"""Role-based permission catalogue.

Permissions are checked on the backend; the frontend only hides controls.
Owners hold the wildcard permission. Unknown roles grant nothing.
"""

from __future__ import annotations

from typing import Iterable

ROLE_OWNER = "owner"
ROLE_ADMIN = "admin"
ROLE_MANAGER = "manager"
ROLE_EMPLOYEE = "employee"
ROLE_VIEWER = "viewer"

ASSIGNABLE_ROLES: tuple[str, ...] = (
    ROLE_OWNER,
    ROLE_ADMIN,
    ROLE_MANAGER,
    ROLE_EMPLOYEE,
    ROLE_VIEWER,
)

# Every permission the platform understands.
PERMISSIONS: frozenset[str] = frozenset(
    {
        "workspace:read",
        "workspace:manage",
        "members:read",
        "members:manage",
        "billing:manage",
        "audit:read",
        "leads:read",
        "leads:write",
        "leads:delete",
        "conversations:read",
        "conversations:write",
        "agents:read",
        "agents:write",
        "agents:publish",
        "agents:delete",
        "connectors:read",
        "connectors:connect",
        "connectors:connect_env",
        "connectors:configure",
        "connectors:disconnect",
        "deals:read_floor",
        "deals:write",
        "batches:start",
        "batches:export",
        "reviews:approve",
        "schedules:manage",
        "kill_switch:use",
        "analytics:read",
        "settings:read",
        "settings:write",
    }
)

_READ_ONLY: frozenset[str] = frozenset(p for p in PERMISSIONS if p.endswith(":read"))

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    ROLE_OWNER: frozenset({"*"}),
    ROLE_ADMIN: frozenset(
        PERMISSIONS - {"billing:manage", "workspace:manage", "members:manage", "connectors:connect_env"}
    )
    | {"members:manage"},
    ROLE_MANAGER: frozenset(
        {
            "workspace:read",
            "members:read",
            "leads:read",
            "leads:write",
            "conversations:read",
            "conversations:write",
            "agents:read",
            "agents:write",
            "connectors:read",
            "deals:read_floor",
            "deals:write",
            "batches:start",
            "batches:export",
            "reviews:approve",
            "schedules:manage",
            "kill_switch:use",
            "analytics:read",
            "settings:read",
        }
    ),
    ROLE_EMPLOYEE: frozenset(
        {
            "workspace:read",
            "leads:read",
            "leads:write",
            "conversations:read",
            "conversations:write",
            "agents:read",
            "connectors:read",
            "analytics:read",
        }
    ),
    ROLE_VIEWER: _READ_ONLY,
    # Legacy demo role — treated as an employee, never as admin.
    "broker": frozenset(
        {
            "workspace:read",
            "leads:read",
            "conversations:read",
            "agents:read",
            "analytics:read",
        }
    ),
}


def permissions_for(role: str) -> frozenset[str]:
    """Return the effective permission set for a role."""
    return ROLE_PERMISSIONS.get(role, frozenset())


def has_permission(role: str, permission: str) -> bool:
    granted = permissions_for(role)
    return "*" in granted or permission in granted


def has_any_permission(role: str, permissions: Iterable[str]) -> bool:
    return any(has_permission(role, p) for p in permissions)


def permission_list(role: str) -> list[str]:
    """Sorted, JSON-friendly permission list (wildcard expanded for owners)."""
    granted = permissions_for(role)
    if "*" in granted:
        return sorted(PERMISSIONS)
    return sorted(granted)
