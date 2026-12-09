"""Sprints (OpenProject 17.3+, Backlogs module). Part of OpenProjectClient (issue #35)."""

import logging
from typing import cast
from urllib.parse import quote

from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.api.types import Collection, Sprint

logger = logging.getLogger(__name__)


class SprintsGateway(Transport):
    """Sprints (OpenProject 17.3+, Backlogs module)."""

    async def get_sprints(
        self,
        project_id: int | None = None,
        filters: str | None = None,
        offset: int | None = None,
        page_size: int | None = None,
    ) -> Collection[Sprint]:
        """
        Retrieve sprints, optionally scoped to a project.

        Args:
            project_id: Optional project ID to scope the listing
            filters: Optional JSON-encoded filter string
            offset: Optional starting index for pagination
            page_size: Optional number of results per page

        Returns:
            Dict: API response containing sprints
        """
        endpoint = f"/projects/{project_id}/sprints" if project_id else "/sprints"

        query_params = []
        if filters:
            query_params.append(f"filters={quote(filters)}")
        if offset is not None:
            query_params.append(f"offset={offset}")
        if page_size is not None:
            query_params.append(f"pageSize={page_size}")

        if query_params:
            endpoint += "?" + "&".join(query_params)

        result = await self._request("GET", endpoint)

        return cast(Collection[Sprint], normalize_collection(result))

    async def get_sprint(self, sprint_id: int) -> Sprint:
        """
        Retrieve a single sprint by ID.

        Args:
            sprint_id: The sprint ID

        Returns:
            Dict: Sprint data
        """
        return cast(Sprint, await self._request("GET", f"/sprints/{sprint_id}"))
