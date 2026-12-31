"""Saved query tools: list and run the views people saved in OpenProject (#54)."""

from typing import Annotated

from pydantic import Field

from openproject_mcp.api.errors import NotFound
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import queries as queries_mapping
from openproject_mcp.params import READ_ONLY
from openproject_mcp.registry import Area
from openproject_mcp.results.queries import QueryRun, SavedQueryList
from openproject_mcp.services import queries as query_services
from openproject_mcp.services import statuses as status_queries
from openproject_mcp.services.filters import encode
from openproject_mcp.tool_errors import tool_error
from openproject_mcp.utils.paging import MAX_PAGE_SIZE, check_paging

AREA = Area("queries", "Saved queries")


@AREA.tool(annotations=READ_ONLY)
async def list_queries(
    project_id: Annotated[
        int | None,
        Field(
            gt=0,
            description="Only queries saved in this project (ID; see "
            "list_projects), not in its subprojects. Omit for every project, "
            "and the queries saved outside any project",
        ),
    ] = None,
    offset: Annotated[
        int,
        Field(
            ge=0,
            description="0-based index of the first query to show; each answer "
            "gives the offset of the next page when there is one",
        ),
    ] = 0,
    page_size: Annotated[
        int, Field(ge=1, le=100, description="Number of queries to show (1-100)")
    ] = 50,
    client: OpenProjectClient = CLIENT,
) -> SavedQueryList:
    """List the saved queries, which OpenProject's web interface calls views:
    filters, an order and a grouping that someone saved under a name, a page
    at a time. run_query runs one.

    Lists the API key's user's own and the public ones. Several can have the
    same name: the project, the owner, public or private, and the filters tell
    them apart. The filters are in the words of the user's
    language in OpenProject. A project that doesn't exist, or that the API key
    can't see, reads as one without saved queries.
    """
    check_paging(offset=offset, page_size=page_size, most=MAX_PAGE_SIZE)
    filters = encode(query_services.project_filters(project_id))
    found = (await client.list_queries(filters))["_embedded"]["elements"]
    saved = query_services.saved(found)
    # OpenProject sends every query at once: the page is cut here.
    shown = saved[offset : offset + page_size]
    types = await query_services.view_types(client, filters) if shown else {}
    return queries_mapping.saved_query_list(
        shown,
        offset,
        total=len(saved),
        view_types=types,
        project_id=project_id,
        left_out=len(found) - len(saved),
    )


@AREA.tool(annotations=READ_ONLY, failing="run saved query #{query_id}")
async def run_query(
    query_id: Annotated[
        int, Field(gt=0, description="ID of the saved query (see list_queries)")
    ],
    offset: Annotated[
        int,
        Field(ge=0, description="0-based index of the first result to return"),
    ] = 0,
    page_size: Annotated[
        int,
        Field(ge=1, le=100, description="Number of results to return (1-100)"),
    ] = 20,
    client: OpenProjectClient = CLIENT,
) -> QueryRun:
    """Run a saved query: the work packages it finds now, in its order, a page
    at a time, with its groups and sums over all pages. It changes nothing.

    Compare the filters in the answer with the query's name. OpenProject
    silently drops a filter that no longer holds, such as one on a deleted
    version or on a person who left the project, and the query then finds more
    than its name says. A filter on "me" means the API key's user.

    The sums are work, remaining work and story points, when the query shows
    sums; costs and custom fields are not included.
    """
    check_paging(offset=offset, page_size=page_size, most=MAX_PAGE_SIZE)
    try:
        run = await query_services.run(client, query_id, offset, page_size)
    except NotFound as e:
        raise tool_error(
            e,
            f"Failed to run saved query #{query_id}: it doesn't exist, or this API "
            "key can't see it: someone else's private query, or one in a project "
            "it can't see. list_queries lists the ones it can run.",
        ) from e
    return queries_mapping.query_run(
        run.query,
        run.work_packages,
        offset,
        reachable=run.reachable,
        closed=await status_queries.closed_statuses_in(client, run.work_packages),
    )
