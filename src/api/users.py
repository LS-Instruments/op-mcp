"""Users, roles and the current user's permissions. Part of OpenProjectClient (issue #35)."""

import logging
from typing import Dict, Optional, Any
from urllib.parse import quote


from src.api.transport import Transport, normalize_collection

logger = logging.getLogger(__name__)


class UsersGateway(Transport):
    """Users, roles and the current user's permissions."""

    async def get_users(
        self, filters: Optional[str] = None, max_items: int = 1000
    ) -> Dict[str, Any]:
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

        return await self._get_all_pages(endpoint, max_items)

    async def get_user(self, user_id: int) -> Dict[str, Any]:
        """
        Retrieve a specific user by ID.

        Args:
            user_id: The user ID

        Returns:
            Dict: User data
        """
        return await self._request("GET", f"/users/{user_id}")

    async def check_permissions(self) -> Dict[str, Any]:
        """
        Check user permissions and capabilities.

        Returns:
            Dict: User information including permissions
        """
        try:
            # Get current user info which includes permissions
            return await self._request("GET", "/users/me")
        except Exception as e:
            logger.error(f"Failed to check permissions: {e}")
            return {}

    async def get_roles(self) -> Dict[str, Any]:
        """
        Retrieve available roles.

        Returns:
            Dict: API response containing roles
        """
        result = await self._request("GET", "/roles")

        return normalize_collection(result)

    async def get_role(self, role_id: int) -> Dict[str, Any]:
        """
        Retrieve a specific role by ID.

        Args:
            role_id: The role ID

        Returns:
            Dict: Role data
        """
        return await self._request("GET", f"/roles/{role_id}")
