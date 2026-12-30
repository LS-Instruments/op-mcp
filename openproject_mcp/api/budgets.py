"""Budgets (Budgets module). Part of OpenProjectClient (#63)."""

from typing import cast
from urllib.parse import quote

from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.api.types import (
    Budget,
    Collection,
    ProjectScope,
    SummedWorkPackages,
)


class BudgetsGateway(Transport):
    """Budgets (Budgets module)."""

    async def get_budgets(self, project_id: int) -> Collection[Budget]:
        """
        Retrieve a project's budgets.

        OpenProject 15-18 send them all at once, without paging, and only
        read them: budgets are created and changed in the web UI.

        Args:
            project_id: The project ID

        Returns:
            Dict: API response containing the budgets
        """
        result = await self._request("GET", f"/projects/{project_id}/budgets")
        return cast(Collection[Budget], normalize_collection(result))

    async def get_cost_sums(
        self, project_id: int, filters: str, scope: ProjectScope = "projects"
    ) -> SummedWorkPackages:
        """
        Retrieve what the work packages matching ``filters`` have cost: the
        list's sums (``totalSums``), its ``total``, and its first work
        package, which shows which costs the API key may see.

        Args:
            project_id: The project ID
            filters: JSON-encoded filter string
            scope: The path prefix for project_id (compat.project_scope)

        Returns:
            Dict: API response containing one work package and the sums
        """
        if scope == "workspaces":
            endpoint = f"/workspaces/{project_id}/work_packages"
        else:
            endpoint = f"/projects/{project_id}/work_packages"
        endpoint += f"?pageSize=1&showSums=true&filters={quote(filters)}"
        result = await self._request("GET", endpoint)
        return cast(SummedWorkPackages, normalize_collection(result))
