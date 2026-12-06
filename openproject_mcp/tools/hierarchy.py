"""Work package hierarchy management tools (parent-child relationships)."""

from typing import Annotated

from pydantic import Field

from openproject_mcp.deps import get_client
from openproject_mcp.params import READ_ONLY, WorkPackageRef
from openproject_mcp.registry import Area
from openproject_mcp.services import work_package_refs
from openproject_mcp.tool_errors import tool_error
from openproject_mcp.utils.formatting import (
    format_work_package_list,
)
from openproject_mcp.utils.paging import fetch_window, pagination_footer

AREA = Area("hierarchy", "Work package hierarchy")


@AREA.tool(annotations=READ_ONLY)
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
            description="0-based index of the first child to show; the footer "
            "gives the offset of the next page",
        ),
    ] = 0,
    page_size: Annotated[
        int, Field(ge=1, description="Number of children to show")
    ] = 20,
) -> str:
    """List the direct children of a work package (not grandchildren), a page
    at a time.

    To change a work package's parent, use update_work_package (parent_id).
    """
    try:
        client = get_client()
        # OpenProject 17 doesn't resolve a project-based ID in the parent filter.
        wp_id = await work_package_refs.resolve(client, work_package_id)

        result = await fetch_window(
            lambda page, size: client.list_work_package_children(
                parent_id=wp_id, offset=page, page_size=size
            ),
            offset,
            page_size,
        )

        children = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", len(children))

        if not children:
            return f"Work package #{wp_id} has no children."

        text = format_work_package_list(
            children,
            heading=f"✅ **Children of Work Package #{wp_id}**: "
            f"{total} work package(s)",
        )

        text += pagination_footer(offset, len(children), total)

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list children: {str(e)}") from e
