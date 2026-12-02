"""Work package hierarchy management tools (parent-child relationships)."""

from openproject_mcp.server import get_client, mcp
from openproject_mcp.tool_errors import tool_error
from openproject_mcp.utils.formatting import (
    format_success,
    format_work_package_list,
)
from openproject_mcp.utils.paging import fetch_window, pagination_footer


@mcp.tool(output_schema=None)
async def set_work_package_parent(child_id: int, parent_id: int) -> str:
    """Set a work package as child of another (create parent-child relationship).

    Args:
        child_id: ID of the child work package
        parent_id: ID of the parent work package

    Returns:
        Success message confirming the relationship
    """
    try:
        client = get_client()

        # Update child to set parent
        data = {"parent_id": parent_id}
        result = await client.update_work_package(child_id, data)

        text = format_success(
            f"Work package #{child_id} is now child of #{parent_id}\n\n"
        )
        text += f"**Child**: {result.get('subject', 'Unknown')}\n"

        embedded = result.get("_embedded", {})
        if "parent" in embedded:
            text += f"**Parent**: {embedded['parent'].get('subject', 'Unknown')}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to set parent: {str(e)}") from e


@mcp.tool(output_schema=None)
async def remove_work_package_parent(work_package_id: int) -> str:
    """Remove parent from a work package (break parent-child relationship).

    Args:
        work_package_id: ID of the work package to remove parent from

    Returns:
        Success message
    """
    try:
        client = get_client()

        # Update to remove parent (set to null)
        data = {"parent_id": None}
        await client.update_work_package(work_package_id, data)

        return format_success(f"Removed parent from work package #{work_package_id}")

    except Exception as e:
        raise tool_error(e, f"Failed to remove parent: {str(e)}") from e


@mcp.tool(output_schema=None)
async def list_work_package_children(
    work_package_id: int, offset: int = 0, page_size: int = 20
) -> str:
    """List all children of a work package.

    Args:
        work_package_id: ID of the parent work package
        offset: 0-based index of the first child (default: 0)
        page_size: Number of results per page (default: 20, max: 100)

    Returns:
        List of child work packages
    """
    try:
        client = get_client()

        result = await fetch_window(
            lambda page, size: client.list_work_package_children(
                parent_id=work_package_id, offset=page, page_size=size
            ),
            offset,
            page_size,
        )

        children = result.get("_embedded", {}).get("elements", [])
        total = result.get("total", len(children))

        if not children:
            return f"Work package #{work_package_id} has no children."

        text = f"✅ **Children of Work Package #{work_package_id}:**\n\n"
        text += format_work_package_list(children)

        text += pagination_footer(offset, len(children), total)

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list children: {str(e)}") from e
