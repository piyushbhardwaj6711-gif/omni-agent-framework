"""Connector catalogue schemas.

The response intentionally contains no credential values, tokens, account
identifiers, or simulation flags. Only provider metadata, required
configuration *names*, and honest status fields are exposed.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel


class ConnectorOut(BaseModel):
    id: str
    name: str
    provider: str
    category: str
    description: str
    auth_type: str
    required_configuration: list[str]
    scopes: list[str]
    capabilities: list[str]
    setup_steps: list[str]
    docs_url: str
    available: bool
    connected: bool
    status: str
    status_label: str
    unavailable_reason: Optional[str] = None


class ConnectorListResponse(BaseModel):
    generated_by: str = "runtime"
    connectors: list[ConnectorOut]
