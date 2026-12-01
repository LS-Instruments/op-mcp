"""Sprints (OpenProject 17.3+, Backlogs module). Part of OpenProjectClient (issue #35)."""

import logging
from typing import Dict, Optional, Any
from urllib.parse import quote


from src.api.transport import Transport, normalize_collection

logger = logging.getLogger(__name__)


class SprintsGateway(Transport):
    """Sprints (OpenProject 17.3+, Backlogs module)."""

    async def get_sprints(
        self,
        project_id: Optional[int] = None,
        filters: Optional[str] = None,
        offset: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> Dict[str, Any]:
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
        if project_id:
            endpoint = f"/projects/{project_id}/sprints"
        else:
            endpoint = "/sprints"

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

        return normalize_collection(result)

    async def get_sprint(self, sprint_id: int) -> Dict[str, Any]:
        """
        Retrieve a single sprint by ID.

        Args:
            sprint_id: The sprint ID

        Returns:
            Dict: Sprint data
        """
        return await self._request("GET", f"/sprints/{sprint_id}")
