"""Projects (incl. subprojects). Part of OpenProjectClient (issue #35)."""

import json
import logging
import re
from typing import Any, cast
from urllib.parse import quote, urlsplit

from openproject_mcp.api.errors import UnreadableAnswer
from openproject_mcp.api.transport import (
    REDIRECT_STATUSES,
    Transport,
    normalize_collection,
)
from openproject_mcp.api.types import Collection, JobStatus, Project, ProjectStorage

logger = logging.getLogger(__name__)

# Where OpenProject 15-18 redirect a copy to: its background job's status,
# "/api/v3/job_statuses/<uuid>" (#571), under the path OpenProject is
# installed at, if any.
_JOB_STATUS = re.compile(r"/api/v3/job_statuses/([0-9A-Za-z-]+)/?$")


class ProjectsGateway(Transport):
    """Projects (incl. subprojects)."""

    async def get_projects(
        self,
        filters: str | None = None,
        offset: int | None = None,
        page_size: int | None = None,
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
        filters: str | None = None,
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

    async def get_project(self, project_id: int | str) -> Project:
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

    async def create_project(self, data: dict[str, Any]) -> Project:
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
        if "parent_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["parent"] = {
                "href": f"/api/v3/projects/{data['parent_id']}"
            }

        return cast(Project, await self._request("POST", "/projects", payload))

    async def update_project(self, project_id: int, data: dict[str, Any]) -> Project:
        """
        Update an existing project.

        Args:
            project_id: The project ID
            data: Update data including fields to modify

        Returns:
            Dict: Updated project data
        """
        payload: dict[str, Any] = {}

        # Add fields to update
        if "name" in data:
            payload["name"] = data["name"]
        if "identifier" in data:
            payload["identifier"] = data["identifier"]
        if "description" in data:
            payload["description"] = {"raw": data["description"]}
        if "public" in data:
            payload["public"] = data["public"]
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

    async def set_project_active(self, project_id: int, active: bool) -> Project:
        """
        Archive a project (``active=False``) or restore it.

        OpenProject 15-18 archive its subprojects too; restoring one doesn't
        restore them. Who may archive a project may no longer read it after,
        so use this answer rather than reading the project again.

        Args:
            project_id: The project ID
            active: False to archive the project, True to restore it

        Returns:
            Dict: The project after the change
        """
        return cast(
            Project,
            await self._request("PATCH", f"/projects/{project_id}", {"active": active}),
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

    async def get_project_copy_form(
        self, project_id: int, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """The form of a copy of project ``project_id`` (OpenProject 15-18):
        the payload the copy would store, and in its schema one Boolean per
        part that can be copied (``copyWorkPackages``, ...; at ``_meta``),
        each with a description that counts the project's objects of that
        kind ("26 objects of this type"). It saves nothing (#571)."""
        return await self._read_form(f"/projects/{project_id}/copy/form", payload)

    async def copy_project(self, project_id: int, payload: dict[str, Any]) -> str:
        """Start copying project ``project_id``; return the ID of the copy's
        background job.

        OpenProject 15-18 answer a copy they accept with 303 See Other to the
        job's status, ``/api/v3/job_statuses/<uuid>`` (#571), which
        ``get_job_status`` reads; the redirect isn't followed. A copy refused
        at once (a taken identifier, a parent the key can't use: 422; a
        project it can't see: 404) raises its error, and starts no job. Any
        other answer raises UnreadableAnswer: OpenProject may have started
        the copy all the same.
        """
        url = f"{self.base_url}/api/v3/projects/{project_id}/copy"
        response = await self._send(
            "POST", url, headers=self.headers, json=payload, allow_redirects=False
        )
        if response.status >= 400:
            raise self._api_error(response.status, response.text, response.headers)
        try:
            path = urlsplit(response.headers.get("Location") or "").path
        except ValueError:  # not a URL, such as an invalid IPv6 host
            path = ""
        match = _JOB_STATUS.search(path)
        if response.status in REDIRECT_STATUSES and match:
            return match.group(1)
        raise UnreadableAnswer(
            f"The answer to POST /api/v3/projects/{project_id}/copy (HTTP "
            f"{response.status}) doesn't lead to a copy job, where OpenProject "
            "redirects to /api/v3/job_statuses/<id>. OpenProject may have "
            "started the copy all the same: check before retrying."
        )

    async def get_job_status(self, job_id: str) -> JobStatus:
        """The status of a background job, such as a project copy
        (``/api/v3/job_statuses/<uuid>``, in no recorded spec of OpenProject
        15-18; #571). A finished copy links its new project in
        ``payload._links.project``."""
        return cast(
            JobStatus,
            await self._request("GET", f"/job_statuses/{quote(job_id, safe='')}"),
        )

    async def get_project_storages(
        self, filters: str | None = None
    ) -> Collection[ProjectStorage]:
        """
        Retrieve the file storages projects use (#540).

        OpenProject 15-18 send them all at once, without paging, leave out
        those of a project where the API key lacks "View file links", and
        only read them: linking a storage to a project is done in the web UI.

        Args:
            filters: Optional JSON-encoded filter string

        Returns:
            Dict: API response containing the project storages
        """
        endpoint = "/project_storages"
        if filters:
            endpoint += f"?filters={quote(filters)}"
        result = await self._request("GET", endpoint)
        return cast(Collection[ProjectStorage], normalize_collection(result))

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
        self, parent_id: int, child_id: int | None = None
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
