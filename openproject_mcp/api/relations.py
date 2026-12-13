"""Relations between work packages. Part of OpenProjectClient (issue #35)."""

import logging
from typing import Any, cast
from urllib.parse import quote, urlencode

from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.api.types import Collection, Relation, WorkPackage

logger = logging.getLogger(__name__)


class RelationsGateway(Transport):
    """Relations between work packages."""

    async def create_work_package_relation(self, data: dict[str, Any]) -> Relation:
        """
        Create a relationship between work packages.

        Args:
            data: Relation data including from_id, to_id, type, lag, description

        Returns:
            Dict: Created relation data
        """
        from_id = data.get("from_id")
        if not from_id:
            raise ValueError("from_id is required")

        # Prepare payload according to OpenProject API v3 spec
        payload: dict[str, Any] = {"_links": {}}

        # Set required fields
        if "to_id" in data:
            payload["_links"]["to"] = {"href": f"/api/v3/work_packages/{data['to_id']}"}
        if "type" in data:
            payload["type"] = data["type"]
        if "lag" in data:
            payload["lag"] = data["lag"]
        if "description" in data:
            payload["description"] = data["description"]

        # POST to /api/v3/work_packages/{id}/relations
        return cast(
            Relation,
            await self._request("POST", f"/work_packages/{from_id}/relations", payload),
        )

    async def list_work_package_relations(
        self, filters: str | None = None, max_items: int = 1000
    ) -> Collection[Relation]:
        """
        List work package relations.

        Args:
            filters: Optional JSON-encoded filter string

        Returns:
            Dict: API response containing relations
        """
        endpoint = "/relations"
        if filters:
            encoded_filters = quote(filters)
            endpoint += f"?filters={encoded_filters}"

        return cast(
            Collection[Relation], await self._get_all_pages(endpoint, max_items)
        )

    async def list_relation_candidates(
        self,
        work_package_id: int,
        relation_type: str,
        query: str | None = None,
        offset: int | None = None,
        page_size: int | None = None,
    ) -> Collection[WorkPackage]:
        """One page of the work packages a new relation of ``relation_type``
        from ``work_package_id`` may point to.

        GET /work_packages/{id}/available_relation_candidates (15-18): a
        work package collection, ordered by ID. Each word of ``query`` must
        match, ignoring case: part of the subject or the project's name (17+:
        also the type's or status's name), or "#" and a number part of the
        ID (typeahead_filter.rb); OpenProject refuses a blank one (400).
        ``offset`` is OpenProject's 1-based page number.
        """
        params: dict[str, Any] = {"type": relation_type}
        if query is not None:
            params["query"] = query
        if offset is not None:
            params["offset"] = offset
        if page_size is not None:
            params["pageSize"] = page_size
        endpoint = (
            f"/work_packages/{work_package_id}/available_relation_candidates?"
            + urlencode(params, quote_via=quote)
        )
        result = await self._request("GET", endpoint)
        return cast(Collection[WorkPackage], normalize_collection(result))

    async def get_work_package_relation(self, relation_id: int) -> Relation:
        """
        Retrieve a specific work package relation by ID.

        Args:
            relation_id: The relation ID

        Returns:
            Dict: Relation data
        """
        return cast(Relation, await self._request("GET", f"/relations/{relation_id}"))

    async def update_work_package_relation(
        self, relation_id: int, data: dict[str, Any]
    ) -> Relation:
        """
        Update an existing work package relation.

        Args:
            relation_id: The relation ID
            data: Update data including fields to modify

        Returns:
            Dict: Updated relation data
        """
        payload: dict[str, Any] = {}

        # Add fields to update
        if "relation_type" in data:
            payload["type"] = data["relation_type"]
        if "lag" in data:
            payload["lag"] = data["lag"]
        if "description" in data:
            payload["description"] = data["description"]

        return cast(
            Relation,
            await self._patch_with_lock(
                f"/relations/{relation_id}",
                lambda: self.get_work_package_relation(relation_id),
                payload,
            ),
        )

    async def delete_work_package_relation(self, relation_id: int) -> bool:
        """
        Delete a work package relation.

        Args:
            relation_id: The relation ID

        Returns:
            bool: True if successful
        """
        await self._request("DELETE", f"/relations/{relation_id}")
        return True
