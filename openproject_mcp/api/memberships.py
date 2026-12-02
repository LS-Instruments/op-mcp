"""Project memberships. Part of OpenProjectClient (issue #35)."""

import json
import logging
from typing import Any, cast
from urllib.parse import quote

from openproject_mcp.api.transport import Transport
from openproject_mcp.api.types import Collection, Membership

logger = logging.getLogger(__name__)


class MembershipsGateway(Transport):
    """Project memberships."""

    async def get_memberships(
        self,
        project_id: int | None = None,
        user_id: int | None = None,
        max_items: int = 1000,
    ) -> Collection[Membership]:
        """
        Retrieve memberships.

        Args:
            project_id: Optional project ID to filter memberships by project
            user_id: Optional user ID to filter memberships by user

        Returns:
            Dict: API response containing memberships
        """
        endpoint = "/memberships"

        # Use filters instead of path-based filtering for better compatibility
        filters = []
        if project_id:
            filters.append({"project": {"operator": "=", "values": [str(project_id)]}})
        if user_id:
            # OpenProject calls the member a "principal" (user or group); there
            # is no "user" filter on memberships (400 InvalidQuery).
            filters.append({"principal": {"operator": "=", "values": [str(user_id)]}})

        if filters:
            filter_string = quote(json.dumps(filters))
            endpoint += f"?filters={filter_string}"

        return cast(
            Collection[Membership], await self._get_all_pages(endpoint, max_items)
        )

    async def get_membership(self, membership_id: int) -> Membership:
        """
        Retrieve a specific membership by ID.

        Args:
            membership_id: The membership ID

        Returns:
            Dict: Membership data
        """
        return cast(
            Membership, await self._request("GET", f"/memberships/{membership_id}")
        )

    async def create_membership(self, data: dict[str, Any]) -> Membership:
        """
        Create a new membership.

        Args:
            data: Membership data including project, user/group, and roles

        Returns:
            Dict: Created membership data
        """
        # Prepare payload
        payload: dict[str, Any] = {"_links": {}}

        # Set required fields
        if "project_id" in data:
            payload["_links"]["project"] = {
                "href": f"/api/v3/projects/{data['project_id']}"
            }
        if "user_id" in data:
            payload["_links"]["principal"] = {
                "href": f"/api/v3/users/{data['user_id']}"
            }
        elif "group_id" in data:
            payload["_links"]["principal"] = {
                "href": f"/api/v3/groups/{data['group_id']}"
            }
        if "role_ids" in data:
            payload["_links"]["roles"] = [
                {"href": f"/api/v3/roles/{role_id}"} for role_id in data["role_ids"]
            ]
        elif "role_id" in data:
            payload["_links"]["roles"] = [{"href": f"/api/v3/roles/{data['role_id']}"}]
        if "notification_message" in data:
            # OpenProject reads it from _meta, not the top level.
            payload["_meta"] = {
                "notificationMessage": {"raw": data["notification_message"]}
            }

        return cast(Membership, await self._request("POST", "/memberships", payload))

    async def update_membership(
        self, membership_id: int, data: dict[str, Any]
    ) -> Membership:
        """
        Update an existing membership.

        Args:
            membership_id: The membership ID
            data: Update data including fields to modify

        Returns:
            Dict: Updated membership data
        """
        payload: dict[str, Any] = {}

        # Add fields to update
        if "role_ids" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["roles"] = [
                {"href": f"/api/v3/roles/{role_id}"} for role_id in data["role_ids"]
            ]
        elif "role_id" in data:
            if "_links" not in payload:
                payload["_links"] = {}
            payload["_links"]["roles"] = [{"href": f"/api/v3/roles/{data['role_id']}"}]
        if "notification_message" in data:
            payload["_meta"] = {
                "notificationMessage": {"raw": data["notification_message"]}
            }

        return cast(
            Membership,
            await self._patch_with_lock(
                f"/memberships/{membership_id}",
                lambda: self.get_membership(membership_id),
                payload,
            ),
        )

    async def delete_membership(self, membership_id: int) -> bool:
        """
        Delete a membership.

        Args:
            membership_id: The membership ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/memberships/{membership_id}")
        return True
