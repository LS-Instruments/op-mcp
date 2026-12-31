"""Work packages: CRUD, forms, comments, activities, hierarchy. Part of OpenProjectClient (issue #35)."""

import json
import logging
from collections.abc import Mapping
from typing import Any, cast
from urllib.parse import quote

from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.api.types import Activity, Collection, ProjectScope, WorkPackage

logger = logging.getLogger(__name__)


class WorkPackagesGateway(Transport):
    """Work packages: CRUD, forms, comments, activities, hierarchy."""

    async def get_work_packages(
        self,
        project_id: int | None = None,
        filters: str | None = None,
        offset: int | None = None,
        page_size: int | None = None,
        sort_by: str | None = None,
        scope: ProjectScope = "projects",
    ) -> Collection[WorkPackage]:
        """
        Retrieve work packages.

        Args:
            project_id: Optional project ID to filter by
            filters: Optional JSON-encoded filter string
            offset: Optional starting index for pagination
            page_size: Optional number of results per page
            sort_by: Optional JSON-encoded sort criteria, applied by the server
                before paging (e.g. [["dueDate", "asc"]])
            scope: The path prefix for project_id (compat.project_scope)

        Returns:
            Dict: API response containing work packages
        """
        if project_id and scope == "workspaces":
            endpoint = f"/workspaces/{project_id}/work_packages"
        elif project_id:
            endpoint = f"/projects/{project_id}/work_packages"
        else:
            endpoint = "/work_packages"

        # Build query parameters
        query_params = []
        if filters:
            encoded_filters = quote(filters)
            query_params.append(f"filters={encoded_filters}")
        if offset is not None:
            query_params.append(f"offset={offset}")
        if page_size is not None:
            query_params.append(f"pageSize={page_size}")
        if sort_by:
            query_params.append(f"sortBy={quote(sort_by)}")

        if query_params:
            endpoint += "?" + "&".join(query_params)

        result = await self._request("GET", endpoint)

        return cast(Collection[WorkPackage], normalize_collection(result))

    async def get_all_work_packages(
        self, filters: str | None = None, max_items: int = 1000
    ) -> Collection[WorkPackage]:
        """
        Every work package matching ``filters``, across all projects the API
        key can see, at most ``max_items`` (``count`` below ``total`` when the
        cap cut the list).

        Args:
            filters: JSON-encoded filter string
            max_items: Safety cap on the number of work packages read

        Returns:
            Dict: A collection of the work packages read
        """
        endpoint = "/work_packages"
        if filters:
            endpoint += f"?filters={quote(filters)}"
        return cast(
            Collection[WorkPackage], await self._get_all_pages(endpoint, max_items)
        )

    async def get_work_package(self, work_package_id: int | str) -> WorkPackage:
        """
        Retrieve a specific work package by ID.

        Args:
            work_package_id: The work package ID, or on OpenProject 17.4+ a
                project-based one such as "PROJ-42" (letters, digits, "_"
                and "-" only: params.WORK_PACKAGE_REF_PATTERN)

        Returns:
            Dict: Work package data
        """
        return cast(
            WorkPackage, await self._request("GET", f"/work_packages/{work_package_id}")
        )

    async def create_work_package(self, data: dict[str, Any]) -> WorkPackage:
        """
        Create a new work package.

        Args:
            data: Work package data including project, subject, type, etc.

        Returns:
            Dict: Created work package data
        """
        # Prepare initial payload for form
        form_payload: dict[str, Any] = {"_links": {}}

        # Set required links
        if "project" in data:
            form_payload["_links"]["project"] = {
                "href": f"/api/v3/projects/{data['project']}"
            }
        if "type" in data:
            form_payload["_links"]["type"] = {"href": f"/api/v3/types/{data['type']}"}

        # Set subject if provided
        if "subject" in data:
            form_payload["subject"] = data["subject"]

        # Get form with initial payload
        form = await self._read_form("/work_packages/form", form_payload)

        # Use form payload and add additional fields
        payload = form.get("payload", form_payload)
        payload["lockVersion"] = form.get("lockVersion", 0)

        # Add optional fields
        if "description" in data:
            payload["description"] = {"raw": data["description"]}
        if "priority_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["priority"] = {
                "href": f"/api/v3/priorities/{data['priority_id']}"
            }
        if "assignee_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["assignee"] = {
                "href": f"/api/v3/users/{data['assignee_id']}"
            }
        if "version_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["version"] = {
                "href": f"/api/v3/versions/{data['version_id']}"
            }
            # OpenProject 17.8+ has targetVersions instead, by default (#161):
            # the form's schema says which one this server has.
            schema = form.get("_embedded", {}).get("schema", {})
            _use_target_versions(payload, schema)
        if "parent_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["parent"] = {
                "href": f"/api/v3/work_packages/{data['parent_id']}"
            }
        if "category_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["category"] = {
                "href": f"/api/v3/categories/{data['category_id']}"
            }

        # Add date fields (ISO 8601 format: YYYY-MM-DD)
        if "startDate" in data:
            payload["startDate"] = data["startDate"]
        if "dueDate" in data:
            payload["dueDate"] = data["dueDate"]
        if "date" in data:
            payload["date"] = data["date"]

        # Custom fields (customField1, customField2, ...): list/user/version-type
        # values arrive as {"href": ...} and go under _links; text/number/date
        # values are set directly on the payload.
        for key, value in data.items():
            if key.startswith("customField"):
                if isinstance(value, dict) and "href" in value:
                    if "_links" not in payload:
                        payload["_links"] = {}
                    payload["_links"][key] = value
                else:
                    payload[key] = value

        # Create work package
        return cast(WorkPackage, await self._request("POST", "/work_packages", payload))

    @staticmethod
    def _build_wp_payload(data: Mapping[str, Any]) -> dict[str, Any]:
        """
        Translate tool-level work package fields into an API v3 request body.

        Shared by update_work_package and the form endpoints, so a form preview
        sends exactly what an update would. The caller adds ``lockVersion``.

        Args:
            data: Fields keyed as the tools use them (subject, type_id,
                status_id, category_id, project_id, startDate, customFieldN,
                ...)

        Returns:
            Dict: Request body (plain attributes plus ``_links``)
        """
        payload: dict[str, Any] = {}
        links: dict[str, Any] = {}

        link_fields = {
            "type_id": ("type", "types"),
            "status_id": ("status", "statuses"),
            "priority_id": ("priority", "priorities"),
            "assignee_id": ("assignee", "users"),
            "version_id": ("version", "versions"),
            "category_id": ("category", "categories"),
            # Setting the project moves the work package to another project.
            "project_id": ("project", "projects"),
        }
        for key, (link, collection) in link_fields.items():
            if key in data:
                # None clears the link (e.g. no assignee, no version)
                value = data[key]
                href = None if value is None else f"/api/v3/{collection}/{value}"
                links[link] = {"href": href}

        if "subject" in data:
            payload["subject"] = data["subject"]
        if "description" in data:
            payload["description"] = {"raw": data["description"] or ""}
        if "percentage_done" in data:
            payload["percentageDone"] = data["percentage_done"]
        if "schedule_manually" in data:
            payload["scheduleManually"] = data["schedule_manually"]
        if "parent_id" in data:
            if data["parent_id"] is None:
                links["parent"] = {"href": None}  # remove parent
            else:
                links["parent"] = {"href": f"/api/v3/work_packages/{data['parent_id']}"}

        # Date fields (ISO 8601 format: YYYY-MM-DD)
        for key in ("startDate", "dueDate", "date"):
            if key in data:
                payload[key] = data[key]

        # Custom fields (customField1, customField2, ...): list/user/version-type
        # values arrive as {"href": ...} and go under _links; text/number/date
        # values are set directly on the payload.
        for key, value in data.items():
            if key.startswith("customField"):
                if isinstance(value, dict) and "href" in value:
                    links[key] = value
                else:
                    payload[key] = value

        if links:
            payload["_links"] = links
        return payload

    async def update_work_package(
        self,
        work_package_id: int,
        data: Mapping[str, Any],
        current: Mapping[str, Any] | None = None,
    ) -> WorkPackage:
        """
        Update an existing work package.

        Args:
            work_package_id: The work package ID
            data: Update data including fields to modify
            current: The work package as just fetched, if the caller already
                has it; used for the first attempt instead of reading again
                (a 409 conflict still re-reads)

        Returns:
            Dict: Updated work package data
        """
        payload = self._build_wp_payload(data)
        if "version" in payload.get("_links", {}):
            # Which version link the server has shows on the work package (#161).
            if current is None:
                current = await self.get_work_package(work_package_id)
            _use_target_versions(payload, current.get("_links", {}))
        return cast(
            WorkPackage,
            await self._patch_with_lock(
                f"/work_packages/{work_package_id}",
                lambda: self.get_work_package(work_package_id),
                payload,
                current=current,
            ),
        )

    async def get_work_package_form(
        self,
        work_package_id: int,
        changes: Mapping[str, Any] | None = None,
        current: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Fetch the edit form of a work package, optionally with proposed changes.

        The form is a dry run: nothing is saved. Its ``_embedded.payload`` shows
        the values OpenProject would end up with, ``_embedded.schema`` the
        allowed values for each field in that state, and
        ``_embedded.validationErrors`` what an update would be rejected for.

        Args:
            work_package_id: The work package ID
            changes: Proposed changes, keyed as for update_work_package
            current: The work package as just fetched, if the caller has it

        Returns:
            Dict: Form resource
        """
        if current is None:
            current = await self.get_work_package(work_package_id)
        payload = self._build_wp_payload(changes or {})
        _use_target_versions(payload, current.get("_links", {}))
        if "lockVersion" in current:
            payload["lockVersion"] = current["lockVersion"]
        return await self._read_form(f"/work_packages/{work_package_id}/form", payload)

    async def get_create_form(
        self,
        project_id: int | str,
        changes: dict[str, Any] | None = None,
        scope: ProjectScope = "projects",
    ) -> dict[str, Any]:
        """
        Fetch the create form for a new work package in a project.

        Args:
            project_id: Project ID or identifier
            changes: Proposed initial values, keyed as for update_work_package
            scope: The path prefix for project_id (compat.project_scope)

        Returns:
            Dict: Form resource (see get_work_package_form)
        """
        project = quote(str(project_id), safe="")
        if scope == "workspaces":
            endpoint = f"/workspaces/{project}/work_packages/form"
        else:
            endpoint = f"/projects/{project}/work_packages/form"
        return await self._read_form(endpoint, self._build_wp_payload(changes or {}))

    async def get_work_package_schema(
        self, project_id: int, type_id: int
    ) -> dict[str, Any]:
        """
        Fetch the schema of a project's work packages of one type: GET
        /work_packages/schemas/{project}-{type} (15-18).

        It has the fields the type shows in the project, each with its name,
        type and whether it is required, but not the values a field accepts:
        the create form has those (get_create_form). OpenProject also answers
        for a type the project doesn't use.

        Args:
            project_id: The project ID
            type_id: The type ID

        Returns:
            Dict: Schema resource
        """
        schema = f"{project_id}-{type_id}"
        return await self._request("GET", f"/work_packages/schemas/{schema}")

    async def delete_work_package(self, work_package_id: int) -> bool:
        """
        Delete a work package.

        Args:
            work_package_id: The work package ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/work_packages/{work_package_id}")
        return True

    async def add_work_package_comment(
        self, work_package_id: int, comment: str, internal: bool = False
    ) -> dict[str, Any]:
        """
        Add a comment/activity to a work package.

        Args:
            work_package_id: The work package ID
            comment: Comment text (supports markdown)
            internal: Whether the comment is internal (visible only to team members)

        Returns:
            Dict: API response containing the created activity
        """
        payload: dict[str, Any] = {"comment": {"format": "markdown", "raw": comment}}

        if internal:
            payload["internal"] = internal

        return await self._request(
            "POST", f"/work_packages/{work_package_id}/activities", payload
        )

    async def get_work_package_activities(
        self, work_package_id: int
    ) -> Collection[Activity]:
        """
        Retrieve activities (comments, changes) for a work package.

        Args:
            work_package_id: The work package ID

        Returns:
            Dict: API response containing activities
        """
        result = await self._request(
            "GET", f"/work_packages/{work_package_id}/activities"
        )

        return cast(Collection[Activity], normalize_collection(result))

    async def get_activity(self, activity_id: int) -> Activity:
        """One entry of a work package's activity history: GET
        /activities/{id} (15-18). 404 also for one the API key can't see, and
        500 for the activity of anything but a work package, such as a
        project's (recorded on 15-18)."""
        return cast(Activity, await self._request("GET", f"/activities/{activity_id}"))

    async def update_work_package_comment(
        self, activity_id: int, comment: str
    ) -> Activity:
        """Replace an activity's comment: PATCH /activities/{id} (15-18),
        with the text as a plain string, not the object a new comment takes.
        OpenProject answers with the activity. It has no lock version, and
        OpenProject keeps no copy of the text before."""
        return cast(
            Activity,
            await self._request(
                "PATCH", f"/activities/{activity_id}", {"comment": comment}
            ),
        )

    async def set_work_package_parent(
        self, work_package_id: int, parent_id: int
    ) -> WorkPackage:
        """
        Set a parent for a work package (create parent-child relationship).

        Args:
            work_package_id: The work package ID to become a child
            parent_id: The work package ID to become the parent

        Returns:
            Dict: Updated work package data
        """
        payload = {
            "_links": {"parent": {"href": f"/api/v3/work_packages/{parent_id}"}},
        }
        return cast(
            WorkPackage,
            await self._patch_with_lock(
                f"/work_packages/{work_package_id}",
                lambda: self.get_work_package(work_package_id),
                payload,
            ),
        )

    async def remove_work_package_parent(self, work_package_id: int) -> WorkPackage:
        """
        Remove parent relationship from a work package (make it top-level).

        Args:
            work_package_id: The work package ID to remove parent from

        Returns:
            Dict: Updated work package data
        """
        payload = {"_links": {"parent": None}}
        return cast(
            WorkPackage,
            await self._patch_with_lock(
                f"/work_packages/{work_package_id}",
                lambda: self.get_work_package(work_package_id),
                payload,
            ),
        )

    async def list_work_package_children(
        self,
        parent_id: int,
        include_descendants: bool = False,
        offset: int | None = None,
        page_size: int | None = None,
    ) -> Collection[WorkPackage]:
        """
        List all child work packages of a parent.

        Args:
            parent_id: The parent work package ID
            include_descendants: If True, includes grandchildren and below
            offset: Optional starting index for pagination
            page_size: Optional number of results per page

        Returns:
            Dict: API response containing child work packages
        """
        if include_descendants:
            # Use descendants filter to get all levels
            filters = json.dumps(
                [{"descendantsOf": {"operator": "=", "values": [str(parent_id)]}}]
            )
        else:
            # Use parent filter to get direct children only
            filters = json.dumps(
                [{"parent": {"operator": "=", "values": [str(parent_id)]}}]
            )

        # Build query parameters
        query_params = [f"filters={quote(filters)}"]
        if offset is not None:
            query_params.append(f"offset={offset}")
        if page_size is not None:
            query_params.append(f"pageSize={page_size}")

        endpoint = "/work_packages?" + "&".join(query_params)
        result = await self._request("GET", endpoint)

        return cast(Collection[WorkPackage], normalize_collection(result))


def _use_target_versions(payload: dict[str, Any], fields: Mapping[str, Any]) -> None:
    """Rewrite a ``version`` link in ``payload`` for servers whose work
    packages have ``targetVersions`` instead (#161): OpenProject 17.8+ while
    the work_package_multiple_versions setting is on, its default.

    ``fields`` is a work package's ``_links`` or a form's schema: whichever of
    the two names it holds is the one the server knows. With the setting on,
    17.9 accepts and ignores a ``version`` link, so sending the wrong one
    would silently do nothing. When it holds both (17.7, or 17.8+ with the
    setting off), ``version`` is writable and stays.
    """
    links = payload.get("_links", {})
    if "version" not in links or "targetVersions" not in fields or "version" in fields:
        return
    version = links.pop("version")
    links["targetVersions"] = [version] if version.get("href") else []
