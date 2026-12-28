"""Budget tools (#63)."""

import asyncio
from typing import Annotated

from pydantic import Field

from openproject_mcp import compat
from openproject_mcp.api.errors import AuthError
from openproject_mcp.api.types import Budget, SummedWorkPackages
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import budgets as budgets_mapping
from openproject_mcp.params import READ_ONLY
from openproject_mcp.registry import Area
from openproject_mcp.results.budgets import BudgetList
from openproject_mcp.services import budgets as budget_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import tool_error

AREA = Area("budgets", "Budgets")

# Each budget listed takes a request for its sums: the most a page holds, and
# how many are read at the same time.
MAX_PAGE_SIZE = 50
SUMS_AT_ONCE = 4


async def _spent(
    client: OpenProjectClient, project_id: int, budgets: list[Budget]
) -> list[SummedWorkPackages]:
    """The cost sums of each budget's work packages, in the budgets' order."""
    if not budgets:
        return []
    scope = await compat.project_scope(client)
    gate = asyncio.Semaphore(SUMS_AT_ONCE)

    async def sums(budget: Budget) -> SummedWorkPackages:
        filters = encode(budget_queries.filed_filters(budget["id"]))
        async with gate:
            return await client.get_cost_sums(project_id, filters or "[]", scope=scope)

    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(sums(budget)) for budget in budgets]
    return [task.result() for task in tasks]


@AREA.tool(annotations=READ_ONLY, failing="list budgets of project #{project_id}")
async def list_budgets(
    project_id: Annotated[
        int,
        Field(
            gt=0, description="Project whose budgets to list (ID; see list_projects)"
        ),
    ],
    offset: Annotated[
        int, Field(ge=0, description="Number of budgets to skip, for the next pages")
    ] = 0,
    page_size: Annotated[
        int,
        Field(
            ge=1, le=MAX_PAGE_SIZE, description=f"Budgets per page (1-{MAX_PAGE_SIZE})."
        ),
    ] = 20,
    client: OpenProjectClient = CLIENT,
) -> BudgetList:
    """List a project's budgets and what was spent on each: the labor costs,
    the unit costs and the overall costs of the work packages filed under it,
    closed ones included.

    The planned amounts are not available: OpenProject's API gives a budget's
    ID and subject only. To compare spent with planned, ask the user for the
    planned amount, which they see in OpenProject's web interface (project
    menu > Budgets > the budget). Amounts are text in OpenProject's currency
    and number format, and count only what the API key's user may see: with
    permissions for their own time, hourly rate or unit costs alone, only
    their own.
    Budgets are created and changed in the web interface.

    Args:
        project_id: The project whose budgets to list
        offset: Number of budgets to skip
        page_size: Budgets per page

    Returns:
        The project's budgets, each with what was spent on it
    """
    try:
        found = (await client.get_budgets(project_id))["_embedded"]["elements"]
    except AuthError as e:
        if e.status != 403:
            raise
        raise tool_error(
            e,
            f"Failed to list budgets of project #{project_id}: {e}. The project "
            "needs its Budgets module on, and the API key's user the \"View "
            'budgets" permission in it.',
        ) from e
    shown = found[offset : offset + page_size]
    try:
        spent = await _spent(client, project_id, shown)
    except ExceptionGroup as failed:
        raise failed.exceptions[0]  # noqa: B904
    return budgets_mapping.budget_list(
        list(zip(shown, spent, strict=True)), offset=offset, total=len(found)
    )
