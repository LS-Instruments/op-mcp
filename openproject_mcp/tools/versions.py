"""Version/milestone management tools."""

import json
from typing import Annotated, Any, Literal

from pydantic import Field

from openproject_mcp import compat
from openproject_mcp.api.errors import ValidationError
from openproject_mcp.arguments import InvalidArgument, nothing_to_update
from openproject_mcp.client import OpenProjectClient
from openproject_mcp.deps import CLIENT
from openproject_mcp.mapping import versions as versions_mapping
from openproject_mcp.params import ADDITIVE, DESTRUCTIVE, READ_ONLY
from openproject_mcp.registry import Area
from openproject_mcp.results.versions import (
    CreatedVersion,
    DeletedVersion,
    UpdatedVersion,
    Version,
    VersionList,
)
from openproject_mcp.services import versions as version_queries
from openproject_mcp.tool_errors import (
    after_write,
    require_created,
    require_updated,
    tool_error,
)

AREA = Area("versions", "Versions")

Status = Literal["open", "locked", "closed"]
STATUS_DESCRIPTION = (
    "open: work packages can be assigned to it; locked: no new assignments; "
    "closed: done, no new assignments."
)
# The sharing values of OpenProject 15-18 (#571): the same on every major.
Sharing = Literal["none", "descendants", "hierarchy", "tree", "system"]
SHARING_DESCRIPTION = (
    "Which other projects can use the version: none (only its own project), "
    "descendants (its subprojects too), hierarchy (its ancestors and "
    "subprojects), tree (every project in its project tree), system (every "
    "project). system needs an OpenProject administrator; hierarchy and tree "
    "need the 'Manage versions' permission in the tree's root project too."
)
# OpenProject refuses a sharing value its user may not set with a 422 whose
# message names no rule ("Sharing is not set to one of the allowed values.",
# attribute sharing; 15-18, #571): the error adds it.
SHARING_RULE = (
    "OpenProject lets only an administrator share a version with every "
    "project (system), and sharing it with the project hierarchy or tree "
    "needs the 'Manage versions' permission in the tree's root project as "
    "well as in the version's own project."
)

# update_version's clear values -> the update data key, and the value that
# empties it.
ClearableField = Literal["start_date", "due_date", "description"]
_CLEARED: dict[str, tuple[str, Any]] = {
    "start_date": ("start_date", None),
    "due_date": ("end_date", None),
    "description": ("description", ""),
}


def _sharing_refused(exc: ValidationError, sharing: str | None) -> bool:
    """Whether OpenProject refused the sharing value the call gave."""
    return sharing is not None and any(
        detail.attribute == "sharing" for detail in exc.details
    )


def _reason(exc: ValidationError) -> str:
    """OpenProject's error as a sentence another can follow."""
    reason = str(exc).rstrip()
    return reason if reason.endswith((".", "!", "?", "]")) else reason + "."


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
        Status | None,
        Field(
            description=STATUS_DESCRIPTION + " Omit for OpenProject's default (open)."
        ),
    ] = None,
    sharing: Annotated[
        Sharing | None,
        Field(
            description=SHARING_DESCRIPTION + " Omit for OpenProject's default (none)."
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
    if sharing:
        data["sharing"] = sharing

    try:
        result = await client.create_version(project_id, data)
    except ValidationError as e:
        if not _sharing_refused(e, sharing):
            raise
        raise tool_error(
            e, f"Failed to create version: {_reason(e)} {SHARING_RULE}"
        ) from e
    version_id = require_created(
        result,
        f"created version {json.dumps(name)} in project #{project_id}",
        f"Look for it with list_versions (project_id={project_id})",
    )

    # A failure of the request is the registry's to report; one reading its
    # answer is not: OpenProject has created the version by then.
    try:
        return versions_mapping.created_version(result)
    except Exception as e:
        # Say that it was created, so that a retry doesn't create it twice.
        look = f"Look for it with list_versions (project_id={project_id})"
        raise after_write(e, f"created version #{version_id}", look) from e


@AREA.tool(annotations=READ_ONLY, failing="get version #{version_id}")
async def get_version(
    version_id: Annotated[
        int, Field(gt=0, description="Version ID (see list_versions)")
    ],
    client: OpenProjectClient = CLIENT,
) -> Version:
    """Get a version (milestone, release): its name, description, dates,
    status, sharing and the project that defines it.

    Its work packages: list_work_packages with version_ids.
    """
    version = await client.get_version(version_id)
    return versions_mapping.version_item(version)


@AREA.tool(annotations=None, failing="update version #{version_id}")
async def update_version(
    version_id: Annotated[
        int, Field(gt=0, description="ID of the version to change (see list_versions)")
    ],
    name: Annotated[
        str | None,
        Field(
            description="New name (unique within its project).",
            min_length=1,
            max_length=60,
        ),
    ] = None,
    description: Annotated[
        str | None,
        Field(
            description='New description; replaces the current one ("" '
            "empties it, as clear does)."
        ),
    ] = None,
    start_date: Annotated[
        str | None, Field(description="New start date (YYYY-MM-DD).")
    ] = None,
    due_date: Annotated[
        str | None,
        Field(description="New due date, i.e. the version's end date (YYYY-MM-DD)."),
    ] = None,
    status: Annotated[Status | None, Field(description=STATUS_DESCRIPTION)] = None,
    sharing: Annotated[Sharing | None, Field(description=SHARING_DESCRIPTION)] = None,
    clear: Annotated[
        list[ClearableField] | None,
        Field(
            description="Fields to empty: start_date, due_date, description. "
            "(A parameter left out or null is left unchanged; it never clears.)"
        ),
    ] = None,
    client: OpenProjectClient = CLIENT,
) -> UpdatedVersion:
    """Change a version (milestone, release): rename it, change its
    description, dates, status or sharing. Only the fields you pass change;
    to empty one, name it in clear. At least one change is needed.

    OpenProject closes a version even while some of its work packages are
    still open, and doesn't say so: check them first with list_work_packages
    (version_ids). A locked or closed version takes no new work packages. A
    rename keeps the version's ID and its work packages. A narrower sharing
    makes OpenProject remove the version from the work packages of projects
    it no longer reaches: the answer lists them (those the API key can see).
    The version's wiki page can't be set through the API: it is the "Wiki
    page" field on the version's edit page in OpenProject. Needs the "Manage
    versions" permission in the version's project.
    """
    data: dict[str, Any] = {}
    if name is not None:
        data["name"] = name
    if description is not None:
        data["description"] = description
    if start_date is not None:
        data["start_date"] = start_date
    if due_date is not None:
        data["end_date"] = due_date  # the client maps end_date to endDate
    if status is not None:
        data["status"] = status
    if sharing is not None:
        data["sharing"] = sharing

    # Fields to empty: a null date, an empty description.
    for field in clear or []:
        key, empty = _CLEARED[field]
        if key in data:
            raise InvalidArgument(
                f"'{field}' is both set and in clear: pass a new value or "
                "clear it, not both"
            )
        data[key] = empty

    if not data:
        raise nothing_to_update(
            "name",
            "description",
            "start_date",
            "due_date",
            "status",
            "sharing",
            "clear",
        )

    # A narrower sharing makes OpenProject take the version from work
    # packages in projects it no longer reaches: read them first (#58).
    watch = await version_queries.watch_sharing(client, version_id, sharing)
    try:
        result = await client.update_version(version_id, data)
    except ValidationError as e:
        if not _sharing_refused(e, sharing):
            raise
        raise tool_error(
            e, f"Failed to update version #{version_id}: {_reason(e)} {SHARING_RULE}"
        ) from e
    check = f"Check it with get_version (version_id={version_id})"
    # An answer with no version: the change may be made all the same (#431).
    require_updated(result, f"updated version #{version_id}", check)

    # A request that fails here keeps its category (it is no answer op-mcp
    # couldn't read): the error says the version was updated all the same.
    try:
        unlinked = await version_queries.unlinked(client, watch)
    except Exception as e:
        why = str(e) or type(e).__name__
        raise tool_error(
            e,
            f"Failed to update version #{version_id}: OpenProject updated it, "
            f"but op-mcp couldn't check which work packages lost it ({why}). "
            f"List them with list_work_packages (version_ids=[{version_id}]) "
            "before retrying.",
        ) from e
    try:
        return versions_mapping.updated_version(
            result, unlinked, unlinked_checked=watch is None or watch.checked
        )
    except Exception as e:
        raise after_write(e, f"updated version #{version_id}", check) from e


@AREA.tool(annotations=DESTRUCTIVE, failing="delete version #{version_id}")
async def delete_version(
    version_id: Annotated[
        int, Field(gt=0, description="ID of the version to delete (see list_versions)")
    ],
    client: OpenProjectClient = CLIENT,
) -> DeletedVersion:
    """Delete a version permanently. This cannot be undone.

    OpenProject refuses to delete a version that work packages still use,
    closed ones included: find them with list_work_packages (version_ids,
    active_only=false), then move them to another version or clear theirs.
    Needs the "Manage versions" permission in the version's project.
    """
    await client.delete_version(version_id)
    return versions_mapping.deleted_version(version_id)
