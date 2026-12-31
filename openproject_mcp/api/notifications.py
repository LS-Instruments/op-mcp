"""The API key's user's in-app notifications. Part of OpenProjectClient
(issue #35)."""

from typing import cast
from urllib.parse import urlencode

from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.api.types import Collection, Notification


class NotificationsGateway(Transport):
    """The notifications OpenProject shows the API key's user (#55)."""

    async def get_notifications(
        self,
        filters: str | None = None,
        sort_by: str | None = None,
        offset: int | None = None,
        page_size: int | None = None,
    ) -> Collection[Notification]:
        """One page of the user's own notifications: GET /notifications
        (15-18). ``filters`` and ``sort_by`` are JSON-encoded, ``offset`` is
        OpenProject's 1-based page number. 400 for a reason or a notification
        ID the filter doesn't accept."""
        params: dict[str, str | int] = {}
        if filters:
            params["filters"] = filters
        if sort_by:
            params["sortBy"] = sort_by
        if offset is not None:
            params["offset"] = offset
        if page_size is not None:
            params["pageSize"] = page_size
        endpoint = "/notifications"
        if params:
            endpoint += "?" + urlencode(params)
        result = await self._request("GET", endpoint)
        return cast(Collection[Notification], normalize_collection(result))

    async def mark_notifications_read(self, filters: str) -> bool:
        """Mark every notification the filters select as read: POST
        /notifications/read_ian, 204. Without filters OpenProject would mark
        them all, so they are required. Returns True."""
        query = urlencode({"filters": filters})
        await self._request("POST", f"/notifications/read_ian?{query}")
        return True

    async def mark_notifications_unread(self, filters: str) -> bool:
        """The reverse: POST /notifications/unread_ian, 204. Returns True."""
        query = urlencode({"filters": filters})
        await self._request("POST", f"/notifications/unread_ian?{query}")
        return True
