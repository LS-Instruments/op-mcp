"""News entries. Part of OpenProjectClient (issue #35)."""

import logging
from typing import Any, cast
from urllib.parse import quote

from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.api.types import Collection, News

logger = logging.getLogger(__name__)


class NewsGateway(Transport):
    """News entries."""

    async def get_news(
        self,
        filters: str | None = None,
        sort_by: str | None = None,
        offset: int | None = None,
        page_size: int | None = None,
    ) -> Collection[News]:
        """
        Retrieve news entries with filtering and pagination.

        Args:
            filters: Optional JSON-encoded filter string (e.g., project_id filter)
            sort_by: Optional JSON-encoded sort criteria (e.g., [["created_at", "asc"]])
            offset: Optional starting index for pagination
            page_size: Optional number of results per page

        Returns:
            Dict: API response containing news entries
        """
        endpoint = "/news"

        # Build query parameters
        query_params = []
        if filters:
            encoded_filters = quote(filters)
            query_params.append(f"filters={encoded_filters}")
        if sort_by:
            encoded_sort = quote(sort_by)
            query_params.append(f"sortBy={encoded_sort}")
        if offset is not None:
            query_params.append(f"offset={offset}")
        if page_size is not None:
            query_params.append(f"pageSize={page_size}")

        if query_params:
            endpoint += "?" + "&".join(query_params)

        result = await self._request("GET", endpoint)

        return cast(Collection[News], normalize_collection(result))

    async def get_news_item(self, news_id: int) -> News:
        """
        Retrieve a specific news entry by ID.

        Args:
            news_id: The news ID

        Returns:
            Dict: News entry data
        """
        return cast(News, await self._request("GET", f"/news/{news_id}"))

    async def create_news(self, data: dict[str, Any]) -> News:
        """
        Create a new news entry.

        Args:
            data: News data including:
                - project (int): Project ID (required)
                - title (str): News headline (required)
                - summary (str): Short summary (required)
                - description (str): Main body content, supports markdown (required)

        Returns:
            Dict: Created news entry data
        """
        # Prepare payload
        payload = {}

        # Set required fields
        if "title" in data:
            payload["title"] = data["title"]
        if "summary" in data:
            payload["summary"] = data["summary"]
        if "description" in data:
            payload["description"] = {"raw": data["description"]}

        # Set project link (required)
        if "project" in data:
            payload["_links"] = {
                "project": {"href": f"/api/v3/projects/{data['project']}"}
            }

        return cast(News, await self._request("POST", "/news", payload))

    async def update_news(self, news_id: int, data: dict[str, Any]) -> News:
        """
        Update an existing news entry.

        Args:
            news_id: The news ID
            data: Update data including fields to modify:
                - title (str): New headline (optional)
                - summary (str): New summary (optional)
                - description (str): New content, supports markdown (optional)

        Returns:
            Dict: Updated news entry data
        """
        payload: dict[str, Any] = {}

        # Add fields to update
        if "title" in data:
            payload["title"] = data["title"]
        if "summary" in data:
            payload["summary"] = data["summary"]
        if "description" in data:
            payload["description"] = {"raw": data["description"]}

        return cast(
            News,
            await self._patch_with_lock(
                f"/news/{news_id}", lambda: self.get_news_item(news_id), payload
            ),
        )

    async def delete_news(self, news_id: int) -> bool:
        """
        Delete a news entry.

        Args:
            news_id: The news ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/news/{news_id}")
        return True
