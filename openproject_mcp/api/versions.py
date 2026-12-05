"""Versions (milestones / releases). Part of OpenProjectClient (issue #35)."""

import logging
from typing import Any, cast

from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.api.types import Collection, ProjectScope, Version

logger = logging.getLogger(__name__)


class VersionsGateway(Transport):
    """Versions (milestones / releases)."""

    async def get_versions(
        self, project_id: int | None = None, scope: ProjectScope = "projects"
    ) -> Collection[Version]:
        """
        Retrieve project versions.

        Args:
            project_id: Optional project ID to filter versions by project
            scope: The path prefix for project_id (compat.project_scope)

        Returns:
            Dict: API response containing versions
        """
        if project_id and scope == "workspaces":
            endpoint = f"/workspaces/{project_id}/versions"
        elif project_id:
            endpoint = f"/projects/{project_id}/versions"
        else:
            endpoint = "/versions"

        result = await self._request("GET", endpoint)

        return cast(Collection[Version], normalize_collection(result))

    async def create_version(self, project_id: int, data: dict[str, Any]) -> Version:
        """
        Create a new project version.

        Args:
            project_id: The project ID
            data: Version data including name, description, etc.

        Returns:
            Dict: Created version data
        """
        # Prepare payload
        payload = {
            "_links": {"definingProject": {"href": f"/api/v3/projects/{project_id}"}}
        }

        # Set required fields
        if "name" in data:
            payload["name"] = data["name"]
        if "description" in data:
            payload["description"] = {"raw": data["description"]}
        if "start_date" in data:
            payload["startDate"] = data["start_date"]
        if "end_date" in data:
            payload["endDate"] = data["end_date"]
        if "status" in data:
            payload["status"] = data["status"]

        return cast(Version, await self._request("POST", "/versions", payload))
