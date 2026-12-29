"""Endpoints for querying real estate properties and projects."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from api.middleware import get_tenant_context
from application.property_service import property_service
from auth.permissions import has_permission
from config.settings import settings
from core.types import PropertyId, TenantContext

router = APIRouter(prefix="/properties", tags=["properties"])


def _require_property_read(tenant_ctx: TenantContext) -> None:
    if not settings.auth_required:
        return
    if not any(
        has_permission(role, "leads:read")
        for role in (tenant_ctx.roles or [])
    ):
        raise HTTPException(
            status_code=403,
            detail={"code": "permission_denied", "message": "Read permission required."},
        )


@router.get("", summary="Search and list properties")
@router.get("/search", summary="Alias: Search and list properties")
def list_properties(
    location: Optional[str] = Query(None, max_length=120, description="Location/Area filter"),
    bhk: Optional[int] = Query(None, ge=1, le=20, description="BHK count"),
    budget_min: Optional[float] = Query(None, ge=0, description="Min budget in Lakhs"),
    budget_max: Optional[float] = Query(None, ge=0, description="Max budget in Lakhs"),
    limit: int = Query(10, ge=1, le=50),
    city: Optional[str] = Query(None, min_length=1, max_length=80, description="City to search"),
    tenant_ctx: TenantContext = Depends(get_tenant_context),
) -> list[dict[str, Any]]:
    _require_property_read(tenant_ctx)
    props = property_service.search_properties(
        location=location,
        bhk=bhk,
        budget_min=budget_min,
        budget_max=budget_max,
        limit=limit,
        city=city, workspace_id=tenant_ctx.tenant_id,
    )
    return [p.model_dump(mode="json") for p in props]


@router.get("/projects/all", summary="List all active residential projects")
def list_projects(
    tenant_ctx: TenantContext = Depends(get_tenant_context),
) -> list[dict[str, Any]]:
    _require_property_read(tenant_ctx)
    projects = property_service.list_all_projects(tenant_ctx.tenant_id)
    return [p.model_dump(mode="json") for p in projects]


@router.get("/{property_id}", summary="Get property by ID")
def get_property(
    property_id: str,
    tenant_ctx: TenantContext = Depends(get_tenant_context),
) -> dict[str, Any]:
    _require_property_read(tenant_ctx)
    prop = property_service.get_property(PropertyId(property_id), tenant_ctx.tenant_id)
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    return prop.model_dump(mode="json")
