"""Users, roles and the current user's permissions. Part of OpenProjectClient (issue #35)."""

from typing import cast
from urllib.parse import quote

from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.api.types import Collection, Named, User


class UsersGateway(Transport):
    """Users, roles and the current user's permissions."""

    async def get_users(
        self, filters: str | None = None, max_items: int = 1000
    ) -> Collection[User]:
        """
        Retrieve users.

        Args:
            filters: Optional JSON-encoded filter string

        Returns:
            Dict: API response containing users
        """
        endpoint = "/users"
        if filters:
            encoded_filters = quote(filters)
            endpoint += f"?filters={encoded_filters}"

        return cast(Collection[User], await self._get_all_pages(endpoint, max_items))

    async def get_user(self, user_id: int) -> User:
        """
        Retrieve a specific user by ID.

        Args:
            user_id: The user ID

        Returns:
            Dict: User data
        """
        return cast(User, await self._request("GET", f"/users/{user_id}"))

    async def check_permissions(self) -> User:
        """
        The user the API key belongs to (GET /users/me).

        A failed request raises, like every other call, so the tool reports
        it with its category (Access denied for a wrong key, Internal error
        naming OPENPROJECT_URL for a page in place of the API or an empty
        answer, #203).

        Returns:
            Dict: User information including permissions
        """
        return cast(User, await self._request("GET", "/users/me"))

    async def get_roles(self, filters: str | None = None) -> Collection[Named]:
        """
        Retrieve available roles.

        Args:
            filters: Optional JSON-encoded filter string ("grantable", "unit")

        Returns:
            Dict: API response containing roles
        """
        endpoint = "/roles"
        if filters:
            endpoint += f"?filters={quote(filters)}"
        result = await self._request("GET", endpoint)

        return cast(Collection[Named], normalize_collection(result))

    async def get_role(self, role_id: int) -> Named:
        """
        Retrieve a specific role by ID.

        Args:
            role_id: The role ID

        Returns:
            Dict: Role data
        """
        return cast(Named, await self._request("GET", f"/roles/{role_id}"))
