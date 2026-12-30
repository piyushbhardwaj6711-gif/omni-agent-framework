"""Agent Builder endpoints — workspace-scoped CRUD, lifecycle, and preview."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session as OrmSession

from agent_builder import service
from config.settings import settings
from connectors.catalog import REGISTERED_ADAPTERS
from agent_builder.catalog import (
    AUTONOMY,
    CAPABILITIES,
    CHANNELS,
    CatalogEntry,
)
from agent_builder.dependencies import AgentActor, require_agent_permission
from agent_builder.schemas import (
    AgentCreate,
    AgentListResponse,
    AgentOut,
    AgentTestRequest,
    AgentTestResponse,
    AgentUpdate,
    AgentVersionListResponse,
    AgentVersionOut,
    CatalogEntryOut,
    CatalogResponse,
    SimpleResponse,
    ValidationIssue,
    ValidationReport,
)
from db.base import get_db
from db.models import Agent, AgentVersion, Workspace

router = APIRouter(prefix="/agents", tags=["agents"])


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------


def _entry_out(
    entry: CatalogEntry, connected: Optional[set[str]] = None
) -> CatalogEntryOut:
    is_available = entry.available or bool(
        connected and entry.requires_connector in connected
    )
    return CatalogEntryOut(
        id=entry.id,
        label=entry.label,
        description=entry.description,
        available=is_available,
        requires_connector=entry.requires_connector,
        kind=entry.kind,
    )


def _agent_out(agent: Agent) -> AgentOut:
    issues = [
        ValidationIssue(field=item.get("field", ""), message=item.get("message", ""))
        for item in (agent.validation_issues or [])
    ]
    return AgentOut(
        id=agent.id,
        name=agent.name,
        description=agent.description,
        purpose=agent.purpose,
        instructions=agent.instructions,
        capabilities=list(agent.capabilities or []),
        channel=agent.channel,
        autonomy=agent.autonomy,
        status=agent.status,
        version=agent.version,
        validation=ValidationReport(valid=len(issues) == 0, issues=issues),
        created_by=agent.created_by,
        created_at=agent.created_at,
        updated_at=agent.updated_at,
        published_at=agent.published_at,
    )


def _version_out(version: AgentVersion) -> AgentVersionOut:
    return AgentVersionOut(
        id=version.id,
        version=version.version,
        snapshot=version.snapshot or {},
        created_by=version.created_by,
        created_at=version.created_at,
    )


def _raise_service_error(exc: service.AgentError) -> None:
    detail: dict = {"code": exc.code, "message": exc.message}
    if isinstance(exc, service.AgentValidationFailed):
        detail["issues"] = exc.issues
    raise HTTPException(status_code=exc.status_code, detail=detail) from exc


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------


@router.get("/catalog", response_model=CatalogResponse)
def get_catalog(
    actor: AgentActor = Depends(require_agent_permission("agents:read")),
    db: OrmSession = Depends(get_db),
) -> CatalogResponse:
    workspace = db.get(Workspace, actor.workspace_id)
    connected = service.connected_connectors_for_workspace(db, actor.workspace_id)
    def visible(entry: CatalogEntry) -> bool:
        return (settings.feature_advanced_studio or not entry.requires_connector
                or entry.requires_connector in REGISTERED_ADAPTERS)

    return CatalogResponse(
        industry=workspace.industry if workspace else "general",
        generated_by="runtime",
        capabilities=[_entry_out(item, connected) for item in CAPABILITIES if visible(item)],
        channels=[_entry_out(item, connected) for item in CHANNELS if visible(item)],
        autonomy=[_entry_out(item, connected) for item in AUTONOMY],
    )


# ---------------------------------------------------------------------------
# Agent CRUD
# ---------------------------------------------------------------------------


@router.get("", response_model=AgentListResponse)
def list_agents(
    actor: AgentActor = Depends(require_agent_permission("agents:read")),
    db: OrmSession = Depends(get_db),
) -> AgentListResponse:
    agents = service.list_agents(db, workspace_id=actor.workspace_id)
    return AgentListResponse(agents=[_agent_out(agent) for agent in agents])


@router.post("", response_model=AgentOut, status_code=status.HTTP_201_CREATED)
def create_agent(
    payload: AgentCreate,
    actor: AgentActor = Depends(require_agent_permission("agents:write")),
    db: OrmSession = Depends(get_db),
) -> AgentOut:
    try:
        agent = service.create_agent(
            db,
            workspace_id=actor.workspace_id,
            created_by=actor.user_id,
            name=payload.name,
            description=payload.description,
            purpose=payload.purpose,
            instructions=payload.instructions,
            capabilities=payload.capabilities,
            channel=payload.channel,
            autonomy=payload.autonomy,
        )
    except service.AgentError as exc:
        _raise_service_error(exc)
    return _agent_out(agent)


@router.get("/{agent_id}", response_model=AgentOut)
def get_agent(
    agent_id: str,
    actor: AgentActor = Depends(require_agent_permission("agents:read")),
    db: OrmSession = Depends(get_db),
) -> AgentOut:
    try:
        agent = service.get_agent(
            db, workspace_id=actor.workspace_id, agent_id=agent_id
        )
    except service.AgentError as exc:
        _raise_service_error(exc)
    return _agent_out(agent)


@router.patch("/{agent_id}", response_model=AgentOut)
def update_agent(
    agent_id: str,
    payload: AgentUpdate,
    actor: AgentActor = Depends(require_agent_permission("agents:write")),
    db: OrmSession = Depends(get_db),
) -> AgentOut:
    changes = payload.model_dump(exclude_unset=True)
    try:
        agent = service.update_agent(
            db,
            workspace_id=actor.workspace_id,
            agent_id=agent_id,
            changes=changes,
        )
    except service.AgentError as exc:
        _raise_service_error(exc)
    return _agent_out(agent)


@router.delete("/{agent_id}", response_model=SimpleResponse)
def delete_agent(
    agent_id: str,
    actor: AgentActor = Depends(require_agent_permission("agents:delete")),
    db: OrmSession = Depends(get_db),
) -> SimpleResponse:
    try:
        service.delete_agent(
            db, workspace_id=actor.workspace_id, agent_id=agent_id
        )
    except service.AgentError as exc:
        _raise_service_error(exc)
    return SimpleResponse(success=True, message="Agent deleted.")


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


@router.post("/{agent_id}/validate", response_model=ValidationReport)
def validate_agent(
    agent_id: str,
    actor: AgentActor = Depends(require_agent_permission("agents:read")),
    db: OrmSession = Depends(get_db),
) -> ValidationReport:
    try:
        agent = service.get_agent(
            db, workspace_id=actor.workspace_id, agent_id=agent_id
        )
    except service.AgentError as exc:
        _raise_service_error(exc)
    issues = service.validate_agent(agent, db=db)
    return ValidationReport(
        valid=len(issues) == 0,
        issues=[
            ValidationIssue(field=item["field"], message=item["message"])
            for item in issues
        ],
    )


@router.post("/{agent_id}/publish", response_model=AgentOut)
def publish_agent(
    agent_id: str,
    actor: AgentActor = Depends(require_agent_permission("agents:publish")),
    db: OrmSession = Depends(get_db),
) -> AgentOut:
    try:
        agent = service.publish_agent(
            db,
            workspace_id=actor.workspace_id,
            agent_id=agent_id,
            published_by=actor.user_id,
        )
    except service.AgentError as exc:
        _raise_service_error(exc)
    return _agent_out(agent)


@router.post("/{agent_id}/pause", response_model=AgentOut)
def pause_agent(
    agent_id: str,
    actor: AgentActor = Depends(require_agent_permission("agents:write")),
    db: OrmSession = Depends(get_db),
) -> AgentOut:
    try:
        agent = service.pause_agent(
            db, workspace_id=actor.workspace_id, agent_id=agent_id
        )
    except service.AgentError as exc:
        _raise_service_error(exc)
    return _agent_out(agent)


@router.post("/{agent_id}/duplicate", response_model=AgentOut)
def duplicate_agent(
    agent_id: str,
    actor: AgentActor = Depends(require_agent_permission("agents:write")),
    db: OrmSession = Depends(get_db),
) -> AgentOut:
    try:
        agent = service.duplicate_agent(
            db,
            workspace_id=actor.workspace_id,
            agent_id=agent_id,
            created_by=actor.user_id,
        )
    except service.AgentError as exc:
        _raise_service_error(exc)
    return _agent_out(agent)


@router.get("/{agent_id}/versions", response_model=AgentVersionListResponse)
def list_versions(
    agent_id: str,
    actor: AgentActor = Depends(require_agent_permission("agents:read")),
    db: OrmSession = Depends(get_db),
) -> AgentVersionListResponse:
    try:
        versions = service.list_versions(
            db, workspace_id=actor.workspace_id, agent_id=agent_id
        )
    except service.AgentError as exc:
        _raise_service_error(exc)
    return AgentVersionListResponse(
        versions=[_version_out(version) for version in versions]
    )


# ---------------------------------------------------------------------------
# Test preview
# ---------------------------------------------------------------------------


@router.post("/{agent_id}/test", response_model=AgentTestResponse)
def test_agent(
    agent_id: str,
    payload: AgentTestRequest,
    actor: AgentActor = Depends(require_agent_permission("agents:read")),
    db: OrmSession = Depends(get_db),
) -> AgentTestResponse:
    try:
        agent = service.get_agent(
            db, workspace_id=actor.workspace_id, agent_id=agent_id
        )
    except service.AgentError as exc:
        _raise_service_error(exc)
    result = service.test_agent(agent, message=payload.message)
    return AgentTestResponse(**result)
