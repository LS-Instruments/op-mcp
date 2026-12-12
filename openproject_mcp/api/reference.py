"""Reference data: work package types, statuses, priorities, a project's
categories. Part of OpenProjectClient (issue #35)."""

import logging
from typing import cast

from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.api.types import (
    Category,
    Collection,
    Priority,
    ProjectScope,
    Status,
    WorkPackageType,
)

logger = logging.getLogger(__name__)


class ReferenceDataGateway(Transport):
    """Reference data: work package types, statuses, priorities, a project's
    categories."""

    async def get_types(
        self, project_id: int | None = None, scope: ProjectScope = "projects"
    ) -> Collection[WorkPackageType]:
        """
        Retrieve available work package types.

        Args:
            project_id: Optional project ID to filter types by
            scope: The path prefix for project_id (compat.project_scope)

        Returns:
            Dict: API response containing types
        """
        if project_id and scope == "workspaces":
            endpoint = f"/workspaces/{project_id}/types"
        elif project_id:
            endpoint = f"/projects/{project_id}/types"
        else:
            endpoint = "/types"

        result = await self._request("GET", endpoint)

        return cast(Collection[WorkPackageType], normalize_collection(result))

    async def get_statuses(self) -> Collection[Status]:
        """
        Retrieve available work package statuses.

        Returns:
            Dict: API response containing statuses
        """
        result = await self._request("GET", "/statuses")

        return cast(Collection[Status], normalize_collection(result))

    async def get_priorities(self) -> Collection[Priority]:
        """
        Retrieve available work package priorities.

        Returns:
            Dict: API response containing priorities
        """
        result = await self._request("GET", "/priorities")

        return cast(Collection[Priority], normalize_collection(result))

    async def get_categories(
        self, project_id: int, scope: ProjectScope = "projects"
    ) -> Collection[Category]:
        """
        Retrieve a project's work package categories (#57).

        OpenProject 15-18 send them all at once, without paging, and only
        read them: categories are created, renamed and deleted in the web
        UI.

        Args:
            project_id: The project ID
            scope: The path prefix for project_id (compat.project_scope)

        Returns:
            Dict: API response containing the categories
        """
        if scope == "workspaces":
            endpoint = f"/workspaces/{project_id}/categories"
        else:
            endpoint = f"/projects/{project_id}/categories"

        result = await self._request("GET", endpoint)

        return cast(Collection[Category], normalize_collection(result))
