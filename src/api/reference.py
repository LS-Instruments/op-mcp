"""Reference data: work package types, statuses, priorities. Part of OpenProjectClient (issue #35)."""

import logging
from typing import Dict, Optional, Any


from src.api.transport import Transport, normalize_collection

logger = logging.getLogger(__name__)


class ReferenceDataGateway(Transport):
    """Reference data: work package types, statuses, priorities."""

    async def get_types(self, project_id: Optional[int] = None) -> Dict[str, Any]:
        """
        Retrieve available work package types.

        Args:
            project_id: Optional project ID to filter types by

        Returns:
            Dict: API response containing types
        """
        if project_id:
            endpoint = f"/projects/{project_id}/types"
        else:
            endpoint = "/types"

        result = await self._request("GET", endpoint)

        return normalize_collection(result)

    async def get_statuses(self) -> Dict[str, Any]:
        """
        Retrieve available work package statuses.

        Returns:
            Dict: API response containing statuses
        """
        result = await self._request("GET", "/statuses")

        return normalize_collection(result)

    async def get_priorities(self) -> Dict[str, Any]:
        """
        Retrieve available work package priorities.

        Returns:
            Dict: API response containing priorities
        """
        result = await self._request("GET", "/priorities")

        return normalize_collection(result)
