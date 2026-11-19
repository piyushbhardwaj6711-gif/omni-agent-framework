"""Request/response schemas for the Agent Builder API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class CatalogEntryOut(BaseModel):
    id: str
    label: str
    description: str
    available: bool
    requires_connector: Optional[str] = None
    kind: str = "capability"


class CatalogResponse(BaseModel):
    industry: str
    generated_by: str = "runtime"
    capabilities: list[CatalogEntryOut]
    channels: list[CatalogEntryOut]
    autonomy: list[CatalogEntryOut]


class ValidationIssue(BaseModel):
    field: str
    message: str


class ValidationReport(BaseModel):
    valid: bool
    issues: list[ValidationIssue]


class AgentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=600)
    purpose: str = Field(default="", max_length=300)
    instructions: str = Field(default="", max_length=4000)
    capabilities: list[str] = Field(default_factory=list, max_length=12)
    channel: str = Field(default="internal_chat", max_length=40)
    autonomy: str = Field(default="suggest", max_length=40)


class AgentUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=600)
    purpose: Optional[str] = Field(default=None, max_length=300)
    instructions: Optional[str] = Field(default=None, max_length=4000)
    capabilities: Optional[list[str]] = Field(default=None, max_length=12)
    channel: Optional[str] = Field(default=None, max_length=40)
    autonomy: Optional[str] = Field(default=None, max_length=40)


class AgentOut(BaseModel):
    id: str
    name: str
    description: str
    purpose: str
    instructions: str
    capabilities: list[str]
    channel: str
    autonomy: str
    status: str
    version: int
    validation: ValidationReport
    created_by: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    published_at: Optional[datetime] = None


class AgentListResponse(BaseModel):
    agents: list[AgentOut]


class AgentVersionOut(BaseModel):
    id: str
    version: int
    snapshot: dict[str, Any]
    created_by: Optional[str] = None
    created_at: datetime


class AgentVersionListResponse(BaseModel):
    versions: list[AgentVersionOut]


class AgentTestRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


class AgentTestResponse(BaseModel):
    source: str
    intent: str
    entities: dict[str, Any]
    matched_capability: str
    capability_enabled: bool
    capability_available: bool
    tool_available: bool
    notes: list[str]
    response_preview: Optional[str] = None


class SimpleResponse(BaseModel):
    success: bool
    message: str = ""
