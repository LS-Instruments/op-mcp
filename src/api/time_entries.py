"""Time entries and their activities. Part of OpenProjectClient (issue #35)."""

import logging
from typing import Any, Dict, List, Optional, cast
from urllib.parse import quote


from src.api.transport import Transport
from src.api.types import Collection, TimeEntry

logger = logging.getLogger(__name__)


class TimeEntriesGateway(Transport):
    """Time entries and their activities."""

    async def get_time_entries(
        self, filters: Optional[str] = None, max_items: int = 1000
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

    async def create_time_entry(self, data: Dict[str, Any]) -> TimeEntry:
        """
        Create a new time entry.

        Args:
            data: Time entry data including work package, hours, etc.

        Returns:
            Dict: Created time entry data
        """
        # Prepare payload
        payload: Dict[str, Any] = {}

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
        self, time_entry_id: int, data: Dict[str, Any]
    ) -> TimeEntry:
        """
        Update an existing time entry.

        Args:
            time_entry_id: The time entry ID
            data: Update data including fields to modify

        Returns:
            Dict: Updated time entry data
        """
        payload: Dict[str, Any] = {}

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
        work_package_id: Optional[int] = None,
        project_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Time entry activities allowed in a context, from the time entry form.

        OpenProject has no activities collection endpoint (``GET
        /time_entries/activities`` is 404 on 14-17); activities are
        project-scoped and listed as the form's allowed values. The form is a
        dry run: nothing is created.

        Args:
            work_package_id: Work package the time would be logged on
            project_id: Project the time would be logged in (if no work package)

        Returns:
            List of activity dicts (``id``, ``name``, ``default`` ...); empty if
            the server lists none for this context
        """
        links: Dict[str, Any] = {}
        if work_package_id:
            links["workPackage"] = {"href": f"/api/v3/work_packages/{work_package_id}"}
        elif project_id:
            links["project"] = {"href": f"/api/v3/projects/{project_id}"}
        form = await self._request(
            "POST", "/time_entries/form", {"_links": links} if links else {}
        )
        activity = (form.get("_embedded") or {}).get("schema", {}).get("activity", {})
        return list((activity.get("_embedded") or {}).get("allowedValues") or [])
