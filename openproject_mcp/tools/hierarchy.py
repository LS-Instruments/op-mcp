"""Work package hierarchy management tools (parent-child relationships)."""

from typing import Annotated, cast

from pydantic import Field

from openproject_mcp.api.types import Collection, WorkPackage
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import hierarchy as hierarchy_mapping
from openproject_mcp.params import READ_ONLY, WorkPackageRef
from openproject_mcp.registry import Area
from openproject_mcp.results.hierarchy import WorkPackageChildList
from openproject_mcp.services import statuses as status_queries
from openproject_mcp.services import work_package_refs
from openproject_mcp.utils.paging import fetch_window

AREA = Area("hierarchy", "Work package hierarchy")


@AREA.tool(annotations=READ_ONLY, failing="list children")
async def list_work_package_children(
    work_package_id: Annotated[
        WorkPackageRef,
        Field(
            description="The parent work package: its ID, or a project-based ID "
            "such as 'PROJ-42' (OpenProject 17.4+)"
        ),
    ],
    offset: Annotated[
        int,
        Field(
            ge=0,
            description="0-based index of the first child to show; each "
            "answer gives the offset of the next page when there is one",
        ),
    ] = 0,
    page_size: Annotated[
        int, Field(ge=1, description="Number of children to show")
    ] = 20,
    client: OpenProjectClient = CLIENT,
) -> WorkPackageChildList:
    """List the direct children of a work package (not grandchildren), a page
    at a time.

    To change a work package's parent, use update_work_package (parent_id).
    """
    # OpenProject 17 doesn't resolve a project-based ID in the parent filter.
    wp_id = await work_package_refs.resolve(client, work_package_id)

    result = await fetch_window(
        lambda page, size: client.list_work_package_children(
            parent_id=wp_id, offset=page, page_size=size
        ),
        offset,
        page_size,
    )

    # fetch_window keeps the collection's shape: a window of work packages.
    return hierarchy_mapping.child_list(
        cast(Collection[WorkPackage], result),
        offset,
        wp_id,
        closed=await status_queries.closed_statuses_in(client, result),
    )
