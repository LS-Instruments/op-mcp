"""Projects (incl. subprojects). Part of OpenProjectClient (issue #35)."""

import json
import logging
from typing import Any, Dict, Optional, Union, cast
from urllib.parse import quote


from src.api.transport import Transport, normalize_collection
from src.api.types import Collection, Project

logger = logging.getLogger(__name__)


class ProjectsGateway(Transport):
    """Projects (incl. subprojects)."""

    async def get_projects(
        self,
        filters: Optional[str] = None,
        offset: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> Collection[Project]:
        """
        Retrieve one page of projects.

        Note that this returns a single page (OpenProject's default page size is
        20). Use get_all_projects() when the complete list is needed.

        Args:
            filters: Optional JSON-encoded filter string
            offset: Optional page number (OpenProject's ``offset`` is 1-based
                and counts pages, not items)
            page_size: Optional number of projects per page

        Returns:
            Dict: API response containing projects (``total`` is the size of
            the whole collection, not of this page)
        """
        endpoint = "/projects"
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

        return cast(Collection[Project], normalize_collection(result))

    async def get_all_projects(
        self,
        filters: Optional[str] = None,
        max_items: int = 1000,
        page_size: int = 100,
    ) -> Collection[Project]:
        """
        Retrieve every project matching the filters, following pagination.

        Args:
            filters: Optional JSON-encoded filter string
            max_items: Safety cap on the number of projects fetched
            page_size: Projects requested per page

        Returns:
            Collection dict with ``total`` and ``count`` (see _get_all_pages)
        """
        endpoint = "/projects"
        if filters:
            endpoint += f"?filters={quote(filters)}"
        return cast(
            Collection[Project],
            await self._get_all_pages(endpoint, max_items, page_size),
        )

    async def get_project(self, project_id: Union[int, str]) -> Project:
        """
        Retrieve a specific project by numeric ID or identifier.

        Args:
            project_id: The project ID, or the project identifier string

        Returns:
            Dict: Project data
        """
        return cast(
            Project,
            await self._request("GET", f"/projects/{quote(str(project_id), safe='')}"),
        )

    async def create_project(self, data: Dict[str, Any]) -> Project:
        """
        Create a new project.

        Args:
            data: Project data including name, identifier, description, etc.

        Returns:
            Dict: Created project data
        """
        # Prepare payload
        payload = {}

        # Set required fields
        if "name" in data:
            payload["name"] = data["name"]
        if "identifier" in data:
            payload["identifier"] = data["identifier"]
        if "description" in data:
            payload["description"] = {"raw": data["description"]}
        if "public" in data:
            payload["public"] = data["public"]
        if "status" in data:
            payload["status"] = data["status"]
        if "parent_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["parent"] = {
                "href": f"/api/v3/projects/{data['parent_id']}"
            }

        return cast(Project, await self._request("POST", "/projects", payload))

    async def update_project(self, project_id: int, data: Dict[str, Any]) -> Project:
        """
        Update an existing project.

        Args:
            project_id: The project ID
            data: Update data including fields to modify

        Returns:
            Dict: Updated project data
        """
        payload: Dict[str, Any] = {}

        # Add fields to update
        if "name" in data:
            payload["name"] = data["name"]
        if "identifier" in data:
            payload["identifier"] = data["identifier"]
        if "description" in data:
            payload["description"] = {"raw": data["description"]}
        if "public" in data:
            payload["public"] = data["public"]
        if "status" in data:
            payload["status"] = data["status"]
        if "parent_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["parent"] = {
                "href": f"/api/v3/projects/{data['parent_id']}"
            }

        return cast(
            Project,
            await self._patch_with_lock(
                f"/projects/{project_id}", lambda: self.get_project(project_id), payload
            ),
        )

    async def delete_project(self, project_id: int) -> bool:
        """
        Delete a project.

        Args:
            project_id: The project ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/projects/{project_id}")
        return True

    async def get_subprojects(self, parent_id: int) -> Collection[Project]:
        """
        Retrieve direct subprojects of a parent project.

        Args:
            parent_id: The parent project ID

        Returns:
            Dict: API response containing direct child projects
        """
        # Use parent_id filter for direct children only
        filters = json.dumps(
            [{"parent_id": {"operator": "=", "values": [str(parent_id)]}}]
        )
        return await self.get_all_projects(filters)

    async def validate_parent_project(
        self, parent_id: int, child_id: Optional[int] = None
    ) -> bool:
        """
        Validate if a project can be a parent.
        Uses the available_parent_projects endpoint.

        Args:
            parent_id: The parent project ID to validate
            child_id: Optional child project ID (for existing projects)

        Returns:
            bool: True if valid parent
        """
        endpoint = "/projects/available_parent_projects"
        if child_id:
            endpoint += f"?of={child_id}"

        result = await self._request("GET", endpoint)
        candidates = result.get("_embedded", {}).get("elements", [])

        return any(p.get("id") == parent_id for p in candidates)
