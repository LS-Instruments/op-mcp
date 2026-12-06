"""Version/milestone management tools."""

from collections.abc import Mapping
from typing import Annotated, Literal

from pydantic import Field

from openproject_mcp import compat
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import versions as versions_mapping
from openproject_mcp.params import ADDITIVE, READ_ONLY
from openproject_mcp.registry import Area
from openproject_mcp.results.versions import CreatedVersion, VersionList
from openproject_mcp.tool_errors import after_write

AREA = Area("versions", "Versions")


@AREA.tool(annotations=READ_ONLY)
async def list_versions(
    project_id: Annotated[
        int, Field(gt=0, description="Project ID (see list_projects)")
    ],
    client: OpenProjectClient = CLIENT,
) -> VersionList:
    """List the versions (milestones, releases) available in a project.

    Includes versions shared with the project by other projects; each entry
    shows its ID, description, start and end dates, status (open, locked or
    closed) and the project that defines it. The version ID is what
    work-package tools take as version_id.
    """
    result = await client.get_versions(
        project_id, scope=await compat.project_scope(client)
    )
    return versions_mapping.version_list(result, project_id)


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
    client: OpenProjectClient = CLIENT,
) -> CreatedVersion:
    """Create a version (milestone, release) in a project.

    Example:
        {"project_id": 5, "name": "1.0", "due_date": "2026-03-31"}
    """
    data = {
        "name": name,
    }

    if description:
        data["description"] = description
    if start_date:
        data["start_date"] = start_date
    if due_date:
        data["end_date"] = due_date  # the client maps end_date to OpenProject's endDate
    if status:
        data["status"] = status

    result = await client.create_version(project_id, data)

    # A failure of the request is the registry's to report; one reading its
    # answer is not: OpenProject has created the version by then.
    try:
        return versions_mapping.created_version(result)
    except Exception as e:
        # Say that it was created, so that a retry doesn't create it twice.
        # The answer may not even be a JSON object, and its ID may not be a
        # number (bool is an int in Python).
        version_id = result.get("id") if isinstance(result, Mapping) else None
        look = f"Look for it with list_versions (project_id={project_id})"
        if isinstance(version_id, int) and not isinstance(version_id, bool):
            raise after_write(e, f"created version #{version_id}", look) from e
        raise after_write(e, f"created a version in project #{project_id}", look) from e
