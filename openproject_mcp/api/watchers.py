"""The watchers of a work package. Part of OpenProjectClient (issue #35)."""

from typing import cast
from urllib.parse import urlencode

from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.api.types import Collection, User


class WatchersGateway(Transport):
    """The watchers of a work package (#53)."""

    async def list_work_package_watchers(
        self, work_package_id: int
    ) -> Collection[User]:
        """The users watching a work package: GET
        /work_packages/{id}/watchers (15-18), whole, without paging. Locked
        users are left out. 403 without the permission to view watchers."""
        result = await self._request(
            "GET", f"/work_packages/{work_package_id}/watchers"
        )
        return cast(Collection[User], normalize_collection(result))

    async def list_available_watchers(
        self,
        work_package_id: int,
        offset: int | None = None,
        page_size: int | None = None,
    ) -> Collection[User]:
        """One page of the users OpenProject proposes as new watchers: GET
        /work_packages/{id}/available_watchers (15-18). ``offset`` is
        OpenProject's 1-based page number. 403 without the permission to add
        watchers."""
        params: dict[str, int] = {}
        if offset is not None:
            params["offset"] = offset
        if page_size is not None:
            params["pageSize"] = page_size
        endpoint = f"/work_packages/{work_package_id}/available_watchers"
        if params:
            endpoint += "?" + urlencode(params)
        result = await self._request("GET", endpoint)
        return cast(Collection[User], normalize_collection(result))

    async def add_work_package_watcher(
        self, work_package_id: int, user_id: int
    ) -> User:
        """Make a user watch a work package. OpenProject answers with the
        user: 201, or 200 when they were watching it already."""
        payload = {"user": {"href": f"/api/v3/users/{user_id}"}}
        return cast(
            User,
            await self._request(
                "POST", f"/work_packages/{work_package_id}/watchers", payload
            ),
        )

    async def remove_work_package_watcher(
        self, work_package_id: int, user_id: int
    ) -> bool:
        """Stop a user watching a work package: 204, also when they weren't
        watching it. Returns True."""
        await self._request(
            "DELETE", f"/work_packages/{work_package_id}/watchers/{user_id}"
        )
        return True
