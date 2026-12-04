"""Users, roles and the current user's permissions. Part of OpenProjectClient (issue #35)."""

import logging
from typing import Any, cast
from urllib.parse import quote

from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.api.types import Collection, User

logger = logging.getLogger(__name__)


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
        Check user permissions and capabilities.

        Returns:
            Dict: User information including permissions
        """
        try:
            # Get current user info which includes permissions
            return cast(User, await self._request("GET", "/users/me"))
        except Exception as e:
            logger.error(f"Failed to check permissions: {e}")
            return cast(User, {})

    async def get_roles(self, filters: str | None = None) -> dict[str, Any]:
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

        return normalize_collection(result)

    async def get_role(self, role_id: int) -> dict[str, Any]:
        """
        Retrieve a specific role by ID.

        Args:
            role_id: The role ID

        Returns:
            Dict: Role data
        """
        return await self._request("GET", f"/roles/{role_id}")
