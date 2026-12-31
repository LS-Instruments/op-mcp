"""Saved queries and their views. Part of OpenProjectClient (#54)."""

from typing import cast
from urllib.parse import quote, urlencode

from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.api.types import Collection, Query, View


class QueriesGateway(Transport):
    """Saved queries and their views."""

    async def list_queries(self, filters: str | None = None) -> Collection[Query]:
        """The saved queries the API key can see: its user's own and the
        public ones. GET /queries (15-18) sends them all at once and ignores
        ``pageSize``.

        Args:
            filters: JSON-encoded filter string
        """
        endpoint = "/queries"
        if filters:
            endpoint += f"?filters={quote(filters)}"
        result = await self._request("GET", endpoint)
        return cast(Collection[Query], normalize_collection(result))

    async def list_views(self, filters: str | None = None) -> Collection[View]:
        """The views of the saved queries the API key can see, which say what
        kind each is (a table, a Gantt chart, ...): every page of GET /views
        (15-18).

        Args:
            filters: JSON-encoded filter string
        """
        endpoint = "/views"
        if filters:
            endpoint += f"?filters={quote(filters)}"
        return cast(Collection[View], await self._get_all_pages(endpoint))

    async def run_query(self, query_id: int, offset: int, page_size: int) -> Query:
        """A saved query with one page of the work packages it finds
        (``_embedded.results``): GET /queries/{id} (15-18). 404 for someone
        else's private query.

        Args:
            query_id: The query ID
            offset: OpenProject's 1-based page number. OpenProject ignores
                it and ``page_size`` for a query in manual order
                (``services.queries``)
            page_size: Work packages per page
        """
        page = urlencode({"offset": offset, "pageSize": page_size})
        result = await self._request("GET", f"/queries/{query_id}?{page}")
        return cast(Query, result)
