"""Version/milestone management tools."""

from typing import Annotated, Literal

from pydantic import Field

from openproject_mcp import compat
from openproject_mcp.deps import get_client
from openproject_mcp.params import ADDITIVE, READ_ONLY
from openproject_mcp.registry import Area
from openproject_mcp.tool_errors import tool_error
from openproject_mcp.utils.formatting import format_success

AREA = Area("versions", "Versions")


@AREA.tool(annotations=READ_ONLY)
async def list_versions(
    project_id: Annotated[
        int, Field(gt=0, description="Project ID (see list_projects)")
    ],
) -> str:
    """List the versions (milestones, releases) available in a project.

    Includes versions shared with the project by other projects; each entry
    shows its ID, description, start and end dates, status (open, locked or
    closed) and the project that defines it. The version ID is what
    work-package tools take as version_id.
    """
    try:
        client = get_client()

        result = await client.get_versions(
            project_id, scope=await compat.project_scope(client)
        )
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

            # OpenProject links the defining project (_links); older shapes embed it.
            project_name = (version.get("_links", {}).get("definingProject") or {}).get(
                "title"
            ) or (version.get("_embedded", {}).get("definingProject") or {}).get("name")
            if project_name:
                text += f"  Project: {project_name}\n"

            text += "\n"

        return text

    except Exception as e:
        raise tool_error(e, f"Failed to list versions: {str(e)}") from e


@AREA.tool(annotations=ADDITIVE)
async def create_version(
    project_id: Annotated[
        int,
        Field(description="ID of the project that defines the version", gt=0),
    ],
    name: Annotated[
        str,
        Field(
            description="Version name, e.g. '1.0' (unique within the project)",
            min_length=1,
            max_length=255,
        ),
    ],
    description: Annotated[
        str | None, Field(description="Version description. Omit for none.")
    ] = None,
    start_date: Annotated[
        str | None,
        Field(description="Start date (YYYY-MM-DD). Omit to leave it unset."),
    ] = None,
    due_date: Annotated[
        str | None,
        Field(
            description="Due date, i.e. the version's end date (YYYY-MM-DD). "
            "Omit to leave it unset."
        ),
    ] = None,
    status: Annotated[
        Literal["open", "locked", "closed"] | None,
        Field(
            description="open: work packages can be assigned to it; locked: no "
            "new assignments; closed: done, no new assignments. Omit for "
            "OpenProject's default (open)."
        ),
    ] = None,
) -> str:
    """Create a version (milestone, release) in a project.

    Example:
        {"project_id": 5, "name": "1.0", "due_date": "2026-03-31"}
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
