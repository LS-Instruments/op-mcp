"""Version/milestone management tools."""

from typing import Annotated

from pydantic import Field

from openproject_mcp.server import get_client, mcp
from openproject_mcp.tool_errors import tool_error
from openproject_mcp.utils.formatting import format_success


@mcp.tool(output_schema=None)
async def list_versions(project_id: int) -> str:
    """List all versions/milestones in a project.

    Args:
        project_id: The project ID

    Returns:
        List of versions with their details
    """
    try:
        client = get_client()

        result = await client.get_versions(project_id)
        versions = result.get("_embedded", {}).get("elements", [])

        if not versions:
            return f"No versions found for project #{project_id}."

        text = f"✅ **Versions for Project #{project_id} ({len(versions)}):**\n\n"
        for version in versions:
            text += f"**{version.get('name', 'Unnamed')}** (ID: {version.get('id', 'N/A')})\n"

            if version.get("description", {}).get("raw"):
                text += f"  Description: {version['description']['raw']}\n"

            if version.get("startDate"):
                text += f"  Start: {version['startDate']}\n"
            if version.get("endDate"):
                text += f"  End: {version['endDate']}\n"

            text += f"  Status: {version.get('status', 'Unknown')}\n"

            if "_embedded" in version and "definingProject" in version["_embedded"]:
                project = version["_embedded"]["definingProject"]
                text += f"  Project: {project.get('name', 'Unknown')}\n"

            text += "\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list versions: {str(e)}") from e


@mcp.tool(output_schema=None)
async def create_version(
    project_id: Annotated[int, Field(description="Project ID", gt=0)],
    name: Annotated[
        str, Field(description="Version name", min_length=1, max_length=255)
    ],
    description: Annotated[str | None, Field(description="Version description")] = None,
    start_date: Annotated[
        str | None, Field(description="Start date (YYYY-MM-DD)")
    ] = None,
    due_date: Annotated[str | None, Field(description="Due date (YYYY-MM-DD)")] = None,
    status: Annotated[
        str | None, Field(description="Status (open, locked, closed)")
    ] = None,
) -> str:
    """Create a new version/milestone in a project.

    Returns:
        Success message with created version details

    Example:
        {
            "project_id": 5,
            "name": "Version 1.0",
            "description": "First major release",
            "due_date": "2025-03-31",
            "status": "open"
        }
    """
    try:
        client = get_client()

        data = {
            "name": name,
        }

        if description:
            data["description"] = description
        if start_date:
            data["start_date"] = start_date
        if due_date:
            data["end_date"] = (
                due_date  # the client maps end_date to OpenProject's endDate
            )
        if status:
            data["status"] = status

        result = await client.create_version(project_id, data)

        text = format_success("Version created successfully!\n\n")
        text += f"**Name**: {result.get('name', 'N/A')}\n"
        text += f"**ID**: #{result.get('id', 'N/A')}\n"

        if result.get("description", {}).get("raw"):
            text += f"**Description**: {result['description']['raw']}\n"

        if result.get("startDate"):
            text += f"**Start Date**: {result['startDate']}\n"
        if result.get("endDate"):
            text += f"**End Date**: {result['endDate']}\n"

        text += f"**Status**: {result.get('status', 'Unknown')}\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to create version: {str(e)}") from e
