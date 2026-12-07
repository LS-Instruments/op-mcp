"""Time entries and their activities. Part of OpenProjectClient (issue #35)."""

import logging
from typing import Any, cast
from urllib.parse import quote

from openproject_mcp.api.transport import Transport
from openproject_mcp.api.types import Collection, TimeEntry, TimeEntryActivity

logger = logging.getLogger(__name__)


class TimeEntriesGateway(Transport):
    """Time entries and their activities."""

    async def get_time_entries(
        self, filters: str | None = None, max_items: int = 1000
    ) -> Collection[TimeEntry]:
        """
        Retrieve time entries.

        Args:
            filters: Optional JSON-encoded filter string

        Returns:
            Dict: API response containing time entries
        """
        endpoint = "/time_entries"
        if filters:
            encoded_filters = quote(filters)
            endpoint += f"?filters={encoded_filters}"

        return cast(
            Collection[TimeEntry], await self._get_all_pages(endpoint, max_items)
        )

    async def create_time_entry(self, data: dict[str, Any]) -> TimeEntry:
        """
        Create a new time entry.

        Args:
            data: Time entry data including work package, hours, etc.

        Returns:
            Dict: Created time entry data
        """
        # Prepare payload
        payload: dict[str, Any] = {}

        # Set required fields
        if "work_package_id" in data:
            payload["_links"] = {
                "workPackage": {
                    "href": f"/api/v3/work_packages/{data['work_package_id']}"
                }
            }
        if "hours" in data:
            payload["hours"] = f"PT{data['hours']}H"
        if "spent_on" in data:
            payload["spentOn"] = data["spent_on"]
        if "comment" in data:
            payload["comment"] = {"raw": data["comment"]}
        if "activity_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["activity"] = {
                "href": f"/api/v3/time_entries/activities/{data['activity_id']}"
            }
        if "user_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["user"] = {"href": f"/api/v3/users/{data['user_id']}"}

        return cast(TimeEntry, await self._request("POST", "/time_entries", payload))

    async def update_time_entry(
        self, time_entry_id: int, data: dict[str, Any]
    ) -> TimeEntry:
        """
        Update an existing time entry.

        Args:
            time_entry_id: The time entry ID
            data: Update data including fields to modify

        Returns:
            Dict: Updated time entry data
        """
        payload: dict[str, Any] = {}

        # Add fields to update
        if "hours" in data:
            payload["hours"] = f"PT{data['hours']}H"
        if "spent_on" in data:
            payload["spentOn"] = data["spent_on"]
        if "comment" in data:
            payload["comment"] = {"raw": data["comment"]}
        if "activity_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["activity"] = {
                "href": f"/api/v3/time_entries/activities/{data['activity_id']}"
            }

        return cast(
            TimeEntry,
            await self._patch_with_lock(
                f"/time_entries/{time_entry_id}",
                lambda: self._request("GET", f"/time_entries/{time_entry_id}"),
                payload,
            ),
        )

    async def delete_time_entry(self, time_entry_id: int) -> bool:
        """
        Delete a time entry.

        Args:
            time_entry_id: The time entry ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/time_entries/{time_entry_id}")
        return True

    async def get_time_entry_activities(
        self,
        work_package_id: int | None = None,
        project_id: int | None = None,
    ) -> list[TimeEntryActivity]:
        """
        Time entry activities allowed in a context, from the time entry form.

        OpenProject has no activities collection endpoint (``GET
        /time_entries/activities`` isn't in the API spec of 15-18); activities are
        project-scoped and listed as the form's allowed values. The form is a
        dry run: nothing is created.

        Args:
            work_package_id: Work package the time would be logged on
            project_id: Project the time would be logged in (if no work package)

        Returns:
            List of activity dicts (``id``, ``name``, ``default`` ...); empty if
            the server lists none for this context
        """
        links: dict[str, Any] = {}
        if work_package_id:
            links["workPackage"] = {"href": f"/api/v3/work_packages/{work_package_id}"}
        elif project_id:
            links["project"] = {"href": f"/api/v3/projects/{project_id}"}
        form = await self._read_form(
            "/time_entries/form", {"_links": links} if links else {}
        )
        return allowed_activities(form)


def allowed_activities(form: dict[str, Any]) -> list[TimeEntryActivity]:
    """The activities a time entry form allows: its schema's
    ``activity._embedded.allowedValues``; empty if it lists none."""
    activity = (form.get("_embedded") or {}).get("schema", {}).get("activity", {})
    return list((activity.get("_embedded") or {}).get("allowedValues") or [])
