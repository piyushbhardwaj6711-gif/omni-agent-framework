"""Application service for property and project discovery."""

from __future__ import annotations

from domains.real_estate.services import PropertyMatchingService


class PropertyService:
    def __init__(self):
        self.search_properties = PropertyMatchingService().search

    def get_property(self, property_id, workspace_id):
        rows = self.search_properties(workspace_id=workspace_id, property_id=property_id)
        return rows[0] if rows else None

    def list_all_projects(self, workspace_id):
        rows = self.search_properties(workspace_id=workspace_id, limit=500)
        return list({(p.name, p.address.city): p for p in rows}.values())


# Singleton instance
property_service = PropertyService()
